from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select

from . import lifecycle_store as lifecycle
from .book import BookError, tick_down
from .lifecycle_db import BookEvent, CorporateAction, DailySnapshot, Execution, TradeRecord
from .market import SHANGHAI, Adjustment, MarketError
from .planning_store import audit, instrument, wire
from .risk import ZERO, atr

D = Decimal


def date_time(day, hour=15):
    return datetime.combine(date.fromisoformat(day), time(hour), SHANGHAI).astimezone(UTC).isoformat()


def shares_bars(market, symbols, day, start=None):
    end = date.fromisoformat(day)
    start = start or end - timedelta(days=410)
    result = {}
    for symbol in sorted(symbols):
        try:
            result[symbol] = market.daily_bars(symbol, start, end, Adjustment.RAW)
        except (MarketError, ValueError):
            continue
    return result


def active_marks(snapshots, day):
    return {symbol: dict(day=day, close=snapshot.bars[-1].close, provider=snapshot.provider)
            for symbol, snapshot in snapshots.items() if snapshot.bars[-1].day.isoformat() == day}


def moving_stop(method, snapshot, trade, period, multiple, close_day):
    bars = [bar for bar in snapshot.bars if bar.day.isoformat() <= close_day]
    if not bars or bars[-1].day.isoformat() != close_day:
        raise BookError("缺少当日已完成行情")
    if method.startswith("DONCHIAN_"):
        width = int(method.split("_")[1])
        if len(bars) < width:
            raise BookError("唐奇安窗口历史不足")
        return tick_down(min(bar.low for bar in bars[-width:]))
    if len(bars) <= period:
        raise BookError("ATR 历史不足")
    opened = datetime.fromisoformat(trade.opened_at).astimezone(SHANGHAI).date()
    if bars[0].day > opened:
        raise BookError("缺少完整持仓期间的最高价历史")
    if any(item["method"] == "CORPORATE_ACTION" for item in trade.stops):
        raise BookError("发生除权，未经同口径复核的历史行情不能用于移动止损")
    n = atr(bars, completed_through=bars[-1].day, period=period)
    return tick_down(max(bar.high for bar in bars if bar.day >= opened) - multiple * n)


def process_actions(db, day, calendar, now):
    actions = db.scalars(select(CorporateAction).where(CorporateAction.status.in_(["SCHEDULED", "PENDING"])))
    for action in list(actions):
        data = action.data
        if data["ex_date"] > day:
            continue
        if data["ex_date"] not in calendar or data["record_date"] not in calendar:
            action.status = "PENDING"
            lifecycle.risk_event(db, f"action:{action.id}", "CORPORATE_ACTION_PENDING",
                                 {"reason": "公司行为登记日或除权日未获日历确认"}, now, action.trade_id)
            continue
        try:
            with db.begin_nested():
                entitlement = lifecycle.replay(db, date_time(data["record_date"])).trades.get(action.trade_id)
                if not entitlement or not entitlement.quantity:
                    raise BookError("股权登记日持仓待核对")
                payload = {**data, "action_id": action.id, "reason": f"公司行为 {data['kind']}"}
                ex = data["ex_date"]
                if data["kind"] == "DIVIDEND" and data.get("cash_amount") is not None and data.get("payment_date"):
                    if db.scalar(select(BookEvent.id).where(BookEvent.key == f"action:{action.id}:entitlement")) is None:
                        held = {}
                        for lot in entitlement.lots:
                            if lot.remaining:
                                held[str(lot.unit)] = held.get(str(lot.unit), 0) + lot.remaining
                        total = D(data["cash_amount"])
                        remaining = total
                        allocation = {}
                        for index, (unit, quantity) in enumerate(held.items()):
                            portion = remaining if index == len(held)-1 else total * quantity / entitlement.quantity
                            allocation[unit] = portion
                            remaining -= portion
                        lifecycle.log(db, f"action:{action.id}:entitlement", "ACTION_ENTITLEMENT",
                                      {**payload, "units": allocation, "effective_at": date_time(ex, 9)}, now)
                    if data["payment_date"] <= day:
                        lifecycle.log(db, f"action:{action.id}:payment", "ACTION_PAYMENT",
                                      {**payload, "effective_at": date_time(data["payment_date"], 0)}, now)
                        action.status = "APPLIED"
                    else:
                        action.status = "SCHEDULED"
                elif data["kind"] in {"BONUS", "TRANSFER", "SPLIT", "MERGE"} and data.get("share_factor") and data.get("price_factor"):
                    before = lifecycle.replay(db, date_time(ex, 8)).trades.get(action.trade_id)
                    if not before or before.quantity != entitlement.quantity:
                        raise BookError("登记日至除权日持仓发生变动，需人工分配权益")
                    lifecycle.log(db, f"action:{action.id}:shares", "ACTION_SHARES",
                                  {**payload, "effective_at": date_time(ex, 9)}, now)
                    action.status = "APPLIED"
                else:
                    raise BookError("缺少可信调整参数或属于复杂公司行为")
                lifecycle.replay(db)
        except BookError as exc:
            action.status = "PENDING"
            lifecycle.risk_event(db, f"action:{action.id}", "CORPORATE_ACTION_PENDING", {"reason": str(exc)}, now, action.trade_id)
        if action.status == "APPLIED":
            audit(db, "APPLY_CORPORATE_ACTION", "corporate_action", action.id, data, now)


