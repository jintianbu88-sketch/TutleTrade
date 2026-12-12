from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING
from typing import Iterable

from .market import MAIN_BOARD, SHANGHAI
from .planning_market import Inputs, indicators
from .planning_types import Check, PlanSpec, Position, Profile
from .risk import ZERO, Exposure, FeeConfig, RiskConfig, size_position, turtle_unit

D = Decimal


@dataclass(frozen=True)
class Ledger:
    equity: Decimal
    cash: Decimal
    frozen: Decimal
    peak: Decimal
    complete: bool
    positions: tuple[Position, ...]
    reservations: tuple[Position, ...]

    @property
    def reserved(self):
        return sum((item.capital for item in self.reservations), ZERO)

    @property
    def available(self):
        return max(ZERO, self.cash - self.frozen - self.reserved)

    @property
    def drawdown(self):
        return max(ZERO, (self.peak - self.equity) / self.peak) if self.peak else None

    def exposure(self, symbol: str, industry: str | None):
        entries = self.positions + self.reservations
        return Exposure(
            used_capital=sum((p.capital for p in entries), ZERO),
            symbol_capital=sum((p.capital for p in entries if p.symbol == symbol), ZERO),
            symbol_cost_risk=sum((p.cost_risk for p in entries if p.symbol == symbol), ZERO),
            portfolio_open_risks=tuple(p.open_risk for p in entries),
            industry_open_risks=tuple(p.open_risk for p in entries if p.industry == industry),
        )


@dataclass(frozen=True)
class Security:
    symbol: str
    name: str
    exchange: str
    board: str
    industry: str | None
    status: str
    actions_clear: bool
    verified_day: str | None
    source: str


def gate(name, passed, current, limit, reason):
    return Check(name=name, current=current, after=current, limit=limit,
                 status="PASS" if passed else "BLOCK", reason="符合要求" if passed else reason)


def cap(name, before, after, limit):
    return Check(name=name, current=before, after=after, limit=limit,
                 status="PASS" if after <= limit else "BLOCK",
                 reason="未超过上限" if after <= limit else "超过风险或资金上限")


def blocked(checks: Iterable[Check]):
    return any(check.status == "BLOCK" for check in checks)


def exposure_checks(ledger: Ledger, exp: Exposure, profile: Profile, *,
                    cash: Decimal, cost_risk: Decimal, open_risk: Decimal, budget: Decimal):
    equity = ledger.equity
    industry = sum(exp.industry_open_risks, ZERO)
    portfolio = sum(exp.portfolio_open_risks, ZERO)
    return [
        Check(name="可用资金", current=ledger.available, after=ledger.available - cash, limit=ZERO,
              status="PASS" if 0 <= cash <= ledger.available else "BLOCK",
              reason="扣除计划预占后仍有余额" if 0 <= cash <= ledger.available else "可用资金不足"),
        cap("单笔风险", ZERO, cost_risk, budget),
        cap("单标的成本风险", exp.symbol_cost_risk, exp.symbol_cost_risk + cost_risk, equity * profile.symbol_risk),
        cap("单标的资金占比", exp.symbol_capital, exp.symbol_capital + cash, equity * profile.symbol_capital),
        cap("行业风险", industry, industry + open_risk, equity * profile.industry_risk),
        cap("组合开放风险", portfolio, portfolio + open_risk, equity * profile.portfolio_risk),
        cap("账户资金使用率", exp.used_capital, exp.used_capital + cash, equity * profile.total_capital),
    ]


def buy(fees: FeeConfig, price: Decimal, shares: int):
    turnover = price * (1 + fees.slippage) * shares
    commission = fees.estimate(turnover, sell=False)
    return turnover + commission, commission


def exit_value(fees: FeeConfig, price: Decimal, shares: int):
    turnover = price * (1 - fees.slippage) * shares
    commission = fees.estimate(turnover, sell=True)
    return turnover - commission, commission


