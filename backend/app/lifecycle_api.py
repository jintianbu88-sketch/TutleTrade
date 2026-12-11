from datetime import date, datetime, time
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import lifecycle_store as book_store
from .account_scope import classify_fill, database_path
from . import planning_store as store
from .book import BookError
from .daily_book import active_marks, date_time, moving_stop, shares_bars, synchronize
from .lifecycle_db import (BookCashFlow, BookEvent, CorporateAction, DailySnapshot, Execution, PositionLot,
                           RiskEvent, TradeRecord, TradeReview)
from .lifecycle_risk import add_calculation
from .local_backup import bundle as deployment_backup, managed_root
from .lifecycle_types import ActionInput, AddRequest, CashAdjustment, Correction, Fill, Review, StopRequest
from .market import MAIN_BOARD, SHANGHAI
from .planning_db import Account, CashEntry, Plan, Reservation
from .planning_types import Profile
from .research.equity import unitize_flow
from .risk import ZERO

D = Decimal


def days(market):
    return book_store.calendar_dates(market) if market else set()


def closed_session(calendar, now):
    return max((day for day in calendar if date_time(day) <= now.isoformat()), default=None)


def run_daily(engine, market, day=None):
    now = store.now_utc()
    local = now.astimezone(SHANGHAI)
    day = day or local.date()
    if day > local.date() or day == local.date() and local.time() < time(15):
        raise HTTPException(409, "只能补算已经收盘的交易日")
    calendar = days(market)
    tag = day.isoformat()
    if tag not in calendar:
        with store.write(engine, store.now_utc) as (db, now):
            return synchronize(db, tag, now, calendar, {})
    with store.write(engine, store.now_utc) as (db, _):
        book = book_store.replay(db, date_time(tag))
        symbols = {trade.symbol for trade in book.trades.values() if trade.quantity
                   or trade.closed_at and datetime.fromisoformat(trade.closed_at).astimezone(SHANGHAI).date() == day}
    snapshots = shares_bars(market, symbols, tag)
    with store.write(engine, store.now_utc) as (db, now):
        return synchronize(db, tag, now, calendar, snapshots)


