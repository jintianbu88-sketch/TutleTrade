"""Synthetic unit tests. No values represent real market observations."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.risk import Bar, Exposure, FeeConfig, RiskConfig, atr, initial_stop, size_position, turtle_unit

ZERO_FEES = FeeConfig(D(0), D(0), D(0), D(0))
START = date(2024, 1, 1)
END = date(2025, 1, 1)


def bars(count, half_range="1"):
    return [
        Bar(START + timedelta(days=i), D(10), D(10) + D(half_range), D(10) - D(half_range), D(10))
        for i in range(count)
    ]


def size(*, cash="60000", entry="20", n="0.6", config=RiskConfig(), fees=ZERO_FEES, exposure=Exposure()):
    return size_position(D(60000), D(cash), D(entry), D(n), config, fees, exposure)


def test_atr_initialization_and_recurrence():
    history = bars(21)
    assert atr(history, completed_through=END) == D(2)
    gap = Bar(START + timedelta(days=21), D(13), D(14), D(12), D(13))
    assert atr([*history, gap], completed_through=END) == D("2.1")
    assert atr([*history, gap], completed_through=gap.day - timedelta(days=1)) == D(2)


def test_atr_gap_down():
    gap = Bar(START + timedelta(days=21), D(7), D(8), D(6), D(7))
    assert atr([*bars(21), gap], completed_through=END) == D("2.1")


def test_atr_lookback_limits_initialization():
    history = bars(260)
    history[1] = Bar(history[1].day, D(10), D(20), D(9), D(10))
    assert atr(history, completed_through=END) == D(2)


def test_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient"):
        atr(bars(20), completed_through=END)


def test_zero_atr():
    with pytest.raises(ValueError, match="positive"):
        atr(bars(21, "0"), completed_through=END)


def test_duplicate_day():
    history = bars(21)
    with pytest.raises(ValueError, match="chronological"):
        atr([*history, history[-1]], completed_through=END)


@pytest.mark.parametrize("high", ["NaN", "Infinity", "0", "9"])
def test_invalid_ohlc(high):
    with pytest.raises(ValueError):
        Bar(START, D(10), D(high), D(9), D(10))


def test_standard_case():
    result = size()
    assert (result.stop, result.risk_budget, result.shares, result.notional, result.planned_risk) == (
        D("18.80"), D(300), 200, D(4000), D(240)
    )
    assert result.turtle_unit == D(1000)


def test_turtle_unit_fractional():
    assert turtle_unit(D(60000), D(7)) == D(600) / D(7)


def test_budget_below_one_lot():
    assert size(n="2").shares == 0


def test_insufficient_cash():
    assert size(cash="1999.99").shares == 0


def test_fees_reduce_share_count():
    assert size(n="0.49").shares == 300
    assert size(n="0.49", fees=FeeConfig()).shares == 200


def test_slippage_increases_cash_and_risk():
    fees = replace(ZERO_FEES, slippage=D("0.001"))
    result = size(fees=fees)
    assert result.cash_required == D("4004")
    assert result.planned_risk == D("247.76")


def test_lot_rule():
    assert size(config=replace(RiskConfig(), lot=150)).shares == 150


def test_price_precision():
    assert initial_stop(D("20.00"), D("0.601")) == D("18.79")
    assert FeeConfig().estimate(D(4000), sell=True) == D("7.04")
    with pytest.raises(ValueError, match="tick"):
        size(entry="20.001")


@pytest.mark.parametrize("exposure", [
    Exposure(portfolio_open_risks=(D(1800), D(-1000))),
    Exposure(industry_open_risks=(D(900),)),
    Exposure(symbol_cost_risk=D(600)),
    Exposure(used_capital=D(54000)),
    Exposure(symbol_capital=D(18000)),
])
def test_caps_block_new_risk(exposure):
    assert size(exposure=exposure).shares == 0


@pytest.mark.parametrize("n", ["0", "10", "11"])
def test_invalid_stop(n):
    with pytest.raises(ValueError):
        size(n=n)