def add_path(*, spec, profile, config, ledger, exposure, first, n, budget):
    fees = profile.fees
    shares = first.shares
    paid = first.cash_required
    stop = first.stop
    entry = spec.entry
    stages = []
    for unit in range(2, (spec.max_units or profile.max_units) + 1):
        candidate = entry + n * (spec.add_interval or profile.add_interval) * (unit - 1)
        price = (candidate / config.tick).to_integral_value(rounding=ROUND_CEILING) * config.tick
        # At a new high, trail the common stop to the entry minus the selected N multiple.
        common = max(stop, price - entry + first.stop)

        def model(quantity):
            total = shares + quantity
            cost = paid + buy(fees, price, quantity)[0]
            proceeds = exit_value(fees, common, total)[0]
            cost_risk = max(ZERO, cost - proceeds)
            open_risk = max(ZERO, price * total - proceeds)
            checks = exposure_checks(ledger, exposure, profile, cash=cost, cost_risk=cost_risk,
                                     open_risk=open_risk, budget=budget)
            return total, cost, cost_risk, open_risk, checks

        lo, hi = 0, first.shares // config.lot
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if blocked(model(mid * config.lot)[-1]):
                hi = mid - 1
            else:
                lo = mid
        quantity = lo * config.lot
        if not quantity:
            _, _, _, _, checks = model(config.lot)
            proceeds = exit_value(fees, stop, shares)[0]
            stages.append(dict(unit=unit, price=price, quantity=0, total_shares=shares, cash=paid,
                               average=paid / shares, stop=stop, cost_risk=max(ZERO, paid - proceeds),
                               open_risk=max(ZERO, price * shares - proceeds),
                               remaining_risk=max(ZERO, budget - max(ZERO, paid - proceeds)), checks=checks))
            break
        shares, paid, cost_risk, open_risk, checks = model(quantity)
        stop = common
        stages.append(dict(unit=unit, price=price, quantity=quantity, total_shares=shares, cash=paid,
                           average=paid / shares, stop=stop, cost_risk=cost_risk, open_risk=open_risk,
                           remaining_risk=max(ZERO, budget - cost_risk), checks=checks))
    return stages


