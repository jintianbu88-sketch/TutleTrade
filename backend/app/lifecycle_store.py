from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import delete, select

from . import planning_store as store
from .book import Book, BookError, net_exit
from .lifecycle_db import (BookCashFlow, BookEvent, CorporateAction, DailySnapshot, Execution, PositionLot,
                           RiskEvent, TradeRecord)
from .market import SHANGHAI, MarketError
from .planning_db import Account, CashEntry, Plan, Reservation
from .planning_types import Profile
from .risk import ZERO
from .version import STRATEGY_VERSION

D = Decimal


def calendar_dates(market):
    try:
        return {day.isoformat() for day in market.calendar().dates}
    except MarketError:
        return set()


def entries(db):
    return list(db.scalars(select(BookEvent).order_by(BookEvent.id)))


def replay(db, cutoff=None):
    journal = entries(db)
    replacements = {event.data["root"]: event.data["replacement"] for event in journal if event.kind == "CORRECTION"}
    initial = sum((D(item.amount) for item in db.scalars(select(CashEntry).where(CashEntry.account_id == 1))), ZERO)
    book = Book(initial)
    actions = []
    for event in journal:
        if event.kind == "CORRECTION":
            continue
        data = replacements.get(event.id, event.data)
        effective = data.get("calculated_at") or data.get("effective_at") or data.get("fact", {}).get("execution_time") or event.recorded_at
        time = datetime.fromisoformat(effective)
        if cutoff and time > datetime.fromisoformat(cutoff):
            continue
        actions.append((time, event.id, event.kind, data))
    for _, key, kind, data in sorted(actions):
        book.apply(key, kind, data)
    return book


def log(db, key, kind, data, now):
    event = BookEvent(key=key, kind=kind, data=store.wire(data), recorded_at=now.isoformat())
    db.add(event)
    db.flush()
    return event


def risk_event(db, key, kind, detail, now, trade_id=None):
    row = db.scalar(select(RiskEvent).where(RiskEvent.key == key))
    if row is None:
        row = RiskEvent(key=key, kind=kind, trade_id=trade_id, detail=store.wire(detail), recorded_at=now.isoformat())
        db.add(row)
    else:
        updated = store.wire(detail)
        if updated != row.detail:
            row.detail = updated
            row.acknowledged_at = None
    return row


def plan_terms(db, fact):
    version = store.profile_row(db)
    if fact.plan_id is None:
        return {"profile_id": version.id, "profile": version.parameters, "strategy": "", "strategy_version": STRATEGY_VERSION}
    row = db.get(Plan, fact.plan_id)
    if row is None or row.symbol != fact.instrument_id:
        raise BookError("成交证券与计划不一致，或计划不存在")
    snapshot = row.validation_snapshot or {}
    return store.wire(dict(
        id=row.id, entry=row.spec.get("entry"), quantity=snapshot.get("shares"),
        stop=snapshot.get("stop"), n=snapshot.get("indicators", {}).get("atr"),
        risk=snapshot.get("risk"), risk_budget=snapshot.get("risk_budget"), buy_fee=snapshot.get("buy_fee"),
        profile_id=row.profile_id, profile=row.profile_snapshot, strategy=row.spec.get("strategy", ""),
        tags=row.spec.get("tags", []), strategy_version=STRATEGY_VERSION, stop_multiple=row.spec.get("stop_multiple"),
        add_interval=row.spec.get("add_interval"), max_units=row.spec.get("max_units"),
        trade_id=row.spec.get("lifecycle_trade_id"), market_snapshot=snapshot.get("indicators"),
        market_as_of=snapshot.get("as_of"), plan_created_at=row.created_at,
        trade_day=row.spec.get("trade_day"), valid_snapshot=bool(snapshot.get("valid")),
    ))


def fill_view(row):
    return {**row.fact, **row.result, "execution_id": row.id, "trade_id": row.trade_id, "status": row.status,
            "replaces_id": row.replaces_id, "recorded_at": row.recorded_at}


