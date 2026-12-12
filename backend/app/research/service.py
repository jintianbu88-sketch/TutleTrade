"""Read a consistent research snapshot from the selected, physically isolated database."""
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text

from ..lifecycle_db import BookCashFlow, CorporateAction, DailySnapshot, Execution, RiskEvent, TradeRecord
from ..lifecycle_store import replay
from ..market import SHANGHAI
from ..planning_db import CashEntry
from .attribution import USER_VIOLATIONS
from .core import D, ZERO, dec
from .scope import ResearchScope


def local_day(when):
    return datetime.fromisoformat(when).astimezone(SHANGHAI).date().isoformat() if when else None


def attributes(trade, executions):
    plan = trade.get("first_plan") or {}
    reference = plan.get("entry_reference") or {}
    market = plan.get("market_snapshot") or {}
    entry_day = local_day(trade["opened_at"])
    evidence_time = plan.get("market_as_of")
    timely = (market.get("date") and market["date"] < entry_day and evidence_time
              and datetime.fromisoformat(evidence_time) <= datetime.fromisoformat(trade["opened_at"]))
    ma20 = dec(market.get("ma20")) if timely else None
    ma60 = dec(market.get("ma60")) if timely else None
    volatility = dec(market.get("atr_ratio")) if timely else None
    regime = ("上行" if ma20 > ma60 else "下行" if ma20 < ma60 else "横盘") if ma20 and ma60 else None
    days = trade.get("holding_sessions") if trade.get("holding_sessions_complete") else None
    evaluable = [row for row in executions if row.get("plan_verified") and row["status"] == "BOOKED"]
    flags = {flag for row in executions if row["status"] == "BOOKED" for flag in row.get("violations", [])}
    compliant = "偏离" if flags.intersection(USER_VIOLATIONS) else "可评估项未见偏离" if evaluable else None
    exit_day = local_day(trade.get("closed_at"))
    return dict(entry_strategy=trade.get("strategy") or None, exit_strategy=trade.get("exit_reason") or None,
                strategy_version=plan.get("strategy_version"), risk_profile_version=plan.get("profile_id"),
                industry=reference.get("industry"), board=reference.get("board"),
                atr_range=("<2%" if volatility<D(".02") else "2%–5%" if volatility<D(".05") else "≥5%") if volatility is not None else None,
                holding_period=("≤5日" if days<=5 else "6–20日" if days<=20 else ">20日") if days is not None else None,
                add_count=trade.get("add_count"), market_regime=regime, market_regime_version="entry-ma20-ma60/v1",
                entry_month=entry_day[:7], exit_month=exit_day[:7] if exit_day else None,
                tags=(plan.get("tags") or []) if not plan.get("plan_created_at")
                or datetime.fromisoformat(plan["plan_created_at"])<=datetime.fromisoformat(trade["opened_at"]) else [],
                rule_compliance=compliant)


@dataclass
class ResearchData:
    kind: str
    trades: list
    snapshots: list
    flows: list
    opening: object
    executions: list
    events: list
    revision: str
    as_of: str | None
    scope_excluded: int