def synchronize(db, day, now, calendar, snapshots):
    process_actions(db, day, calendar, now) if day in calendar else None
    cutoff = date_time(day) if day in calendar else None
    if cutoff is None:
        lifecycle.risk_event(db, f"daily:{day}:calendar", "CALENDAR_UNVERIFIED",
                             {"day": day, "reason": "交易日历缺失或所选日期非交易日"}, now)
        return {"day": day, "complete": False, "status": "CALENDAR_UNVERIFIED"}
    book = lifecycle.replay(db, cutoff)
    marks = active_marks(snapshots, day)
    next_day = min((date for date in calendar if date > day), default=None)
    session_open = date_time(day, 9)
    snapshot_trades = {}
    for trade in book.trades.values():
        opened_day = datetime.fromisoformat(trade.opened_at).astimezone(SHANGHAI).date().isoformat()
        closed_day = datetime.fromisoformat(trade.closed_at).astimezone(SHANGHAI).date().isoformat() if trade.closed_at else None
        if not trade.quantity and closed_day != day:
            continue
        snapshot = snapshots.get(trade.symbol)
        mark = marks.get(trade.symbol)
        if trade.quantity and not mark:
            lifecycle.risk_event(db, f"daily:{day}:{trade.id}:missing", "MARKET_DATA_MISSING",
                                 {"day": day, "symbol": trade.symbol}, now, trade.id)
        data = lifecycle.projected_trade(db, trade, datetime.fromisoformat(cutoff), mark, calendar=calendar)
        data["sellable_next_session"] = trade.sellable(next_day, calendar) if next_day else None
        if mark and trade.quantity:
            bar = snapshot.bars[-1]
            stop = trade.stop_at(session_open) or trade.stop_at(cutoff)
            trigger = trade.next_add()
            if trigger and bar.high >= trigger:
                lifecycle.risk_event(db, f"daily:{day}:{trade.id}:add", "ADD_CANDIDATE",
                                     {"day": day, "trigger": trigger, "observed_high": bar.high}, now, trade.id)
            if stop and bar.low <= stop:
                opened_intraday = opened_day == day
                security = instrument(db, trade.symbol)
                previous = snapshot.bars[-2].close if len(snapshot.bars) > 1 else None
                verified_main = security.board == "MAIN" and security.verified_day == day and security.status == "TRADING" and security.actions_clear
                lower = (previous * D("0.90")).quantize(D("0.01"), rounding="ROUND_HALF_UP") if previous and verified_main else None
                limit_locked = lower is not None and bar.high == bar.low == lower
                penetration = max(ZERO, stop - bar.open) * trade.quantity if not opened_intraday else None
                detail = {"day": day, "stop": stop, "open": bar.open, "low": bar.low, "penetration": penetration,
                          "intraday_order_unknown": opened_intraday or bool(trigger and bar.high >= trigger)
                                                    or any(item["method"] == "TURTLE_ADD" and item["effective_at"][:10] == day for item in trade.stops),
                          "t_plus_one_blocked": trade.sellable(day, calendar) < trade.quantity,
                          "limit_down_locked": limit_locked, "requires_manual_execution": True}
                lifecycle.risk_event(db, f"daily:{day}:{trade.id}:stop", "STOP_TRIGGERED", detail, now, trade.id)
                if detail["intraday_order_unknown"]:
                    lifecycle.risk_event(db, f"daily:{day}:{trade.id}:order", "INTRADAY_ORDER_UNKNOWN", detail, now, trade.id)
                if penetration:
                    lifecycle.risk_event(db, f"daily:{day}:{trade.id}:gap", "STOP_BREACHED", detail, now, trade.id)
                    risk = trade.risk(min(bar.open, bar.close), cutoff)
                    data["exit_risk_after_gap"] = wire(risk)
                    data["max_stop_penetration"] = str(max(D(data["max_stop_penetration"]), penetration))
                if detail["t_plus_one_blocked"] or limit_locked:
                    lifecycle.risk_event(db, f"daily:{day}:{trade.id}:execution-block", "EXIT_EXECUTION_BLOCKED", detail, now, trade.id)
            if next_day:
                try:
                    candidate = moving_stop("ATR_TRAIL", snapshot, trade, trade.first_plan["profile"]["atr_period"],
                                            trade.stop_multiple, day)
                except (BookError, ValueError):
                    candidate = None
                if candidate is not None and trade.stop_at(cutoff) is not None and candidate > trade.stop_at(cutoff):
                    data["next_stop"] = {"price": str(candidate), "effective_at": date_time(next_day, 9), "method": "ATR_TRAIL"}
        if not trade.quantity or mark:
            data["path_value"] = str(trade.cash_pnl + trade.receivable + D(data.get("market_value") or 0))
        snapshot_trades[str(trade.id)] = data
    pending_book = db.scalar(select(Execution.id).where(
        Execution.status == "RECONCILIATION_REQUIRED",
        Execution.result["trade_date"].as_string() <= day,
    ).limit(1))
    pending_actions = db.scalar(select(CorporateAction.id).where(
        CorporateAction.status == "PENDING", CorporateAction.data["ex_date"].as_string() <= day,
    ).limit(1))
    complete = all(symbol in marks for symbol in book.active) and not (pending_book or pending_actions)
    receivables = sum((trade.receivable for trade in book.trades.values()), ZERO)
    equity = book.cash + receivables + sum((D(data.get("market_value") or 0) for data in snapshot_trades.values()), ZERO) if complete else None
    realized = sum((t.gross_sell - t.realized_basis - (t.total_fees - sum((u.fees for u in t.units), ZERO))
                    + t.company_cash + t.receivable for t in book.trades.values()), ZERO)
    active = [item for item in snapshot_trades.values() if item["quantity"]]
    def aggregate(field):
        return sum((D(item[field]) for item in active), ZERO) if all(item.get(field) is not None for item in active) else None

    payload = wire({"day": day, "cash": book.cash, "receivables": receivables, "equity": equity,
                    "previous_session": max((d for d in calendar if d < day), default=None),
                    "pending_execution": bool(pending_book), "pending_corporate_action": bool(pending_actions),
                    "realized_pnl": realized, "unrealized_pnl": aggregate("unrealized_pnl"),
                    "capital": aggregate("remaining_basis"), "open_risk": aggregate("open_risk"),
                    "cost_risk": aggregate("cost_risk"),
                    "positions": snapshot_trades, "status": "COMPLETE" if complete else "PARTIAL", "complete": complete})
    existing = db.get(DailySnapshot, day)
    if existing is None:
        db.add(DailySnapshot(day=day, complete=complete, data=payload, updated_at=now.isoformat()))
    elif existing.data != payload:
        existing.complete, existing.data, existing.updated_at = complete, payload, now.isoformat()
    clock_day = now.astimezone(SHANGHAI).date().isoformat()
    latest_closed = max((key for key in calendar if key <= clock_day and date_time(key) <= now.isoformat()), default=None)
    current = lifecycle.replay(db)
    if day == latest_closed:
        lifecycle.sync(db, current, now, marks=marks, calendar=calendar, valuation_complete=complete)
    else:
        lifecycle.sync(db, current, now, calendar=calendar)
    db.flush()
    history = list(db.scalars(select(DailySnapshot).order_by(DailySnapshot.day)))
    for row in db.scalars(select(TradeRecord)):
        records = [(day_row.day, day_row.data["positions"].get(str(row.id))) for day_row in history
                   if not day_row.data.get("invalidated_by_correction")]
        observed = [(key, value) for key, value in records if value]
        path = {key: value["path_value"] for key, value in observed if "path_value" in value}
        values = [D(value) for value in path.values()]
        penetration = max([D(row.data.get("realized_stop_penetration") or 0)]
                          + [D(value.get("max_stop_penetration") or 0) for _,value in observed])
        row.data = {**row.data, "daily_path": path, "mae": str(min(ZERO, *values)) if values else None,
                    "mfe": str(max(ZERO, *values)) if values else None, "max_stop_penetration": str(penetration),
                    "next_stop": observed[-1][1].get("next_stop") if observed and row.data["quantity"] else None,
                    "max_cost_risk": str(max([D(row.data["max_cost_risk"])] +
                                             [D(value.get("cost_risk") or 0) for _, value in observed])),
                    "max_open_risk": str(max([D(row.data["max_open_risk"])] +
                                             [D(value.get("open_risk") or 0) for _, value in observed]))}
    return payload