def fact_matches(old, fact):
    return {k: v for k, v in old.fact.items() if k != "request_key"} == {
        k: v for k, v in fact.items() if k != "request_key"
    }


def projected_trade(db, trade, now, mark=None, prior=None, calendar=()):
    prior = prior or {}
    market_time = now.isoformat()
    day = now.astimezone(SHANGHAI).date().isoformat()
    market_price = D(mark["close"]) if mark else None
    risk = trade.risk(market_price, market_time) if trade.quantity else {}
    first = trade.units[0]
    total_pnl = trade.cash_pnl + trade.receivable
    current_pnl = total_pnl + market_price * trade.quantity if market_price is not None else None
    known_days = set(calendar) | trade.dates
    holding_days = [date for date in known_days
                    if trade.opened_at and datetime.fromisoformat(trade.opened_at).astimezone(SHANGHAI).date().isoformat()
                    <= date <= (datetime.fromisoformat(trade.closed_at).astimezone(SHANGHAI).date().isoformat() if trade.closed_at else day)]
    path = prior.get("daily_path", {})
    daily_values = [D(value) for value in path.values()]
    opening = trade.opened_at
    closing = trade.closed_at
    return store.wire(dict(
        id=trade.id, account_id=1, symbol=trade.symbol,
        status="RECONCILIATION_REQUIRED" if trade.reconciliation or (closing and trade.receivable) else "CLOSED" if closing else "OPEN",
        opened_at=opening, closed_at=closing, exit_reason=trade.exit_reason, quantity=trade.quantity,
        sellable=trade.sellable(day, set(calendar)), average_cost=trade.remaining_basis / trade.quantity if trade.quantity else None,
        remaining_basis=trade.remaining_basis, realized_basis=trade.realized_basis,
        first_plan=trade.first_plan, first_average=first.gross / first.quantity, first_quantity=trade.first_quantity,
        first_actual_fees=first.fees, first_exit_cost=trade.first_exit_cost, initial_stop=trade.initial_stop,
        frozen_n=trade.n, current_n=trade.current_n, temporary_r0=trade.temporary_r0, frozen_r0=trade.r0,
        risk_frozen=trade.risk_frozen, stop=trade.stop_at(market_time), stops=trade.stops,
        units=trade.units, next_add=trade.next_add(), max_units=trade.max_units,
        execution_ids=trade.execution_ids, buy_amount=trade.gross_buy, sell_amount=trade.gross_sell,
        total_fees=trade.total_fees, corporate_cash=trade.company_cash, receivables=trade.receivable,
        max_cost_risk=max(trade.max_cost_risk, risk.get("cost_risk") or ZERO, D(prior.get("max_cost_risk") or 0)),
        max_open_risk=max(trade.max_open_risk, risk.get("open_risk") or ZERO, D(prior.get("max_open_risk") or 0)),
        max_cash=trade.max_cash, holding_sessions=len(holding_days),
        holding_sessions_complete=(closing is not None and bool(calendar)
                                   and min(calendar) <= datetime.fromisoformat(opening).astimezone(SHANGHAI).date().isoformat()
                                   and max(calendar) >= datetime.fromisoformat(closing).astimezone(SHANGHAI).date().isoformat()),
        add_count=max(0, len(trade.units) - 1), strategy=trade.first_plan.get("strategy"),
        net_pnl=trade.cash_pnl if closing else None, r_multiple=trade.cash_pnl / trade.r0 if closing and trade.r0 and not trade.reconciliation and not trade.receivable else None,
        current_r=current_pnl / trade.r0 if current_pnl is not None and trade.r0 and not trade.reconciliation else None,
        current_price=market_price, last_fill_price=trade.last_fill_price,
        provisional_risk=trade.risk(trade.last_fill_price, market_time) if trade.quantity and mark is None else None,
        market_day=mark.get("day") if mark else None,
        market_source=mark.get("provider") if mark else None,
        unrealized_pnl=market_price * trade.quantity - trade.remaining_basis if market_price is not None else None,
        market_value=market_price * trade.quantity if market_price is not None else None,
        daily_path=path, mae=min(ZERO, *daily_values) if daily_values else None,
        mfe=max(ZERO, *daily_values) if daily_values else None,
        max_stop_penetration=max(D(prior.get("max_stop_penetration") or 0), risk.get("penetration") or ZERO,
                                 trade.realized_stop_penetration),
        realized_stop_penetration=trade.realized_stop_penetration,
        intraday_mae=None, intraday_mfe=None, estimation_limit="收盘估值；日线无法确定盘中触发次序",
        **risk,
    ))


