from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import planning_store as store
from .lifecycle_db import BookCashFlow
from .lifecycle_store import end_plan
from .market import SHANGHAI, Adjustment, MarketError, MarketService
from .plan_risk import calculate
from .planning_db import Audit, CashEntry, Instrument, Plan, Reservation, RiskProfile, WatchItem
from .planning_market import indicators, market_inputs
from .planning_types import PlanEdit, PlanSpec, Profile, ProfileInput, Symbol, WatchInput, WatchPatch
from .risk import ZERO


def router(get_engine, get_market):
    api = APIRouter(prefix="/api")

    def transaction():
        return store.write(get_engine(), store.now_utc)

    def current_profile(db):
        version = store.profile_row(db)
        return version, Profile.model_validate(version.parameters)

    @api.get("/account/summary")
    def account():
        with transaction() as (db, now):
            balance = store.ledger(db)
            row, profile = current_profile(db)
            position_risk = sum((p.open_risk for p in balance.positions), ZERO)
            planned_risk = sum((p.open_risk for p in balance.reservations), ZERO)
            return store.wire({
                "equity": balance.equity, "cash": balance.cash, "frozen": balance.frozen,
                "reserved": balance.reserved, "available": balance.available, "drawdown": balance.drawdown,
                "complete": balance.complete, "risk_budget": balance.equity * profile.first_risk,
                "remaining_portfolio_risk": max(ZERO, balance.equity * profile.portfolio_risk - position_risk - planned_risk),
                "profile_id": row.id, "updated_at": now, "position_risk": position_risk, "reserved_risk": planned_risk,
                "position_count": len(balance.positions) if balance.complete else None,
            })

    @api.get("/account/ledger")
    def cash_ledger():
        with transaction() as (db, _):
            opening = [store.fields(row, "id", "kind", "amount", "created_at")
                       for row in db.scalars(select(CashEntry).order_by(CashEntry.id.desc()))]
            movements = [{"id": -row.event_id, "kind": row.kind, "amount": row.amount, "created_at": row.occurred_at}
                         for row in db.scalars(select(BookCashFlow).order_by(BookCashFlow.event_id.desc()))]
            return movements + opening

    @api.get("/instruments/search")
    def search(q: str = Query(default="", max_length=100)):
        with Session(get_engine()) as db:
            registered = {row.symbol: row.name for row in db.scalars(select(Instrument))}
            catalog = store.CATALOG | registered
            if len(q) == 6 and q.isascii() and q.isdigit() and q not in catalog:
                catalog[q] = q
            query = q.strip().casefold()
            symbols = [code for code, name in catalog.items() if query in code or query in name.casefold()]
            return [store.instrument(db, code) for code in sorted(symbols, key=lambda code: (code != query, code))[:50]]

    @api.get("/market/{symbol}/bars")
    def bars(symbol: Symbol, start: date | None = None, end: date | None = None,
             adjustment: Adjustment = Adjustment.RAW, market: MarketService = Depends(get_market)):
        today = market.clock().astimezone(SHANGHAI).date()
        last = end or today
        try:
            return market.daily_bars(symbol, start or last - timedelta(days=550), last, adjustment)
        except MarketError as exc:
            raise HTTPException(502, "上游日线行情不可用或数据异常") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @api.get("/market/{symbol}/indicators")
    def market_metrics(symbol: Symbol, market: MarketService = Depends(get_market)):
        today = market.clock().astimezone(SHANGHAI).date()
        data = market_inputs(market, symbol, today)
        if data.snapshot is None:
            raise HTTPException(502, data.error)
        with transaction() as (db, _):
            _, profile = current_profile(db)
            security = store.instrument(db, symbol)
        stats = indicators(data.snapshot, profile.atr_period, data.calendar_days)
        return store.wire({
            **stats, "instrument": security, "as_of": data.snapshot.as_of, "provider": data.snapshot.provider,
            "adjustment": data.snapshot.adjustment,
            "complete": stats["atr"] is not None and data.expected_day == stats["date"]
                        and all(bar.volume is not None for bar in data.snapshot.bars[-60:]),
            "trading_status": security.status if security.verified_day == today.isoformat() else "UNKNOWN",
            "expected_date": data.expected_day,
        })

    def watch_view(db, row):
        return {**store.fields(row, "id", "symbol", "reason", "entry_condition", "tags", "note", "created_at"),
                "instrument": store.instrument(db, row.symbol)}

    @api.get("/watchlist")
    def watchlist(q: str = Query(default="", max_length=100), sort: str = Query(default="created", pattern="^(created|symbol|name)$")):
        with Session(get_engine()) as db:
            items = [watch_view(db, row) for row in db.scalars(select(WatchItem).order_by(WatchItem.id.desc()))]
            term = q.strip().casefold()
            items = [item for item in items if term in item["symbol"] or term in item["instrument"].name.casefold()
                     or term in " ".join(item["tags"]).casefold() or term in item["note"].casefold()]
            if sort == "symbol":
                items.sort(key=lambda item: item["symbol"])
            if sort == "name":
                items.sort(key=lambda item: item["instrument"].name)
            return items

    @api.post("/watchlist", status_code=201)
    def watch_add(request: WatchInput):
        with transaction() as (db, now):
            if db.scalar(select(WatchItem.id).where(WatchItem.symbol == request.symbol)):
                raise HTTPException(409, "该股票已在观察池")
            store.instrument(db, request.symbol, persist=True)
            row = WatchItem(**request.model_dump(), created_at=now.isoformat())
            db.add(row)
            db.flush()
            store.audit(db, "ADD", "watchlist", row.id, request.model_dump(), now)
            return watch_view(db, row)

    def watch_get(db, identity):
        row = db.get(WatchItem, identity)
        if row is None:
            raise HTTPException(404, "观察项不存在")
        return row

    @api.patch("/watchlist/{identity}")
    def watch_update(identity: int, request: WatchPatch):
        with transaction() as (db, now):
            row = watch_get(db, identity)
            updates = request.model_dump(exclude_none=True)
            store.audit(db, "EDIT", "watchlist", identity,
                        {"before": store.fields(row, *updates), "after": updates}, now)
            for field, value in updates.items():
                setattr(row, field, value)
            return watch_view(db, row)

    @api.delete("/watchlist/{identity}", status_code=204)
    def watch_remove(identity: int):
        with transaction() as (db, now):
            row = watch_get(db, identity)
            store.audit(db, "DELETE", "watchlist", identity, {"symbol": row.symbol}, now)
            db.delete(row)

    def normalized(spec, now):
        if spec.trade_day is None:
            return spec.model_copy(update={"trade_day": now.astimezone(SHANGHAI).date()})
        return spec

    def try_calculate(db, spec, profile, inputs, market, now, excluding=None):
        security = store.instrument(db, spec.symbol)
        return calculate(spec, store.ledger(db, excluding), profile, security, inputs, now, int(market.ttl.total_seconds()))

    @api.post("/plans/calculate")
    def preview(request: PlanSpec, market: MarketService = Depends(get_market)):
        spec = normalized(request, store.now_utc())
        inputs = market_inputs(market, spec.symbol, spec.trade_day)
        with transaction() as (db, now):
            version, profile = current_profile(db)
            return store.wire({"profile_id": version.id, **try_calculate(db, spec, profile, inputs, market, now)})

    @api.post("/plans", status_code=201)
    def create(request: PlanSpec):
        with transaction() as (db, now):
            spec = normalized(request, now)
            store.instrument(db, spec.symbol, persist=True)
            row = Plan(revision=1, status="DRAFT", created_at=now.isoformat())
            store.store_spec(row, spec, store.profile_row(db), now)
            db.add(row)
            db.flush()
            store.audit(db, "CREATE", "plan", row.id, row.spec, now)
            return store.plan_view(row)

    @api.get("/plans")
    def list_plans():
        with transaction() as (db, _):
            return [store.plan_view(row) for row in db.scalars(select(Plan).order_by(Plan.id.desc()))]

    @api.get("/plans/{identity}")
    def detail(identity: int):
        with transaction() as (db, _):
            return store.plan_view(store.get_plan(db, identity))

    @api.patch("/plans/{identity}")
    def edit(identity: int, request: PlanEdit, market: MarketService = Depends(get_market)):
        spec = normalized(PlanSpec.model_validate(request.model_dump(exclude={"revision"})), store.now_utc())
        with Session(get_engine()) as db:
            requires_market = store.get_plan(db, identity).status == "VALIDATED"
        inputs = market_inputs(market, spec.symbol, spec.trade_day) if requires_market else None
        with transaction() as (db, now):
            row = store.get_plan(db, identity)
            if row.spec.get("lifecycle_trade_id") or row.revision != request.revision or row.status not in {"DRAFT", "VALIDATED"}:
                raise HTTPException(409, "计划已变更或不可编辑，请刷新")
            version, profile = current_profile(db)
            store.instrument(db, spec.symbol, persist=True)
            store.audit(db, "EDIT", "plan", row.id, {"before": row.spec, "after": spec.model_dump(mode="json")}, now)
            if row.status == "VALIDATED":
                if inputs is None:
                    raise HTTPException(409, "计划状态已变更，请刷新")
                result = try_calculate(db, spec, profile, inputs, market, now, excluding=identity)
                store.finalize(db, row, spec, version, result, now)
            else:
                store.store_spec(row, spec, version, now)
                row.revision += 1
            return store.plan_view(row)

    @api.post("/plans/{identity}/validate")
    def validate(identity: int, market: MarketService = Depends(get_market)):
        with Session(get_engine()) as db:
            row = store.get_plan(db, identity)
            if row.spec.get("lifecycle_trade_id"):
                raise HTTPException(409, "请通过持仓管理重新计算加仓计划")
            revision = row.revision
            spec = PlanSpec.model_validate(row.spec)
        inputs = market_inputs(market, spec.symbol, spec.trade_day)
        with transaction() as (db, now):
            row = store.get_plan(db, identity)
            if row.revision != revision or row.status not in {"DRAFT", "VALIDATED"}:
                raise HTTPException(409, "计划已变更或不可校验，请刷新")
            version, profile = current_profile(db)
            result = try_calculate(db, spec, profile, inputs, market, now, excluding=identity)
            store.finalize(db, row, spec, version, result, now)
            return store.plan_view(row)

    @api.post("/plans/{identity}/cancel")
    def cancel(identity: int):
        with transaction() as (db, now):
            row = store.get_plan(db, identity)
            if row.status == "CANCELLED":
                return store.plan_view(row)
            if row.status not in {"DRAFT", "VALIDATED", "PARTIALLY_FILLED"}:
                raise HTTPException(409, "当前状态不可取消")
            end_plan(db, row, now)
            db.execute(delete(Reservation).where(Reservation.plan_id == identity))
            row.status = "CANCELLED"
            row.revision += 1
            row.updated_at = now.isoformat()
            store.audit(db, "CANCEL", "plan", row.id, {}, now)
            return store.plan_view(row)

    @api.get("/risk/portfolio")
    def portfolio():
        with transaction() as (db, _):
            balance = store.ledger(db)
            _, profile = current_profile(db)
            industries = {}
            for entry in balance.positions + balance.reservations:
                industries[entry.industry] = industries.get(entry.industry, ZERO) + entry.open_risk
            actual = sum((item.open_risk for item in balance.positions), ZERO)
            planned = sum((item.open_risk for item in balance.reservations), ZERO)
            limit = balance.equity * profile.portfolio_risk
            return store.wire({
                "complete": balance.complete, "equity": balance.equity, "cash_reserved": balance.reserved,
                "position_risk": actual, "planned_risk": planned, "portfolio_limit": limit,
                "portfolio_utilization": (actual + planned) / limit if limit and balance.complete else None,
                "industry_limit": balance.equity * profile.industry_risk, "industry_risk": industries,
            })

    def version_view(row):
        return store.fields(row, "id", "previous_id", "parameters", "reason", "created_at")

    @api.get("/risk/profiles")
    def profiles():
        with transaction() as (db, _):
            return [version_view(row) for row in db.scalars(select(RiskProfile).order_by(RiskProfile.id.desc()))]

    @api.post("/risk/profiles", status_code=201)
    def profile_create(request: ProfileInput):
        with transaction() as (db, now):
            previous = store.profile_row(db)
            row = RiskProfile(previous_id=previous.id, parameters=request.parameters.model_dump(mode="json"),
                              reason=request.reason, created_at=now.isoformat())
            db.add(row)
            db.flush()
            for plan in list(db.scalars(select(Plan).where(Plan.status.in_(["VALIDATED", "PARTIALLY_FILLED"])))):
                partial = plan.status == "PARTIALLY_FILLED"
                end_plan(db, plan, now)
                db.execute(delete(Reservation).where(Reservation.plan_id == plan.id))
                plan.status = "CANCELLED" if partial or plan.spec.get("lifecycle_trade_id") else "DRAFT"
                plan.revision += 1
                plan.updated_at = now.isoformat()
                store.audit(db, "REQUIRE_REVALIDATION", "plan", plan.id, {"active_profile_id": row.id}, now)
            store.audit(db, "CREATE_VERSION", "risk_profile", row.id,
                        {"old": previous.parameters, "new": row.parameters, "reason": request.reason}, now)
            return version_view(row)

    @api.get("/audit")
    def audit_history():
        with Session(get_engine()) as db:
            return [store.fields(row, "id", "action", "entity", "entity_id", "detail", "created_at")
                    for row in db.scalars(select(Audit).order_by(Audit.id.desc()).limit(100))]

    return api
