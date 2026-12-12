"""Synthetic market used by both business tests and the isolated E2E server."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.market import MarketService
from app.planning_db import Instrument
from app.risk import Bar

NOW = datetime(2026, 12, 11, 2, tzinfo=UTC)
DAY = date(2026, 12, 11)
D = Decimal
SYMBOLS = ("000001", "600036", "600519", "600900")


class Synthetic:
    name = "synthetic-test"

    def __init__(self):
        self.stale = False
        self.short = False
        self.failure = False
        self.chart = False

    def calendar(self):
        return [day for i in range(401) if (day := DAY - timedelta(days=400-i)).weekday() < 5]

    def daily_bars(self, symbol, start, end, adjustment):
        if self.failure:
            raise ConnectionError("synthetic network failure")
        days = [day for day in self.calendar() if start <= day <= end]
        days = days[:-1] if self.stale else days
        days = days[-6:] if self.short else days
        bars = []
        for i, day in enumerate(days):
            center = D(20) if not self.chart else D("17") + D(i % 45) / 12 + D(i) / 90
            bars.append(Bar(day, center - D("0.08"), center + D("0.3"), center - D("0.3"),
                            center, D(600000 + (i * 31787 % 800000))))
        return bars


def seed(db):
    for symbol, industry in zip(SYMBOLS, ("银行", "银行", "白酒", "公用事业")):
        name = {"000001": "平安银行", "600036": "招商银行", "600519": "贵州茅台", "600900": "长江电力"}[symbol]
        db.merge(Instrument(symbol=symbol, name=name, exchange="SH" if symbol.startswith("6") else "SZ",
                            board="MAIN", industry=industry, status="TRADING", actions_clear=True,
                            verified_day=DAY.isoformat(), source="synthetic-test"))


def market_dependency(engine, provider, clock):
    def dependency():
        with Session(engine) as db:
            yield MarketService(provider, db, 900, clock)
    return dependency