def pending_for_symbol(db, symbol):
    return db.scalar(select(Execution.id).where(Execution.symbol == symbol,
                                               Execution.status == "RECONCILIATION_REQUIRED").limit(1))


def sync(db, book, now, *, marks=None, calendar=(), valuation_complete=False, corrected_from=None):
    account = db.get(Account, 1)
    account.cash = str(book.cash)
    net_value = book.cash
    exposure = []
    complete = valuation_complete or not book.active
    pending_exec = bool(db.scalar(select(Execution.id).where(Execution.status == "RECONCILIATION_REQUIRED").limit(1)))
    positions = {row.id: row for row in db.scalars(select(TradeRecord))}
    lots = {row.id: row for row in db.scalars(select(PositionLot))}
    mark_map = marks or {}
    for trade in book.trades.values():
        previous = positions.pop(trade.id, None)
        prior = previous.data if previous else {}
        if corrected_from:
            prior = {**prior, "daily_path": {day: value for day, value in prior.get("daily_path", {}).items()
                                             if day < corrected_from}, "max_cost_risk": "0",
                     "max_open_risk": "0", "max_stop_penetration": "0"}
        mark = mark_map.get(trade.symbol)
        data = projected_trade(db, trade, now, mark, prior, calendar)
        pending = pending_for_symbol(db, trade.symbol)
        pending_action = db.scalar(select(CorporateAction.id).where(
            CorporateAction.trade_id == trade.id, CorporateAction.status.in_(["PENDING", "SCHEDULED"])).limit(1))
        if pending or pending_action:
            data["reconciliation_pending"] = True
            if pending or trade.reconciliation:
                data["status"] = "RECONCILIATION_REQUIRED"
        if previous:
            previous.status, previous.data = data["status"], data
        else:
            db.add(TradeRecord(id=trade.id, symbol=trade.symbol, status=data["status"], data=data))
        net_value += trade.receivable
        if trade.quantity:
            security = store.instrument(db, trade.symbol)
            if data["market_value"] is not None:
                net_value += D(data["market_value"])
            complete = (complete and bool(mark) and bool(data.get("complete")) and bool(security.industry)
                        and not pending and not pending_action and trade.risk_frozen)
            exposure.append(dict(symbol=trade.symbol, industry=security.industry or "未知",
                                 capital=trade.remaining_basis, cost_risk=D(data.get("remaining_cost_risk") or 0),
                                 open_risk=D(data.get("open_risk") or 0)))
        for lot in trade.lots:
            old_lot = lots.pop(lot.id, None)
            row = old_lot or PositionLot(id=lot.id, trade_id=trade.id)
            row.trade_id, row.remaining, row.data = trade.id, lot.remaining, store.wire(lot)
            if old_lot is None:
                db.add(row)
    for row in lots.values():
        db.delete(row)
    db.flush()
    for row in positions.values():
        db.delete(row)
    account.positions = store.wire(exposure)
    account.complete = bool(complete and not pending_exec and store.opening_verified(db))
    if (not book.active or valuation_complete) and all(symbol in mark_map for symbol in book.active):
        account.equity = str(net_value)
        if valuation_complete:
            account.peak = str(max(D(account.peak), net_value))
    existing_flows = {row.event_id: row for row in db.scalars(select(BookCashFlow))}
    for event_id, (trade_id, kind, amount, time, detail) in audited_flows(db, book).items():
        row = existing_flows.pop(event_id, None)
        if row:
            row.trade_id, row.kind, row.amount, row.occurred_at, row.detail = trade_id, kind, str(amount), time, detail
        else:
            db.add(BookCashFlow(event_id=event_id, trade_id=trade_id, kind=kind, amount=str(amount),
                                occurred_at=time, detail=detail))
    for row in existing_flows.values():
        db.delete(row)
    if corrected_from:
        for snapshot in db.scalars(select(DailySnapshot).where(DailySnapshot.day >= corrected_from)):
            snapshot.complete = False
            snapshot.data = {**snapshot.data, "invalidated_by_correction": True}


