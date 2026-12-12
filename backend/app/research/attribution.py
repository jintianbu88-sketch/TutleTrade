from collections import defaultdict
from datetime import datetime

from .core import D, ZERO, average, dec, summary

USER_VIOLATIONS = {"ADD_RULE_VIOLATION", "UNIT_SIZE_EXCEEDED", "UNIT_LIMIT_EXCEEDED", "BUY_LOT_RULE",
                   "SELL_LOT_RULE", "TICK_RULE", "PLAN_ALREADY_FILLED", "QUANTITY_DEVIATION"}
MARKET_LIMITS = {"STOP_BREACHED", "EXIT_EXECUTION_BLOCKED", "INTRADAY_ORDER_UNKNOWN"}
DIMENSIONS = {"entry_strategy", "exit_strategy", "strategy_version", "risk_profile_version", "industry", "board",
              "atr_range", "holding_period", "add_count", "market_regime", "entry_month", "exit_month",
              "tags", "rule_compliance"}


def group_stats(trades, rs, dimension):
    groups = defaultdict(list)
    r_by_trade = {trade["id"]: r for trade, r in rs}
    for trade in trades:
        value = trade["attributes"].get(dimension)
        labels = value if isinstance(value, list) else [value]
        for label in dict.fromkeys(labels or [None]):
            groups[str(label if label is not None else "未知")].append(trade)
    return {"dimension": dimension, "overlapping_groups": dimension=="tags",
            "groups":[{"label":label, **summary(group, [(t,r_by_trade[t["id"]]) for t in group if t["id"] in r_by_trade]),
                       "reliability_warning":len(group)<30,
                       "trade_ids":[t["id"] for t in group],
                       "max_cost_risk":max((dec(t.get("max_cost_risk") or 0) for t in group), default=None),
                       "max_open_risk":max((dec(t.get("max_open_risk") or 0) for t in group), default=None),
                       "average_capital":average([dec(t["max_cash"]) for t in group if t.get("max_cash") is not None])}
                      for label,group in sorted(groups.items())]}


def unit_attribution(trades):
    output, excluded = [], []
    for trade in trades:
        units = []
        for unit in trade.get("units", []):
            fees = dec(unit.get("fees",0))+dec(unit.get("sell_fees",0))
            sale, buy, cash = dec(unit.get("sale",0)), dec(unit["gross"]), dec(unit.get("company_cash",0))
            pnl = sale-buy-fees+cash
            units.append(dict(unit=unit["number"], buy=buy, sell=sale, fees=fees, corporate_cash=cash,
                              net_pnl=pnl, first_day=unit.get("first_day"), last_exit_day=unit.get("last_exit_day"),
                              holding_calendar_days=((datetime.fromisoformat(unit["last_exit_day"])-datetime.fromisoformat(unit["first_day"])).days
                                                     if unit.get("first_day") and unit.get("last_exit_day") else None),
                              max_capital=dec(unit.get("max_capital")), contribution=pnl/dec(trade["net_pnl"]) if dec(trade["net_pnl"]) else None))
        if not units or sum((u["net_pnl"] for u in units), ZERO) != dec(trade["net_pnl"]):
            excluded.append(trade["id"])
        else:
            output.append({"trade_id":trade["id"],"units":units})
    return {"trades":output,"unreconciled_unit_trade_ids":excluded,
            "warning":"可加仓组已经历有利变动，分组差异不能解释为因果收益。反事实模拟未开放。"}


def execution_quality(executions, events, trades):
    booked = [e for e in executions if e["status"]=="BOOKED"]
    rows = []
    evaluable = compliant = 0
    violations = defaultdict(int)
    for execution in booked:
        flags = set(execution.get("violations") or [])
        for flag in flags:
            violations[flag]+=1
        can_evaluate = execution.get("plan_verified", False)
        follows = not flags.intersection(USER_VIOLATIONS | {"UNPLANNED_EXECUTION", "TRADING_RULES_UNVERIFIED_OR_BLOCKED"})
        if can_evaluate:
            evaluable += 1
            compliant += follows
        deviation = dec(execution.get("price_deviation"))
        rows.append({**execution,"adverse_slippage_per_share": -deviation if deviation is not None and execution["side"]=="SELL" else deviation,
                     "evaluable":can_evaluate, "compliant": follows if can_evaluate else None})
    fees = sum((dec(row.get("fees") or 0) for row in booked),ZERO)
    total_buy = sum((dec(row["price"])*row["quantity"] for row in booked if row["side"]=="BUY"),ZERO)
    risks = [dec(t["frozen_r0"])-dec(t["first_plan"]["risk"]) for t in trades if t.get("frozen_r0")
             and (t.get("first_plan") or {}).get("risk") is not None]
    trigger = {}
    for event in events:
        if event["kind"] == "STOP_TRIGGERED" and event["trade_id"] and event["detail"].get("day"):
            trigger[event["trade_id"]] = min(event["detail"]["day"],trigger.get(event["trade_id"],event["detail"]["day"]))
    delays = [{"trade_id": t["id"],"calendar_days":(datetime.fromisoformat(t["closed_at"][:10])-datetime.fromisoformat(trigger[t["id"]])).days}
              for t in trades if t.get("closed_at") and t["id"] in trigger and t["closed_at"][:10]>=trigger[t["id"]]]
    return dict(rows=rows, nonbooked_count=len(executions)-len(booked), total_fees=fees,
                fees_over_buy_amount=fees/total_buy if total_buy else None,
                mean_initial_risk_deviation=average(risks), evaluated=evaluable, unevaluated=len(booked)-evaluable,
                compliance_rate=D(compliant)/evaluable if evaluable else None, violation_fills=dict(violations),
                over_risk_events=sum(e["kind"]=="ACTUAL_RISK_EXCEEDED" for e in events),
                over_risk_fills=len({e["detail"].get("execution_id") or str(e.get("key","")).split(":")[1]
                                     for e in events if e["kind"]=="ACTUAL_RISK_EXCEEDED"
                                     and (e["detail"].get("execution_id") or str(e.get("key","")).startswith("fill:"))}),
                market_events={kind:sum(e["kind"]==kind for e in events) for kind in MARKET_LIMITS},
                t_plus_one_events=sum(bool(e["detail"].get("t_plus_one_blocked")) for e in events if e["kind"]=="EXIT_EXECUTION_BLOCKED"),
                limit_down_events=sum(bool(e["detail"].get("limit_down_locked")) for e in events if e["kind"]=="EXIT_EXECUTION_BLOCKED"),
                exit_delay=delays)
