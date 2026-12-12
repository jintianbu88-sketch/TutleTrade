from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

ZERO = Decimal("0")
CENT = Decimal("0.01")


def validate_amount(value: Decimal, *, positive: bool = False) -> None:
    if not value.is_finite() or value < ZERO or (positive and value == ZERO):
        raise ValueError("Expected a finite positive amount" if positive else "Expected a finite nonnegative amount")


@dataclass(frozen=True)
class Bar:
    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal | None = None

    def __post_init__(self):
        for value in (self.open, self.high, self.low, self.close):
            validate_amount(value, positive=True)
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("Inconsistent OHLC")
        if self.volume is not None:
            validate_amount(self.volume)


def atr(bars: Sequence[Bar], *, completed_through: date, period: int = 20, lookback: int = 250) -> Decimal:
    if not 1 <= period <= lookback:
        raise ValueError("Expected 1 <= period <= lookback")
    if any(left.day >= right.day for left, right in zip(bars, bars[1:])):
        raise ValueError("Bars must be strictly chronological")
    completed = [bar for bar in bars if bar.day <= completed_through][-(lookback + 1):]
    if len(completed) <= period:
        raise ValueError("Insufficient completed history, including previous close")
    ranges = [
        max(current.high - current.low, abs(current.high - previous.close), abs(current.low - previous.close))
        for previous, current in zip(completed, completed[1:])
    ]
    result = sum(ranges[:period], ZERO) / period
    for true_range in ranges[period:]:
        result = (result * (period - 1) + true_range) / period
    validate_amount(result, positive=True)
    return result


@dataclass(frozen=True)
class RiskConfig:
    first_risk: Decimal = Decimal("0.005")
    symbol_risk: Decimal = Decimal("0.01")
    portfolio_risk: Decimal = Decimal("0.03")
    industry_risk: Decimal = Decimal("0.015")
    symbol_capital: Decimal = Decimal("0.30")
    total_capital: Decimal = Decimal("0.90")
    stop_multiple: Decimal = Decimal("2")
    tick: Decimal = CENT
    lot: int = 100

    def __post_init__(self):
        for value in (self.first_risk, self.symbol_risk, self.portfolio_risk,
                      self.industry_risk, self.symbol_capital, self.total_capital):
            validate_amount(value)
            if value > 1:
                raise ValueError("Risk and capital ratios cannot exceed 1")
        validate_amount(self.stop_multiple, positive=True)
        validate_amount(self.tick, positive=True)
        if self.lot <= 0:
            raise ValueError("Lot must be positive")


@dataclass(frozen=True)
class FeeConfig:
    commission: Decimal = Decimal("0.00025")
    minimum_commission: Decimal = Decimal("5")
    transfer: Decimal = Decimal("0.00001")
    stamp_duty: Decimal = Decimal("0.0005")
    slippage: Decimal = ZERO

    def __post_init__(self):
        for rate in (self.commission, self.transfer, self.stamp_duty, self.slippage):
            validate_amount(rate)
            if rate >= 1:
                raise ValueError("Fee and slippage rates must be below 1")
        validate_amount(self.minimum_commission)

    def estimate(self, turnover: Decimal, *, sell: bool) -> Decimal:
        validate_amount(turnover)
        if not turnover:
            return ZERO
        charges = (max(turnover * self.commission, self.minimum_commission),
                   turnover * self.transfer, turnover * self.stamp_duty if sell else ZERO)
        return sum((charge.quantize(CENT, rounding=ROUND_HALF_UP) for charge in charges), ZERO)


@dataclass(frozen=True)
class Exposure:
    used_capital: Decimal = ZERO
    symbol_capital: Decimal = ZERO
    symbol_cost_risk: Decimal = ZERO
    portfolio_open_risks: tuple[Decimal, ...] = ()
    industry_open_risks: tuple[Decimal, ...] = ()

    def __post_init__(self):
        for value in (self.used_capital, self.symbol_capital, self.symbol_cost_risk):
            validate_amount(value)
        for value in (*self.portfolio_open_risks, *self.industry_open_risks):
            if not value.is_finite():
                raise ValueError("Open risk must be finite")


@dataclass(frozen=True)
class SizeResult:
    stop: Decimal
    risk_budget: Decimal
    turtle_unit: Decimal
    shares: int
    notional: Decimal
    cash_required: Decimal
    planned_risk: Decimal


def initial_stop(entry: Decimal, n: Decimal, config: RiskConfig = RiskConfig()) -> Decimal:
    validate_amount(entry, positive=True)
    validate_amount(n, positive=True)
    ticks = ((entry - config.stop_multiple * n) / config.tick).to_integral_value(rounding=ROUND_FLOOR)
    stop = (ticks * config.tick).quantize(config.tick)
    if not ZERO < stop < entry:
        raise ValueError("Initial stop must be positive and below entry")
    return stop


def turtle_unit(equity: Decimal, n: Decimal) -> Decimal:
    validate_amount(equity, positive=True)
    validate_amount(n, positive=True)
    return equity * CENT / n


def size_position(
    equity: Decimal,
    cash: Decimal,
    entry: Decimal,
    n: Decimal,
    config: RiskConfig = RiskConfig(),
    fees: FeeConfig = FeeConfig(),
    exposure: Exposure = Exposure(),
    share_ceiling: int | None = None,
) -> SizeResult:
    validate_amount(cash)
    unit = turtle_unit(equity, n)
    stop = initial_stop(entry, n, config)
    if entry % config.tick:
        raise ValueError("Entry price must align with the price tick")

    budget = equity * config.first_risk
    portfolio_risk = sum((max(ZERO, amount) for amount in exposure.portfolio_open_risks), ZERO)
    industry_risk = sum((max(ZERO, amount) for amount in exposure.industry_open_risks), ZERO)
    allowed_risk = min(
        budget,
        equity * config.symbol_risk - exposure.symbol_cost_risk,
        equity * config.portfolio_risk - portfolio_risk,
        equity * config.industry_risk - industry_risk,
    )
    allowed_cash = min(
        cash,
        equity * config.symbol_capital - exposure.symbol_capital,
        equity * config.total_capital - exposure.used_capital,
    )
    buy_price = entry * (1 + fees.slippage)
    sell_price = stop * (1 - fees.slippage)

    def estimate(shares: int) -> tuple[Decimal, Decimal]:
        buy = buy_price * shares
        sell = sell_price * shares
        outlay = buy + fees.estimate(buy, sell=False)
        return outlay, outlay - sell + fees.estimate(sell, sell=True)

    # Both outlay and stop loss are nondecreasing for whole lots.
    low = 0
    high = int(max(ZERO, allowed_cash) // (buy_price * config.lot))
    if share_ceiling is not None:
        high = min(high, max(0, share_ceiling) // config.lot)
    while low < high:
        candidate = (low + high + 1) // 2
        outlay, risk = estimate(candidate * config.lot)
        if outlay <= allowed_cash and risk <= allowed_risk:
            low = candidate
        else:
            high = candidate - 1

    shares = low * config.lot
    outlay, risk = estimate(shares)
    return SizeResult(stop, budget, unit, shares, entry * shares, outlay, risk)