def cash_from_fact(fact):
    gross = D(fact["price"]) * fact["quantity"]
    fees = sum((D(fact[key]) for key in ("commission", "stamp_duty", "transfer_fee", "other_fees")), ZERO)
    return (gross if fact["side"] == "SELL" else -gross) - fees


def audited_flows(db, book):
    flows = dict(book.flows)
    original_amounts = {}
    for event in entries(db):
        if event.kind == "EXECUTION":
            fact = event.data["fact"]
            original = cash_from_fact(fact)
            original_amounts[event.id] = original
            trade_id = book.flows[event.id][0]
            flows[event.id] = (trade_id, fact["side"], original, fact["execution_time"],
                               {"execution_id": event.data["execution_id"]})
        elif event.kind == "CORRECTION":
            root = event.data["root"]
            replacement = event.data["replacement"]
            new = cash_from_fact(replacement["fact"])
            old = original_amounts[root]
            flows[event.id] = (book.flows[root][0], "EXECUTION_CORRECTION", new - old, event.recorded_at,
                               {"execution_id": replacement["execution_id"],
                                "reversal": str(-old), "rebuild": str(new), "root_event": root})
            original_amounts[root] = new
    return flows



def update_plan(db, book, fact, terms, now):
    if fact.plan_id is None or fact.side != "BUY" or not terms.get("quantity"):
        return
    row = db.get(Plan, fact.plan_id)
    count = book.plan_filled.get(row.id, 0)
    left = max(0, terms["quantity"] - count)
    reservation = db.get(Reservation, row.id)
    day = fact.execution_time.astimezone(SHANGHAI).date().isoformat()
    active_until = datetime.fromisoformat(row.expires_at) if row.expires_at else None
    terminated = db.scalar(select(BookEvent.id).where(
        BookEvent.kind == "PLAN_END", BookEvent.data["plan_id"].as_integer() == row.id).limit(1))
    can_reserve = (row.status in {"VALIDATED", "PARTIALLY_FILLED", "FILLED"} and not terminated
                   and day == terms.get("trade_day") and active_until is not None and now < active_until)
    if not left or not can_reserve:
        if reservation:
            db.delete(reservation)
        if not left:
            row.status = "FILLED"
        elif row.status == "FILLED":
            row.status = "EXPIRED"
    else:
        row.status = "PARTIALLY_FILLED"
        fees = Profile.model_validate(terms["profile"]).fees
        entry, stop = D(terms["entry"]), D(terms["stop"])
        buy_turnover = entry * left * (1 + fees.slippage)
        estimated_outlay = buy_turnover + fees.estimate(buy_turnover, sell=False)
        estimated_risk = max(ZERO, estimated_outlay - net_exit(stop, left, fees))
        # Add plans reserve the incremental exposure of the existing position too.
        if terms.get("trade_id"):
            planned = D(terms.get("risk") or 0) * left / terms["quantity"]
            estimated_risk = max(estimated_risk, planned)
        if reservation:
            reservation.cash, reservation.risk = str(estimated_outlay), str(estimated_risk)
        else:
            db.add(Reservation(plan_id=row.id, symbol=row.symbol,
                               industry=store.instrument(db, row.symbol).industry or "未知",
                               cash=str(estimated_outlay), risk=str(estimated_risk)))
    row.revision += 1
    row.updated_at = now.isoformat()


