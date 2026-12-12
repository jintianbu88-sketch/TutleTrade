from dataclasses import replace
from decimal import Decimal

from .book import BookError, net_exit, tick_down
from .plan_risk import buy, exposure_checks
from .risk import ZERO

D = Decimal


def add_calculation(trade, balance, profile, industry, price, mark, time):
    trigger = trade.next_add()
    if trigger is None:
        raise BookError("首仓风险未冻结、上一 Unit 未结束或已达到 Unit 上限")
    if price % D("0.01") or price < trigger or price <= trade.remaining_basis / trade.quantity:
        raise BookError("候选价格未达到顺势条件或报价不合法")
    if trade.first_current_quantity is None or not industry or not balance.complete:
        raise BookError("账户、行业或风险数据不完整")
    previous = trade.risk(mark, time)
    old_stop = trade.stop_at(time)
    if old_stop is None or not previous["complete"] or mark < trade.remaining_basis / trade.quantity:
        raise BookError("持仓亏损、止损穿透或风险未完成核对")
    stop = max(old_stop, tick_down(price - trade.stop_multiple * trade.current_n))
    exposure = balance.exposure(trade.symbol, industry)
    cash_cap = balance.equity * profile.first_risk
    current = next((position for position in balance.positions if position.symbol == trade.symbol), None)
    if current is None:
        raise BookError("持仓风险尚未估值")
    expense = replace(exposure, symbol_cost_risk=max(ZERO, exposure.symbol_cost_risk - current.cost_risk))
    # Keep existing symbol capital and cash counted. Remove the position's open risk
    # once before checking the combined replacement exposure.
    risks = list(expense.portfolio_open_risks)
    risks.remove(current.open_risk)
    industry_risks = list(expense.industry_open_risks)
    industry_risks.remove(current.open_risk)
    expense = replace(expense, portfolio_open_risks=tuple(risks), industry_open_risks=tuple(industry_risks))

    def position(quantity):
        cash, first_fee = buy(profile.fees, price, quantity)
        shares = trade.quantity + quantity
        exit_cash = net_exit(stop, shares, trade.fees)
        cost = max(ZERO, -trade.cash_pnl - trade.receivable + cash - exit_cash)
        independent = max(ZERO, trade.remaining_basis + cash - exit_cash)
        open_risk = max(ZERO, price * shares - exit_cash)
        incremental = max(ZERO, cash - net_exit(stop, quantity, trade.fees))
        reserved_risk = max(incremental, open_risk - previous["open_risk"])
        checks = exposure_checks(balance, expense, profile, cash=cash, cost_risk=max(cost, independent),
                                 open_risk=previous["open_risk"] + reserved_risk,
                                 budget=balance.equity * profile.symbol_risk)
        checks[1] = checks[1].model_copy(update={"after": incremental, "limit": cash_cap,
                                                  "status": "PASS" if incremental <= cash_cap else "BLOCK",
                                                  "reason": "新增计划风险" if incremental <= cash_cap else "超出新增计划风险预算"})
        return dict(shares=quantity, total_shares=shares, cash_required=cash, buy_fee=first_fee,
                    stop=stop, notional=price * quantity, cost_risk=cost, independent_cost_risk=independent,
                    open_risk=open_risk, risk=reserved_risk,
                    prior_open_risk=previous["open_risk"], prior_quantity=trade.quantity,
                    prior_cost=trade.remaining_basis / trade.quantity,
                    after_cost=(trade.remaining_basis + cash) / shares, risk_budget=cash_cap,
                    checks=checks, entry=price, trigger=trigger, indicators={"atr": trade.current_n})

    lo, hi = 0, trade.first_current_quantity // 100
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if any(check.status == "BLOCK" for check in position(mid * 100)["checks"]):
            hi = mid - 1
        else:
            lo = mid
    result = position(lo * 100)
    result["valid"] = bool(lo)
    if not lo:
        result["checks"] = position(100)["checks"]
    return result