def read(db, account_id=1):
    db.execute(text("BEGIN"))
    scope = db.get(ResearchScope, account_id)
    if not scope:
        return None
    records = list(db.scalars(select(TradeRecord).order_by(TradeRecord.id)))
    snapshots = [{"day":row.day,"complete":row.complete,"data":row.data,"updated_at":row.updated_at}
                 for row in db.scalars(select(DailySnapshot).order_by(DailySnapshot.day))]
    execs = [{"id":row.id,"trade_id":row.trade_id,"status":row.status,"recorded_at":row.recorded_at,
              **row.fact,**row.result} for row in db.scalars(select(Execution).order_by(Execution.id))]
    actions = list(db.scalars(select(CorporateAction).order_by(CorporateAction.id)))
    events = [{"id":row.id,"key":row.key,"kind":row.kind,"trade_id":row.trade_id,"detail":row.detail,"recorded_at":row.recorded_at}
              for row in db.scalars(select(RiskEvent).order_by(RiskEvent.id))]
    opening_entries = list(db.scalars(select(CashEntry).where(CashEntry.account_id==account_id).order_by(CashEntry.id)))
    opening = sum((dec(row.amount) for row in opening_entries),ZERO) if opening_entries else None
    flows = [{"id":-row.id,"kind":row.kind,"amount":row.amount,"day":local_day(row.created_at),"occurred_at":row.created_at}
             for row in opening_entries]
    flows.extend({"id":row.event_id,"kind":row.kind,"trade_id":row.trade_id,"amount":row.amount,
                  "day":local_day(row.occurred_at),"occurred_at":row.occurred_at,**row.detail}
                 for row in db.scalars(select(BookCashFlow).order_by(BookCashFlow.event_id)))
    booked = defaultdict(list)
    suspect = set()
    excluded_ids = set()
    excluded_symbols = set()
    for row in execs:
        booked[row["trade_id"]].append(row)
        source = row.get("source","").casefold()
        source_kind = "test" if source.startswith(("synthetic","test")) else "backtest" if source.startswith("backtest") else None
        if source_kind and scope.kind != source_kind:
            excluded_ids.add(row["trade_id"])
            excluded_symbols.add(row["instrument_id"])
        if row["status"]=="RECONCILIATION_REQUIRED":
            suspect.add(row["trade_id"])
    pending = {action.trade_id for action in actions if action.status!="APPLIED"}
    book = replay(db) if records else None
    trade_rows = []
    for row in records:
        if row.id in excluded_ids or row.symbol in excluded_symbols:
            excluded_ids.add(row.id)
            continue
        trade = dict(row.data)
        trade["ledger_unreconciled"] = (row.id in suspect or row.id in pending or bool(dec(trade.get("receivables") or 0)))
        if book and row.id in book.trades:
            from ..planning_store import wire
            trade["units"] = wire(book.trades[row.id].units)
        trade["attributes"] = attributes(trade,booked[row.id])
        trade_rows.append(trade)
    foreign_marks = any(
        str(position.get("market_source") or "").startswith("synthetic") for item in snapshots
        for position in item["data"].get("positions", {}).values()
    ) and scope.kind != "test"
    if (excluded_symbols or foreign_marks) and snapshots:
        # An account-level snapshot cannot be separated into verified and contaminating equity.
        snapshots = [{**item,"complete":False,"data":{} } for item in snapshots]
        flows = [row for row in flows if row["id"] < 0]
        events = [row for row in events if row["trade_id"] not in excluded_ids and row["trade_id"] is not None]
    if excluded_symbols:
        execs = [row for row in execs if row["instrument_id"] not in excluded_symbols]
        events = [row for row in events if row["trade_id"] not in excluded_ids and row["trade_id"] is not None]
    contents = dict(kind=scope.kind,trades=trade_rows,snapshots=snapshots,executions=execs,events=events,flows=flows,
                    scope_excluded=len(excluded_ids-{None}))
    revision = hashlib.sha256(json.dumps(contents,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    times = [row["updated_at"] for row in snapshots] + [row["recorded_at"] for row in execs+events] + [row["occurred_at"] for row in flows]
    return ResearchData(scope.kind,trade_rows,snapshots,flows,opening,execs,events,revision,max(times,default=None),len(excluded_ids-{None}))


def filter_trades(trades, filters):
    def includes(trade):
        day = local_day(trade.get("closed_at")) or local_day(trade["opened_at"])
        attrs = trade["attributes"]
        return ((not filters["start"] or day>=filters["start"]) and (not filters["end"] or day<=filters["end"])
                and (not filters["strategy_version"] or attrs["strategy_version"]==filters["strategy_version"])
                and (not filters["industry"] or attrs["industry"]==filters["industry"])
                and (not filters["tag"] or filters["tag"] in attrs["tags"])
                and (not filters["risk_profile_version"] or attrs["risk_profile_version"]==filters["risk_profile_version"]))
    return [trade for trade in trades if includes(trade)]


def reliability_flags(trades, rs):
    exclusions = Counter()
    for trade, _ in rs:
        if not trade.get("holding_sessions_complete"):
            exclusions["持仓日历覆盖不全"] += 1
        if not trade.get("daily_path"):
            exclusions["缺少收盘交易路径"] += 1
    return dict(exclusions)