def end_plan(db, plan, now):
    if plan.status != "PARTIALLY_FILLED":
        return
    log(db, f"plan-end:{plan.id}", "PLAN_END", {"plan_id": plan.id, "effective_at": now}, now)
    sync(db, replay(db), now)


def pending(db, row, message, now):
    row.status = "RECONCILIATION_REQUIRED"
    trade = replay(db).active.get(row.symbol)
    if trade is not None:
        row.trade_id = trade.id
        projection = db.get(TradeRecord, trade.id)
        if projection is not None:
            projection.status = "RECONCILIATION_REQUIRED"
            projection.data = {**projection.data, "status": projection.status, "reconciliation_pending": True}
    row.result = {**row.result, "reconciliation_reason": str(message)}
    risk_event(db, f"pending-fill:{row.id}", "EXECUTION_RECONCILIATION",
               {"execution_id": row.id, "symbol": row.symbol, "reason": str(message)}, now, row.trade_id)
    db.get(Account, 1).complete = False
    return fill_view(row)


def record(db, fact, now, calendar, *, original=None, correction_reason=None):
    factual = fact.model_dump(mode="json")
    # Canonical UTC strings are compared lexically, always with identical precision.
    factual["execution_time"] = fact.execution_time.isoformat(timespec="microseconds")
    existing = db.scalar(select(Execution).where(Execution.request_key == fact.request_key))
    if existing is None and original is None and fact.broker_execution_id:
        existing = db.scalar(select(Execution).where(Execution.account_id == 1, Execution.source == fact.source,
                                                     Execution.broker_execution_id == fact.broker_execution_id))
    if existing:
        if not fact_matches(existing, factual) or original is not None and existing.replaces_id != original.id:
            raise HTTPException(409, "幂等键已用于其他成交内容")
        return fill_view(existing)
    if original and original.status == "SUPERSEDED":
        raise HTTPException(409, "只能修正当前成交版本")
    store.instrument(db, fact.instrument_id, persist=True)
    day = fact.execution_time.astimezone(SHANGHAI).date().isoformat()
    owner = db.scalar(select(Execution.id).where(
        Execution.account_id == 1, Execution.source == fact.source,
        Execution.broker_execution_id == fact.broker_execution_id,
    )) if fact.broker_execution_id else None
    row = Execution(symbol=fact.instrument_id, source=fact.source, broker_execution_id=None if owner else fact.broker_execution_id,
                    request_key=fact.request_key, replaces_id=original.id if original else None, status="RECORDED",
                    trade_id=original.trade_id if original else None, fact=factual, result={"trade_date": day},
                    recorded_at=now.isoformat())
    db.add(row)
    db.flush()
    store.audit(db, "RECORD_EXECUTION" if original is None else "CORRECT_EXECUTION", "execution", row.id,
                {"reason": correction_reason, "replaces": row.replaces_id, "fact": factual}, now)
    try:
        if not store.opening_verified(db):
            raise BookError("LIVE 期初现金尚未核对；已保留该成交事实")
        terms = plan_terms(db, fact)
        prior_book = replay(db, factual["execution_time"])
        if not prior_book.active:
            terms["initial_equity"] = str(prior_book.cash + sum((item.receivable for item in prior_book.trades.values()), ZERO))
        if fact.execution_time > now:
            raise BookError("成交时间晚于当前时间")
        if original and original.fact.get("plan_id") != fact.plan_id:
            raise BookError("修正跨计划归属需人工核对")
        if original and owner and owner != original.id and (
                fact.broker_execution_id != original.fact.get("broker_execution_id")
                or fact.source != original.fact.get("source")):
            raise BookError("券商成交号已归属其他事实")
        if original and original.root_event and fact.plan_id is not None:
            root = db.get(BookEvent, original.root_event)
            terms = root.data["plan"]
        warnings = []
        security = store.instrument(db, fact.instrument_id)
        terms.setdefault("entry_reference", {"industry": security.industry, "board": security.board,
                                             "verified_day": security.verified_day})
        if security.board != "MAIN" or security.verified_day != day or security.status != "TRADING" or not security.actions_clear:
            warnings.append("TRADING_RULES_UNVERIFIED_OR_BLOCKED")
        if fact.side == "BUY" and fact.quantity % 100:
            warnings.append("BUY_LOT_RULE")
        if fact.price % D("0.01"):
            warnings.append("TICK_RULE")
        if fact.side == "BUY" and (not terms.get("valid_snapshot") or terms.get("trade_day") != day):
            warnings.append("UNPLANNED_EXECUTION")
        data = dict(fact=factual, execution_id=row.id, plan=terms, trade_date=day,
                    calendar_confirmed=day in calendar, sellable_on=min((d for d in calendar if d > day), default=None),
                    warnings=warnings)
        with db.begin_nested():
            if original and original.root_event:
                root_id = original.root_event
                log(db, f"correction:{row.id}", "CORRECTION", {"root": root_id, "replacement": data}, now)
            else:
                root_id = log(db, f"execution:{row.id}", "EXECUTION", data, now).id
            book = replay(db)
    except BookError as exc:
        return pending(db, row, exc, now)
    row.root_event, row.status = root_id, "BOOKED"
    result = book.fills[row.id]
    row.trade_id, row.result = result["trade_id"], store.wire(result)
    if original:
        original.status = "SUPERSEDED"
        for execution in db.scalars(select(Execution).where(Execution.status == "BOOKED")):
            if execution.id in book.fills:
                corrected = book.fills[execution.id]
                execution.trade_id, execution.result = corrected["trade_id"], store.wire(corrected)
    for violation in result["violations"]:
        risk_event(db, f"fill:{row.id}:{violation}", violation, row.result, now, row.trade_id)
    if result["risk_deviation"] and result["risk_deviation"] > ZERO:
        risk_event(db, f"fill:{row.id}:risk-deviation", "ACTUAL_RISK_EXCEEDED", {"execution_id": row.id, **row.result}, now, row.trade_id)
    trade = book.trades[row.trade_id]
    if fact.side == "BUY":
        profile = Profile.model_validate(store.profile_row(db).parameters)
        risk = trade.risk(fact.price, factual["execution_time"])
        equity = book.cash + fact.price * trade.quantity + trade.receivable
        cap_breaches = []
        if len(book.active) == 1 and trade.remaining_basis > equity * profile.symbol_capital:
            cap_breaches.append("单标的资金占比")
        if (len(book.active) == 1 and max(risk.get("cost_risk") or ZERO, risk.get("remaining_cost_risk") or ZERO)
                > equity * profile.symbol_risk):
            cap_breaches.append("单标的成本风险")
        if risk.get("open_risk") is not None and len(book.active) == 1:
            if risk["open_risk"] > equity * profile.industry_risk:
                cap_breaches.append("行业开放风险")
            if risk["open_risk"] > equity * profile.portfolio_risk:
                cap_breaches.append("组合开放风险")
        if cap_breaches:
            risk_event(db, f"fill:{row.id}:limits", "ACTUAL_RISK_EXCEEDED",
                       {"execution_id": row.id, "limits": cap_breaches, "valuation_basis": "成交价参考", **risk}, now, row.trade_id)
    update_plan(db, book, fact, terms, now)
    if fact.plan_id and db.get(Plan, fact.plan_id).status in {"CANCELLED", "EXPIRED"}:
        # Late reporting still records the fill. An already terminated plan has no live remainder.
        end_key = f"late-plan-end:{row.id}"
        log(db, end_key, "PLAN_END", {"plan_id": fact.plan_id, "effective_at": now}, now)
        book = replay(db)
    original_day = datetime.fromisoformat(original.fact["execution_time"]).astimezone(SHANGHAI).date().isoformat() if original else None
    sync(db, book, now, calendar=calendar, corrected_from=min(day, original_day) if original_day else None)
    return fill_view(row)