def calculate(spec: PlanSpec, ledger: Ledger, profile: Profile, security: Security,
              inputs: Inputs, now: datetime, ttl: int) -> dict:
    local = now.astimezone(SHANGHAI)
    day = spec.trade_day or local.date()
    snapshot = inputs.snapshot
    metrics = indicators(snapshot, profile.atr_period, inputs.calendar_days) if snapshot else {}
    n = metrics.get("atr")
    fresh = bool(snapshot and inputs.expected_day == snapshot.bars[-1].day
                 and timedelta() <= now - snapshot.as_of < timedelta(seconds=ttl))
    verified = security.verified_day == day.isoformat()
    main_board = (MAIN_BOARD.fullmatch(spec.symbol) and security.board == "MAIN"
                  and security.exchange == ("SH" if spec.symbol.startswith("60") else "SZ"))
    profile_limit = profile.first_risk
    ratio = profile_limit if spec.risk_ratio is None else spec.risk_ratio
    requested_units = spec.max_units or profile.max_units
    risk_budget = max(ZERO, ledger.equity * ratio)
    exposure = ledger.exposure(spec.symbol, security.industry)
    drawdown = ledger.drawdown
    checks = [
        gate("行情有效性", fresh, str(metrics.get("date") or "缺失"), str(inputs.expected_day or "未知"),
             inputs.error or "行情过期、交易日不一致或缺少有效时间"),
        gate("交易状态", verified and security.status == "TRADING", security.status, "交易日已核验为正常",
             "停牌、ST、退市风险或状态未核验"),
        gate("板块交易权限", main_board, security.board, "沪深主板", "板块或交易所未通过验证"),
        gate("公司行为", verified and security.actions_clear, security.verified_day, "当日已核验",
             "公司行为待处理或缺少当日核验"),
        gate("交易日有效期", inputs.trading_day and day == local.date() and local.time() < time(15),
             day.isoformat(), "北京时间当前交易日收盘前", "非当前交易日、已收盘或日历未覆盖"),
        gate("交易单位", spec.entry % D("0.01") == ZERO, spec.entry, "100 股 / 0.01 元", "入场价不符合报价单位"),
        gate("ATR有效性", n is not None, n, f"{profile.atr_period} 日 ATR > 0", "ATR 缺失或日线不连续"),
        gate("账户数据完整性", ledger.complete and ledger.equity > ZERO, "完整" if ledger.complete else "未知",
             "完整账户及已有敞口", "账户或持仓数据不完整"),
        gate("行业数据", bool(security.industry), security.industry, "已分类行业", "行业缺失，无法验证风险"),
        gate("配置额度", ratio <= profile_limit and requested_units <= profile.max_units,
             f"{ratio} / {requested_units}", f"{profile_limit} / {profile.max_units}", "申请超出当前版本上限"),
    ]
    drawdown_check = gate("账户回撤限制", drawdown is not None and drawdown < profile.drawdown_block,
                          drawdown, profile.drawdown_block, "已达到暂停阈值或回撤不可验证")
    if drawdown_check.status == "PASS" and drawdown >= profile.drawdown_warning:
        drawdown_check = drawdown_check.model_copy(update={"status": "WARNING", "reason": "已达到回撤预警阈值"})
    checks.append(drawdown_check)
    result = {
        "trade_day": day, "provider": snapshot.provider if snapshot else None, "instrument": security,
        "adjustment": snapshot.adjustment if snapshot else None, "as_of": snapshot.as_of if snapshot else None,
        "market_fresh": fresh, "indicators": metrics, "equity": ledger.equity, "available_cash": ledger.available,
        "risk_budget": risk_budget, "shares": 0, "checks": checks, "add_path": [], "limiting_factors": [],
    }
    config = RiskConfig(first_risk=ratio, symbol_risk=profile.symbol_risk, portfolio_risk=profile.portfolio_risk,
                        industry_risk=profile.industry_risk, symbol_capital=profile.symbol_capital,
                        total_capital=profile.total_capital, stop_multiple=spec.stop_multiple or profile.stop_multiple)
    first = None
    if n is not None and ledger.equity > ZERO:
        try:
            ceiling = int(turtle_unit(ledger.equity, n)) if spec.mode == "turtle" else None
            first = size_position(ledger.equity, ledger.available, spec.entry, n, config, profile.fees, exposure, ceiling)
        except (ValueError, ArithmeticError):
            pass
    checks.append(gate("止损有效性", first is not None, first.stop if first else None,
                       "大于 0 且低于入场", "无法确认有效止损或入场价格"))
    costs = exposure_checks(ledger, exposure, profile, cash=first.cash_required if first else ZERO,
                            cost_risk=first.planned_risk if first else ZERO, open_risk=first.planned_risk if first else ZERO,
                            budget=risk_budget)
    if first is None or not security.industry or not ledger.complete:
        costs = [check.model_copy(update={"status": "BLOCK", "reason": "缺少验证所需的数据"})
                 if first is None or not ledger.complete or check.name == "行业风险" else check for check in costs]
    checks.extend(costs)
    if first:
        next_shares = first.shares + config.lot
        next_cash, _ = buy(profile.fees, spec.entry, next_shares)
        next_proceeds, _ = exit_value(profile.fees, first.stop, next_shares)
        next_risk = next_cash - next_proceeds
        limits = [check.name for check in exposure_checks(
            ledger, exposure, profile, cash=next_cash, cost_risk=next_risk, open_risk=next_risk,
            budget=risk_budget) if check.status == "BLOCK"]
        if ceiling is not None and next_shares > ceiling:
            limits.append("原版海龟 Unit")
        checks.append(gate("可买手数", first.shares >= config.lot, first.shares, config.lot, "额度不足一手"))
        _, buy_fee = buy(profile.fees, spec.entry, first.shares)
        _, sell_fee = exit_value(profile.fees, first.stop, first.shares)
        result.update(
            shares=first.shares, stop=first.stop, stop_distance=spec.entry - first.stop,
            per_share_risk=first.planned_risk / first.shares if first.shares else None,
            notional=first.notional, cash_required=first.cash_required, risk=first.planned_risk,
            buy_fee=buy_fee, sell_fee=sell_fee, turtle_unit=first.turtle_unit,
            slippage=(spec.entry + first.stop) * first.shares * profile.fees.slippage,
            risk_ratio=first.planned_risk / ledger.equity, symbol_ratio=(exposure.symbol_capital + first.cash_required) / ledger.equity,
            portfolio_change=costs[5], industry_change=costs[4], limiting_factors=limits,
        )
        if first.shares and not blocked(checks):
            result["add_path"] = add_path(spec=spec, profile=profile, config=config, ledger=ledger,
                                          exposure=exposure, first=first, n=n, budget=risk_budget)
    result["valid"] = not blocked(checks)
    return result
