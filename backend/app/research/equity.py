"""Unitized NAV, explicit valuation gaps, and daily risk measures."""
from datetime import date
from statistics import stdev

from .core import D, ONE, ZERO, average, dec, ratio


def unitize_flow(shares, flow):
    before = dec(flow.get("equity_before"))
    if flow.get("flow_class") == "RECONCILIATION":
        return {**flow, "equity_after": None, "nav_before": None, "nav_after": None,
                "shares_before": shares, "shares_after": None, "status": "unresolved_book_reconciliation"}
    delta = dec(flow["amount"])
    nav = before / shares if before and shares else None
    after = before + delta if before is not None else None
    adjusted = shares + delta / nav if nav and after is not None and after > 0 else None
    return {**flow, "equity_before": before, "equity_after": after, "nav_before": nav,
            "nav_after": nav if adjusted else None, "shares_before": shares, "shares_after": adjusted,
            "status": "verified" if adjusted else "pre_flow_valuation_missing_or_invalid"}



def equity_curve(snapshots, flows, opening):
    shares = opening if opening and opening > 0 else None
    running_external = ZERO
    unresolved_reconciliation = False
    previous_nav = None
    previous_day = None
    flow_history, rows = [], []
    pending = sorted((f for f in flows if f["kind"] == "CASH_ADJUST"), key=lambda f: (f["occurred_at"], f["id"]))
    index = 0
    for item in sorted(snapshots, key=lambda row: row["day"]):
        day = item["day"]
        data = item["data"]
        while index < len(pending) and pending[index]["day"] <= day:
            flow = pending[index]
            adjusted = unitize_flow(shares, flow)
            shares = adjusted["shares_after"]
            if flow.get("flow_class") == "RECONCILIATION":
                unresolved_reconciliation = True
            else:
                running_external += dec(flow["amount"])
            flow_history.append(adjusted)
            index += 1
        equity = dec(data.get("equity")) if item["complete"] and not data.get("invalidated_by_correction") else None
        nav = equity / shares if equity and equity > 0 and shares else None
        calendar_previous = data.get("previous_session")
        contiguous = previous_day == calendar_previous if calendar_previous else False
        rows.append(dict(day=day, equity=equity, nav=nav, shares=shares, cash=dec(data.get("cash")),
                         receivables=dec(data.get("receivables")), cumulative_pnl=equity-opening-running_external
                         if equity is not None and opening is not None and not unresolved_reconciliation else None,
                         realized_pnl=dec(data.get("realized_pnl")), unrealized_pnl=dec(data.get("unrealized_pnl")),
                         capital=dec(data.get("capital")), open_risk=dec(data.get("open_risk")),
                         cost_risk=dec(data.get("cost_risk")),
                         daily_return=nav/previous_nav-1 if nav and previous_nav and contiguous else None,
                         complete=equity is not None, nav_complete=nav is not None))
        previous_nav, previous_day = nav, day
    return {"points": rows, "external_flows": flow_history, "cash_flows": flows}


def drawdowns(points, annual=252, risk_free=ZERO):
    peak = peak_day = None
    worst = ZERO
    active = None
    episodes, underwater, series = [], 0, []
    for point in points:
        day, nav = point["day"], point["nav"]
        if nav is None:
            series.append({"day": day, "drawdown": None})
            continue
        if peak is None or nav >= peak:
            if active:
                episodes.append({**active, "recovered": day})
                active = None
            peak, peak_day = nav, day
        drawdown = ONE - nav / peak
        if drawdown:
            underwater += 1
            if active is None:
                active = {"start": peak_day, "trough": day, "depth": drawdown, "observed_sessions": 0}
            active["observed_sessions"] += 1
            if drawdown > active["depth"]:
                active.update(trough=day, depth=drawdown)
        series.append({"day": day, "drawdown": drawdown})
    if active:
        episodes.append({**active, "recovered": None})
    for episode in episodes:
        end = episode["recovered"] or points[-1]["day"]
        episode["calendar_days"] = (date.fromisoformat(end)-date.fromisoformat(episode["start"])).days
    deepest = max(episodes, key=lambda item: item["depth"], default=None)
    worst = deepest["depth"] if deepest else ZERO
    returns = [p["daily_return"] for p in points if p["daily_return"] is not None]
    target = (ONE + risk_free)**(ONE/D(annual))-ONE
    excess = [r-target for r in returns]
    deviation = stdev(excess) if len(excess) >= 2 else None
    downside = average([min(ZERO, r)**2 for r in excess])
    sharpe = ratio(average(excess)*D(annual).sqrt() if excess else None, deviation if deviation else None)
    sortino = ratio(average(excess)*D(annual).sqrt() if excess else None,
                    downside.sqrt() if len(excess)>=2 and downside else None)
    if len(returns)>=annual and len(returns)==len(points)-1 and points[0]["nav"] and points[-1]["nav"]:
        annual_return = (points[-1]["nav"]/points[0]["nav"])**(D(annual)/len(returns))-ONE
    else:
        annual_return = None
    first, last = (points[0]["nav"], points[-1]["nav"]) if points else (None,None)
    return dict(series=series, episodes=episodes, current=series[-1]["drawdown"] if series else None,
                maximum=worst if peak is not None else None, deepest=deepest,
                max_duration_days=max((e["calendar_days"] for e in episodes), default=0),
                underwater_sessions=underwater, daily_samples=len(returns), risk_free=risk_free, annual_factor=annual,
                period_return=last/first-ONE if first and last else None,
                annual_return=annual_return, sharpe=sharpe, sortino=sortino,
                calmar=ratio(annual_return, worst if worst else None), annual_hidden=annual_return is None)
