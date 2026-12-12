from contextlib import contextmanager
from datetime import UTC, datetime, time
from decimal import Decimal

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session, object_session

from .market import SHANGHAI
from .plan_risk import Ledger, Security
from .planning_db import Account, Audit, CashEntry, Instrument, Plan, Reservation, RiskProfile
from .planning_types import PlanSpec, Position, Profile

# Stable reference identifiers only. Trading status and industry are separate daily evidence.
CATALOG = {
    "000001": "平安银行", "000002": "万科A", "000333": "美的集团", "000651": "格力电器",
    "000858": "五粮液", "002594": "比亚迪", "600000": "浦发银行", "600036": "招商银行",
    "600519": "贵州茅台", "600900": "长江电力", "601318": "中国平安", "601398": "工商银行",
}


def now_utc():
    return datetime.now(UTC)


def wire(value):
    return jsonable_encoder(value, custom_encoder={Decimal: str})


def fields(row, *names):
    return {name: getattr(row, name) for name in names}


def audit(db, action, entity, identity, detail, now):
    db.add(Audit(action=action, entity=entity, entity_id=str(identity), detail=wire(detail), created_at=now.isoformat()))


def initialize(db, now):
    if db.get(Account, 1) is None:
        from .validation_db import AccountMode

        mode = db.get(AccountMode, 1)
        live = mode is not None and mode.mode == "LIVE"
        opening = "0" if live else "60000"
        db.add(Account(id=1, equity=opening, cash=opening, frozen="0", peak=opening, complete=not live, positions=[]))
        db.flush()
        if not live:
            db.add(CashEntry(account_id=1, kind="EXPERIMENT_INITIALIZATION", amount=opening, created_at=now.isoformat()))
        audit(db, "INITIALIZE", "account", 1, {"opening_cash": opening, "opening_verified": not live}, now)
    if profile_row(db) is None:
        db.add(RiskProfile(parameters=Profile().model_dump(mode="json"), reason="实验默认配置", created_at=now.isoformat()))


def opening_verified(db):
    from .validation_db import AccountMode

    mode = db.get(AccountMode, 1)
    if mode is None or mode.mode != "LIVE":
        return True
    present = db.scalar(select(CashEntry.id).where(CashEntry.account_id == 1,
                                                  CashEntry.kind == "VERIFIED_LIVE_OPENING").limit(1))
    return present is not None



def expiry(db, now):
    from .lifecycle_store import end_plan

    active = db.scalars(select(Plan).where(Plan.status.in_(["VALIDATED", "PARTIALLY_FILLED"]),
                                           Plan.expires_at <= now.isoformat()))
    for plan in list(active):
        end_plan(db, plan, now)
        db.execute(delete(Reservation).where(Reservation.plan_id == plan.id))
        plan.status = "EXPIRED"
        plan.revision += 1
        plan.updated_at = now.isoformat()
        audit(db, "EXPIRE", "plan", plan.id, {}, now)


@contextmanager
def write(engine, clock=now_utc):
    with Session(engine) as db:
        # SQLite serializes writers before any balances or plan revision are read.
        db.execute(text("BEGIN IMMEDIATE"))
        now = clock()
        initialize(db, now)
        expiry(db, now)
        yield db, now
        db.commit()


def profile_row(db):
    return db.scalar(select(RiskProfile).order_by(RiskProfile.id.desc()).limit(1))


def instrument(db, symbol, *, persist=False):
    row = db.get(Instrument, symbol)
    if row is None:
        exchange = "SH" if symbol.startswith("60") else "SZ" if symbol.startswith("00") else "UNKNOWN"
        row = Instrument(symbol=symbol, name=CATALOG.get(symbol, symbol), exchange=exchange,
                         board="UNKNOWN", status="UNKNOWN", actions_clear=False, source="reference_identifier")
        if persist:
            db.add(row)
            db.flush()
    return Security(**fields(row, "symbol", "name", "exchange", "board", "industry", "status",
                            "actions_clear", "verified_day", "source"))


def ledger(db, excluding=None):
    row = db.get(Account, 1)
    query = select(Reservation)
    if excluding is not None:
        query = query.where(Reservation.plan_id != excluding)
    reservations = tuple(Position(symbol=item.symbol, industry=item.industry, capital=item.cash,
                                  cost_risk=item.risk, open_risk=item.risk) for item in db.scalars(query))
    return Ledger(Decimal(row.equity), Decimal(row.cash), Decimal(row.frozen), Decimal(row.peak),
                  row.complete and opening_verified(db), tuple(Position.model_validate(item) for item in row.positions), reservations)


def plan_view(row):
    from .lifecycle_db import Execution

    db = object_session(row)
    reservation = db.get(Reservation, row.id)
    filled = db.scalar(select(func.sum(Execution.fact["quantity"].as_integer())).where(
        Execution.status == "BOOKED", Execution.fact["side"].as_string() == "BUY",
        Execution.fact["plan_id"].as_integer() == row.id))
    return {**fields(row, "id", "symbol", "profile_id", "status", "revision", "spec", "profile_snapshot",
                     "validation_snapshot", "expires_at", "created_at", "updated_at"),
            "reserved_cash": reservation.cash if reservation else "0", "filled_quantity": filled or 0}


def get_plan(db, identity):
    row = db.get(Plan, identity)
    if row is None:
        raise HTTPException(404, "计划不存在")
    return row


def store_spec(row, spec: PlanSpec, profile, now):
    row.symbol = spec.symbol
    row.spec = spec.model_dump(mode="json")
    row.profile_id = profile.id
    row.profile_snapshot = profile.parameters
    row.updated_at = now.isoformat()


def finalize(db, row, spec, profile, result, now):
    if not result["valid"]:
        raise HTTPException(409, detail={"message": "风险校验未通过", "calculation": wire(result)})
    audit(db, "VALIDATE", "plan", row.id,
          {"profile_id": profile.id, "previous_validation": row.validation_snapshot, "calculation": result}, now)
    store_spec(row, spec, profile, now)
    row.status = "VALIDATED"
    row.revision += 1
    row.validation_snapshot = wire(result)
    row.expires_at = datetime.combine(result["trade_day"], time(15), SHANGHAI).astimezone(UTC).isoformat()
    db.merge(Reservation(plan_id=row.id, symbol=spec.symbol, industry=result["instrument"].industry,
                         cash=str(result["cash_required"]), risk=str(result["risk"])))
