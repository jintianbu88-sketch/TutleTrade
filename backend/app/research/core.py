"""Pure Decimal research calculations. Inputs contain no ORM or provider objects."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from statistics import mean, median, stdev

D = Decimal
ZERO = D(0)
ONE = D(1)
BINS = ("<-2R", "[-2,-1)", "[-1,0)", "0R", "(0,1)", "[1,2)", "[2,3)", "[3,5)", "[5,10)", "≥10R")


def dec(value):
    return D(str(value)) if value is not None else None


def average(values):
    return mean(values) if values else None


def ratio(numerator, denominator):
    if numerator is None or denominator is None:
        return {"value": None, "status": "undefined"}
    if denominator == 0:
        return {"value": None, "status": "positive_infinity" if numerator > 0 else "undefined"}
    return {"value": numerator / denominator, "status": "defined"}


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = D(len(ordered) - 1) * D(str(fraction))
    lower = int(index)
    return ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (index - lower)


def subset(trades):
    accepted, rs, exclusions = [], [], Counter()
    for trade in trades:
        if not trade.get("closed_at"):
            exclusions["未完全退出"] += 1
        elif trade.get("ledger_unreconciled"):
            exclusions["账本、成交或公司行为待核对"] += 1
        elif trade.get("net_pnl") is None:
            exclusions["净盈亏缺失"] += 1
        else:
            accepted.append(trade)
            r0 = dec(trade.get("frozen_r0"))
            if r0 is not None and r0 > ZERO and trade.get("risk_frozen"):
                rs.append((trade, dec(trade["net_pnl"]) / r0))
    accepted.sort(key=lambda t: (datetime.fromisoformat(t["closed_at"]), t["id"]))
    rs.sort(key=lambda row: (datetime.fromisoformat(row[0]["closed_at"]), row[0]["id"]))
    return accepted, rs, exclusions


def streaks(values):
    wins = losses = consecutive_wins = consecutive_losses = 0
    for value in values:
        consecutive_wins = consecutive_wins + 1 if value > ZERO else 0
        consecutive_losses = consecutive_losses + 1 if value < ZERO else 0
        wins, losses = max(wins, consecutive_wins), max(losses, consecutive_losses)
    return wins, losses


def summary(trades, rs):
    amounts = [dec(t["net_pnl"]) for t in trades]
    values = [r for _, r in rs]
    wins, losses = [v for v in amounts if v > 0], [-v for v in amounts if v < 0]
    r_wins, r_losses = [v for v in values if v > 0], [-v for v in values if v < 0]
    gross_win, gross_loss = sum(wins, ZERO), sum(losses, ZERO)
    win_r, loss_r = average(r_wins), average(r_losses)
    n, rn = len(amounts), len(values)
    ties = n - len(wins) - len(losses)
    consecutive_wins, consecutive_losses = streaks(amounts)
    return dict(completed=n, winners=len(wins), losers=len(losses), ties=ties,
                net_pnl=gross_win-gross_loss if n else None, gross_profit=gross_win, gross_loss=gross_loss,
                average_win=average(wins), average_loss=average(losses),
                amount_payoff=ratio(average(wins), average(losses)), r_payoff=ratio(win_r, loss_r),
                amount_pf=ratio(gross_win, gross_loss), r_pf=ratio(sum(r_wins, ZERO), sum(r_losses, ZERO)),
                win_rate=D(len(wins))/n if n else None, loss_rate=D(len(losses))/n if n else None,
                tie_rate=D(ties)/n if n else None, r_count=rn, r_excluded=n-rn,
                mean_r=average(values), median_r=median(values) if rn else None, std_r=stdev(values) if rn > 1 else None,
                cumulative_r=sum(values, ZERO) if rn else None,
                max_win_r=max(r_wins, default=None), max_loss_r=-max(r_losses) if r_losses else None,
                max_win_streak=consecutive_wins, max_loss_streak=consecutive_losses,
                average_holding_days=average([D(t["holding_sessions"]) for t in trades if t.get("holding_sessions_complete")]),
                r_win_probability=D(len(r_wins))/rn if rn else None,
                r_loss_probability=D(len(r_losses))/rn if rn else None,
                mean_win_r=win_r, absolute_mean_loss_r=loss_r,
                expected_win_contribution=sum(r_wins, ZERO)/rn if rn else None,
                expected_loss_contribution=sum(r_losses, ZERO)/rn if rn else None,
                expectancy_decomposed=(sum(r_wins, ZERO) - sum(r_losses, ZERO)) / rn if rn else None,
                break_even_win_rate=loss_r/(win_r+loss_r) if win_r and loss_r else None)


def bin_index(r):
    if not r:
        return 3
    for index, edge in ((0, -2), (1, -1), (2, 0), (4, 1), (5, 2), (6, 3), (7, 5), (8, 10)):
        if r < edge:
            return index
    return 9


def excursions(trade, r):
    r0 = dec(trade["frozen_r0"])
    path = sorted(trade.get("daily_path", {}).items())
    points = [ZERO, *(dec(value)/r0 for _, value in path), r]
    extrema = max(points), min(points)
    peak = giveback = ZERO
    for point in points:
        peak = max(peak, point)
        if peak:
            giveback = max(giveback, peak-point)
    return dict(trade_id=trade["id"], path=path, mae_r=extrema[1], mfe_r=extrema[0],
                final_r=r, giveback_r=giveback, final_giveback_r=extrema[0]-r, capture_rate=r/extrema[0] if extrema[0] else None,
                stop_penetration_r=dec(trade.get("max_stop_penetration", "0"))/r0,
                measured_sessions=len(path), peak_observation=points.index(extrema[0]),
                sessions_to_peak=(min(len(path), points.index(extrema[0]))
                                  if trade.get("holding_sessions_complete") and len(path)>=trade.get("holding_sessions",0)
                                  else None),
                peak_day=(path[points.index(extrema[0])-1][0] if 0 < points.index(extrema[0]) <= len(path)
                          else trade["closed_at"][:10] if points.index(extrema[0]) == len(points)-1
                          else trade["opened_at"][:10]),
                path_complete=bool(trade.get("holding_sessions_complete")) and len(path) >= trade.get("holding_sessions", 0))


def distribution(rs):
    counts = [0]*len(BINS)
    cumulative, running = [], ZERO
    for trade, value in rs:
        counts[bin_index(value)] += 1
        running += value
        cumulative.append({"trade_id": trade["id"], "exit_time": trade["closed_at"], "r": value, "cumulative_r": running})
    values = [value for _, value in rs]
    center = average(values)
    moments = [v-center for v in values] if values else []
    variance = average([v*v for v in moments])
    return dict(bins=[{"label": label, "count": count} for label, count in zip(BINS, counts)],
                cumulative=cumulative, positive_count=sum(v>0 for v in values),
                negative_count=sum(v<0 for v in values), zero_count=counts[3], quantiles={str(q): percentile(values, q) for q in (0, .05, .25, .5, .75, .95, 1)},
                skewness=average([v**3 for v in moments])/variance.sqrt()**3 if len(values)>=3 and variance else None,
                excess_kurtosis=average([v**4 for v in moments])/variance**2-3 if len(values)>=4 and variance else None,
                extreme_losses=[row for row in cumulative if row["r"] < -2],
                excursions=[excursions(t, r) for t, r in rs])


def rolling(rs):
    output = {}
    for width in (20, 50):
        output[str(width)] = []
        for index in range(width, len(rs)+1):
            window = rs[index-width:index]
            stats = summary([trade for trade, _ in window], window)
            output[str(width)].append({k: stats[k] for k in ("mean_r", "win_rate", "r_payoff")} |
                                      {"exit_time": window[-1][0]["closed_at"]})
    return output


def tail(trades, rs):
    ordered = sorted(trades, key=lambda t: dec(t["net_pnl"]), reverse=True)
    positive = [dec(t["net_pnl"]) for t in ordered if dec(t["net_pnl"])>0]
    gross, net = sum(positive, ZERO), sum((dec(t["net_pnl"]) for t in ordered), ZERO)

    def contribution(amount):
        return dict(amount=amount, gross_share=amount/gross if gross else None, net_share=amount/net if net else None)

    values = sorted(r for _, r in rs)
    return dict(ranking="净盈亏降序；前10%按全部金额有效样本计", top_one=contribution(sum(positive[:1], ZERO)),
                top_five=contribution(sum(positive[:5], ZERO)),
                top_tenth=contribution(sum(positive[:(len(trades)+9)//10], ZERO)),
                above_5r=contribution(sum((dec(t["net_pnl"]) for t, r in rs if r>=5), ZERO)),
                above_10r=contribution(sum((dec(t["net_pnl"]) for t, r in rs if r>=10), ZERO)),
                concentration=sum(((v/gross)**2 for v in positive), ZERO) if gross else None,
                expectancy_without_max=average(values[:-1]), expectancy_without_min=average(values[1:]))