def router(get_engine, get_market):
    api = APIRouter(prefix="/api")

    def transaction():
        return store.write(get_engine(), store.now_utc)

    def trade_row(db, identity):
        row = db.get(TradeRecord, identity)
        if row is None:
            raise HTTPException(404, "交易不存在")
        return row

    def execution_row(db, identity):
        row = db.get(Execution, identity)
        if row is None:
            raise HTTPException(404, "成交不存在")
        return row

    @api.post("/executions", status_code=201)
    def record(fact: Fill, market=Depends(get_market)):
        calendar = days(market)
        with transaction() as (db, now):
            try:
                fact=classify_fill(db,fact)
            except ValueError as exc:
                raise HTTPException(409,str(exc)) from exc
            return book_store.record(db, fact, now, calendar)

    @api.get("/executions")
    def executions(symbol: str | None = None, status: str | None = None, trade_id: int | None = None):
        query = select(Execution).order_by(Execution.id.desc())
        if symbol:
            query = query.where(Execution.symbol == symbol)
        if status:
            query = query.where(Execution.status == status)
        if trade_id:
            query = query.where(Execution.trade_id == trade_id)
        with Session(get_engine()) as db:
            return [book_store.fill_view(row) for row in db.scalars(query)]

    @api.post("/executions/{identity}/correct", status_code=201)
    def correct(identity: int, request: Correction, market=Depends(get_market)):
        calendar = days(market)
        with transaction() as (db, now):
            original = execution_row(db, identity)
            root = managed_root()
            if root:
                # The write reservation prevents an intervening correction while SQLite
                # takes a read-only snapshot of the pre-correction committed state.
                deployment_backup(root, "pre-correction", files=[database_path(get_engine())])
            try:
                replacement=classify_fill(db,request.replacement)
            except ValueError as exc:
                raise HTTPException(409,str(exc)) from exc
            return book_store.record(db, replacement, now, calendar,
                                     original=original, correction_reason=request.reason)

    @api.get("/positions")
    def positions(market=Depends(get_market)):
        calendar = days(market)
        with transaction() as (db, now):
            book = book_store.replay(db)
            day = now.astimezone(SHANGHAI).date().isoformat()
            return [{**trade_row(db, trade.id).data, "sellable": trade.sellable(day, calendar) if day in calendar else None}
                    for trade in book.active.values()]

    def detail(db, row):
        return {**row.data,
                "lots": [item.data for item in db.scalars(select(PositionLot).where(PositionLot.trade_id == row.id).order_by(PositionLot.id))],
                "executions": [book_store.fill_view(item) for item in db.scalars(select(Execution).where(
                    Execution.trade_id == row.id).order_by(Execution.id))],
                "events": [event_view(item) for item in db.scalars(select(RiskEvent).where(
                    RiskEvent.trade_id == row.id).order_by(RiskEvent.id.desc()))],
                "reviews": [store.fields(item, "id", "data", "created_at") for item in db.scalars(
                    select(TradeReview).where(TradeReview.trade_id == row.id).order_by(TradeReview.id.desc()))]}

    @api.get("/positions/{identity}")
    @api.get("/trades/{identity}")
    def position_detail(identity: int):
        with Session(get_engine()) as db:
            return detail(db, trade_row(db, identity))

    @api.get("/trades")
    def trades(symbol: str | None = None, status: str | None = None, strategy: str | None = None,
               from_date: date | None = None, to_date: date | None = None):
        query = select(TradeRecord).order_by(TradeRecord.id.desc())
        if symbol:
            query = query.where(TradeRecord.symbol == symbol)
        if status:
            query = query.where(TradeRecord.status == status)
        with Session(get_engine()) as db:
            results = []
            for row in db.scalars(query):
                opened = datetime.fromisoformat(row.data["opened_at"]).astimezone(SHANGHAI).date()
                if (from_date and opened < from_date or to_date and opened > to_date
                        or strategy and strategy.casefold() not in (row.data.get("strategy") or "").casefold()):
                    continue
                results.append(row.data)
            return results

    @api.post("/trades/{identity}/review", status_code=201)
    def review(identity: int, request: Review):
        with transaction() as (db, now):
            trade_row(db, identity)
            row = TradeReview(trade_id=identity, data=request.model_dump(mode="json"), created_at=now.isoformat())
            db.add(row)
            db.flush()
            store.audit(db, "REVIEW_TRADE", "trade", identity, {"review_id": row.id}, now)
            return store.fields(row, "id", "trade_id", "data", "created_at")

    @api.post("/positions/{identity}/add-plan")
    def add_plan(identity: int, request: AddRequest, market=Depends(get_market)):
        calendar = days(market)
        current = store.now_utc()
        day = current.astimezone(SHANGHAI).date().isoformat()
        last = closed_session(calendar, current)
        if not last or day not in calendar or current.astimezone(SHANGHAI).time() >= time(15):
            raise HTTPException(409, "必须在日历确认的当前交易日收盘前计算加仓")
        with transaction() as (db, _):
            trade_row(db, identity)
            symbols = set(book_store.replay(db).active)
        snapshots = shares_bars(market, symbols, last)
        marks = active_marks(snapshots, last)
        with transaction() as (db, now):
            book = book_store.replay(db)
            trade = book.trades.get(identity)
            if trade is None or not trade.quantity or trade.symbol not in marks or not set(book.active).issubset(marks):
                raise HTTPException(409, "持仓或已完成日线不完整")
            security = store.instrument(db, trade.symbol)
            if (security.verified_day != day or security.status != "TRADING" or not security.actions_clear
                    or security.board != "MAIN" or not MAIN_BOARD.fullmatch(trade.symbol)):
                raise HTTPException(409, "交易状态、板块或公司行为未通过确认")
            for existing in db.scalars(select(Plan).where(Plan.symbol == trade.symbol,
                                                         Plan.status.in_(["VALIDATED", "PARTIALLY_FILLED"]))):
                if existing.spec.get("lifecycle_trade_id") == identity:
                    raise HTTPException(409, "已有未完成加仓计划")
            book_store.sync(db, book, now, marks=marks, calendar=calendar, valuation_complete=True)
            balance = store.ledger(db)
            version = store.profile_row(db)
            profile = Profile.model_validate(version.parameters)
            if balance.drawdown is None or balance.drawdown >= profile.drawdown_block:
                raise HTTPException(409, "回撤限制禁止新增风险")
            try:
                price = request.candidate_price or trade.next_add()
                if price is None:
                    raise BookError("尚无可执行的下一 Unit")
                result = add_calculation(trade, balance, profile, security.industry, price, D(marks[trade.symbol]["close"]),
                                         now.isoformat())
            except BookError as exc:
                raise HTTPException(409, str(exc)) from exc
            result.update(profile_id=version.id, trade_day=day, instrument=security, market=marks[trade.symbol])
            if not result["valid"] or request.preview:
                return store.wire(result)
            spec = dict(symbol=trade.symbol, entry=str(price), mode="fixed", trade_day=day,
                        lifecycle_trade_id=identity, strategy=trade.first_plan.get("strategy") or "",
                        entry_reason="海龟顺势加仓", exit_rule="动态共同止损")
            plan = Plan(symbol=trade.symbol, profile_id=version.id, profile_snapshot=version.parameters,
                        spec=spec, validation_snapshot=store.wire(result), status="VALIDATED", revision=1,
                        expires_at=date_time(day), created_at=now.isoformat(), updated_at=now.isoformat())
            db.add(plan)
            db.flush()
            db.add(Reservation(plan_id=plan.id, symbol=trade.symbol, industry=security.industry,
                               cash=str(result["cash_required"]), risk=str(result["risk"])))
            store.audit(db, "VALIDATE_ADD_PLAN", "plan", plan.id, {"trade_id": identity, "calculation": result}, now)
            return store.wire({**result, "plan_id": plan.id})

    @api.get("/positions/{identity}/stop-history")
    def stop_history(identity: int):
        with Session(get_engine()) as db:
            return trade_row(db, identity).data["stops"]

    @api.post("/positions/{identity}/stop")
    def stop(identity: int, request: StopRequest, market=Depends(get_market)):
        calendar = days(market)
        now = store.now_utc()
        today = now.astimezone(SHANGHAI).date().isoformat()
        last = closed_session(calendar, now)
        with Session(get_engine()) as db:
            row = trade_row(db, identity)
            symbol = row.symbol
        snapshots = shares_bars(market, {symbol}, last) if last and request.method != "MANUAL" else {}
        with transaction() as (db, now):
            book = book_store.replay(db)
            trade = book.trades.get(identity)
            if not trade or not trade.quantity:
                raise HTTPException(409, "交易已关闭")
            local = now.astimezone(SHANGHAI)
            if today in calendar and local.time() < time(15):
                effective = max(now.isoformat(), date_time(today, 9), key=datetime.fromisoformat)
            else:
                next_day = min((value for value in calendar if value > today), default=None)
                if not next_day:
                    raise HTTPException(409, "交易日历尚未确认下一交易时段")
                effective = date_time(next_day, 9)
            current = trade.stop_at(effective)
            try:
                if request.method == "MANUAL":
                    price = request.price
                    if price is None or price % D("0.01"):
                        raise BookError("手动止损必须大于零并符合价格步长")
                    snapshot = None
                else:
                    snapshot = snapshots.get(symbol)
                    if snapshot is None:
                        raise BookError("缺少已完成的原始日线")
                    period = Profile.model_validate(store.profile_row(db).parameters).atr_period
                    price = moving_stop(request.method, snapshot, trade, period, request.multiple, last)
                    price = max(price, current or ZERO)
                if price <= ZERO:
                    raise BookError("候选止损无效")
                data = dict(trade_id=identity, method=request.method, new_stop=price, old_stop=current,
                            calculated_at=now, effective_at=effective, reason=request.reason, source="manual",
                            market_snapshot={"provider": snapshot.provider, "day": last,
                                             "as_of": snapshot.as_of, "bars": snapshot.bars[-21:]} if snapshot else None)
                book.apply(0, "STOP", store.wire(data))
            except (BookError, ValueError) as exc:
                raise HTTPException(409, str(exc)) from exc
            event = book_store.log(db, f"stop:{identity}:{now.isoformat()}", "STOP", data, now)
            store.audit(db, "ADJUST_STOP", "trade", identity, {"event_id": event.id, **data}, now)
            book_store.sync(db, book, now, calendar=calendar)
            return store.wire(data)

    @api.get("/account/cash-flows")
    def cash_flows():
        with transaction() as (db, _):
            opening = [store.fields(row, "id", "kind", "amount", "created_at")
                       for row in db.scalars(select(CashEntry).order_by(CashEntry.id))]
            movements = [store.fields(row, "event_id", "trade_id", "kind", "amount", "occurred_at", "detail")
                         for row in db.scalars(select(BookCashFlow).order_by(BookCashFlow.event_id))]
            receivables = sum((trade.receivable for trade in book_store.replay(db).trades.values()), ZERO)
            return store.wire({"balance": db.get(Account, 1).cash,
                               "withdrawable": None, "receivables": receivables, "items": opening + movements})

    @api.post("/account/cash-flows")
    def adjust_cash(request: CashAdjustment):
        with transaction() as (db, now):
            if not store.opening_verified(db):
                raise HTTPException(409, "LIVE 期初现金尚未核对")
            key = f"cash-adjust:{request.request_key}"
            original = db.scalar(select(BookEvent).where(BookEvent.key == key))
            if (request.equity_before is None) != (request.valuation_source is None):
                raise HTTPException(422, "现金流前权益与估值依据需同时填写")
            data = {"amount": str(request.amount), "reason": request.reason, "effective_at": now.isoformat(),
                    "equity_before": str(request.equity_before) if request.equity_before is not None else None,
                    "valuation_source": request.valuation_source, "flow_class": request.flow_class}
            if original:
                previous = {"flow_class": "EXTERNAL", **original.data}
                if any(previous.get(field) != data[field] for field in ("amount","reason","equity_before","valuation_source","flow_class")):
                    raise HTTPException(409, "幂等键已用于其他流水")
                return original.data
            book = book_store.replay(db)
            if request.amount < ZERO and -request.amount > store.ledger(db).available:
                raise HTTPException(409, "人工划出金额超过可用资金")
            shares = sum((D(row.amount) for row in db.scalars(select(CashEntry).where(CashEntry.account_id == 1))), ZERO)
            for prior in db.scalars(select(BookEvent).where(BookEvent.kind == "CASH_ADJUST").order_by(BookEvent.id)):
                shares = unitize_flow(shares, prior.data)["shares_after"]
            evidence = unitize_flow(shares, data)
            data["unitization"] = {key: evidence[key] for key in (
                "equity_before", "equity_after", "nav_before", "nav_after", "shares_before", "shares_after", "status",
            )}
            event = book_store.log(db, key, "CASH_ADJUST", data, now)
            store.audit(db, "CASH_ADJUST", "account", 1, {"event_id": event.id, **data}, now)
            book_store.sync(db, book_store.replay(db), now)
            return store.wire(data)

    @api.get("/account/snapshots")
    def daily_snapshots():
        with Session(get_engine()) as db:
            return [store.fields(row, "day", "complete", "data", "updated_at")
                    for row in db.scalars(select(DailySnapshot).order_by(DailySnapshot.day.desc()))]

    def event_view(row):
        return store.fields(row, "id", "trade_id", "kind", "detail", "recorded_at", "acknowledged_at")

    @api.get("/risk/events")
    def events(kind: str | None = None, unacknowledged: bool = False):
        with Session(get_engine()) as db:
            query = select(RiskEvent).order_by(RiskEvent.id.desc())
            if kind:
                query = query.where(RiskEvent.kind == kind)
            if unacknowledged:
                query = query.where(RiskEvent.acknowledged_at.is_(None))
            return [event_view(row) for row in db.scalars(query)]

    @api.post("/risk/events/{identity}/acknowledge")
    def acknowledge(identity: int):
        with transaction() as (db, now):
            row = db.get(RiskEvent, identity)
            if row is None:
                raise HTTPException(404, "风险事件不存在")
            if row.acknowledged_at is None:
                row.acknowledged_at = now.isoformat()
                store.audit(db, "ACKNOWLEDGE_RISK", "risk_event", identity, {}, now)
            return event_view(row)

    @api.get("/corporate-actions")
    def actions():
        with Session(get_engine()) as db:
            return [store.fields(row, "id", "trade_id", "status", "data")
                    for row in db.scalars(select(CorporateAction).order_by(CorporateAction.id.desc()))]

    @api.post("/corporate-actions", status_code=201)
    def action(request: ActionInput):
        with transaction() as (db, now):
            trade_row(db, request.trade_id)
            data = request.model_dump(mode="json")
            previous = db.scalar(select(CorporateAction).where(CorporateAction.external_key == request.external_key))
            if previous is not None:
                if previous.data != data:
                    raise HTTPException(409, "公司行为标识内容不一致")
                return store.fields(previous, "id", "trade_id", "status", "data")
            row = CorporateAction(external_key=request.external_key, trade_id=request.trade_id, status="SCHEDULED", data=data)
            db.add(row)
            db.flush()
            db.get(Account, 1).complete = False
            store.audit(db, "REGISTER_CORPORATE_ACTION", "corporate_action", row.id, data, now)
            book_store.risk_event(db, f"action:{row.id}", "CORPORATE_ACTION_PENDING",
                                  {"action_id": row.id, "ex_date": data["ex_date"]}, now, row.trade_id)
            return store.fields(row, "id", "trade_id", "status", "data")

    @api.post("/jobs/daily-sync")
    def daily(day: date | None = None, market=Depends(get_market)):
        from .operations import logged_daily
        return logged_daily(get_engine(),market,day)

    return api
