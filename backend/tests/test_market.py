"""Synthetic Provider fixtures. These tests never make live network requests."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import akshare
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.main import app, market_service
from app.market import Adjustment, AKShareProvider, MarketError, MarketService
from app.risk import Bar

DAY = date(2024, 1, 2)
NEXT = date(2024, 1, 3)


class SyntheticProvider:
    name = "synthetic"

    def __init__(self):
        self.requests = []
        self.fail = False
        self.bars = [Bar(DAY, Decimal(10), Decimal(11), Decimal(9), Decimal("10.50"))]

    def daily_bars(self, symbol, start, end, adjustment):
        self.requests.append((symbol, start, end, adjustment))
        if self.fail:
            raise ConnectionError("Synthetic upstream timeout")
        return self.bars

    def calendar(self):
        self.requests.append("calendar")
        if self.fail:
            raise ConnectionError("Synthetic upstream timeout")
        return [DAY, NEXT]


@pytest.fixture
def setup_market(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.sqlite'}")
    Base.metadata.create_all(engine)
    provider = SyntheticProvider()
    now = [datetime(2024, 1, 3, 6, 59, tzinfo=UTC)]
    yield engine, provider, now
    engine.dispose()


def test_cache_persists_and_separates_adjustment(setup_market):
    engine, provider, now = setup_market
    with Session(engine) as session:
        service = MarketService(provider, session, 60, lambda: now[0])
        initial = service.daily_bars("600519", DAY, DAY, Adjustment.RAW)
    with Session(engine) as session:
        service = MarketService(provider, session, 60, lambda: now[0])
        assert service.daily_bars("600519", DAY, DAY, Adjustment.RAW) == initial
        assert service.daily_bars("600519", DAY, DAY, Adjustment.QFQ).adjustment == Adjustment.QFQ
        assert [request[-1] for request in provider.requests] == [Adjustment.RAW, Adjustment.QFQ]
        assert initial.model_dump(mode="json")["bars"][0]["close"] == "10.50"


def test_incomplete_day_not_queried_and_cache_key_changes_at_close(setup_market):
    engine, provider, now = setup_market
    with Session(engine) as session:
        service = MarketService(provider, session, 900, lambda: now[0])
        service.daily_bars("600519", DAY, NEXT, Adjustment.RAW)
        assert provider.requests[-1][2] == DAY
        now[0] += timedelta(minutes=1)
        service.daily_bars("600519", DAY, NEXT, Adjustment.RAW)
        assert provider.requests[-1][2] == NEXT


def test_expired_cache_cannot_mask_upstream_failure(setup_market):
    engine, provider, now = setup_market
    with Session(engine) as session:
        service = MarketService(provider, session, 60, lambda: now[0])
        service.daily_bars("600519", DAY, DAY, Adjustment.RAW)
        provider.fail = True
        now[0] += timedelta(seconds=60)
        with pytest.raises(MarketError, match="Synthetic upstream timeout"):
            service.daily_bars("600519", DAY, DAY, Adjustment.RAW)
        provider.fail = False
        assert service.daily_bars("600519", DAY, DAY, Adjustment.RAW).as_of == now[0]


@pytest.mark.parametrize("problem", ["empty", "duplicate", "outside"])
def test_rejects_anomalous_source_bars(setup_market, problem):
    engine, provider, now = setup_market
    original = provider.bars
    provider.bars = {
        "empty": [],
        "duplicate": original * 2,
        "outside": [Bar(NEXT, Decimal(10), Decimal(11), Decimal(9), Decimal(10))],
    }[problem]
    with Session(engine) as session:
        service = MarketService(provider, session, 60, lambda: now[0])
        with pytest.raises(MarketError):
            service.daily_bars("600519", DAY, DAY, Adjustment.RAW)
        provider.bars = original
        assert service.daily_bars("600519", DAY, DAY, Adjustment.RAW).bars == original


@pytest.mark.parametrize(("adjustment", "ak_argument"), [(Adjustment.RAW, ""), (Adjustment.QFQ, "qfq"), (Adjustment.HFQ, "hfq")])
def test_akshare_installed_interface_mapping(monkeypatch, adjustment, ak_argument):
    def synthetic_frame(symbol, period, start_date, end_date, adjust):
        assert (symbol, period, start_date, end_date, adjust) == (
            "600519", "daily", "20240102", "20240103", ak_argument,
        )
        return pd.DataFrame([{"日期": DAY, "开盘": 10, "最高": 11, "最低": 9, "收盘": 10.5}])

    monkeypatch.setattr(akshare, "stock_zh_a_hist_em", synthetic_frame)
    assert AKShareProvider().daily_bars("600519", DAY, NEXT, adjustment)[0].close == Decimal("10.5")


def test_calendar_persists(setup_market):
    engine, provider, now = setup_market
    with Session(engine) as session:
        service = MarketService(provider, session, 60, lambda: now[0])
        assert service.calendar().dates == service.calendar().dates == [DAY, NEXT]
        assert provider.requests == ["calendar"]


def test_market_error_and_invalid_symbol_http_status(setup_market):
    engine, provider, now = setup_market
    provider.fail = True

    def override():
        with Session(engine) as session:
            yield MarketService(provider, session, 60, lambda: now[0])

    app.dependency_overrides[market_service] = override
    try:
        with TestClient(app) as client:
            params = {"symbol": "600519", "start": str(DAY), "end": str(DAY)}
            assert client.get("/api/market/bars", params=params).status_code == 502
            params["symbol"] = "300001"
            assert client.get("/api/market/bars", params=params).status_code == 422
            assert client.get("/api/market/calendar").status_code == 502
    finally:
        app.dependency_overrides.pop(market_service)


@pytest.mark.parametrize(("symbol","upstream_symbol","mode"), [
    ("600519","sh600519",Adjustment.RAW), ("000001","sz000001",Adjustment.QFQ),
    ("600519","sh600519",Adjustment.HFQ),
])
def test_tencent_preserves_exchange_modes_and_share_volume(monkeypatch,symbol,upstream_symbol,mode):
    from app.market import AKShareTencentProvider

    def fake(symbol,start_date,end_date,adjust):
        assert (symbol,start_date,end_date,adjust)==(
            upstream_symbol,"20240102","20240102","" if mode==Adjustment.RAW else mode.value,
        )
        return pd.DataFrame([{"date":date(2024,1,2),"open":10,"high":11,"low":9,"close":"10.005","volume":3400}])

    monkeypatch.setattr(akshare,"stock_zh_a_hist_tx",fake)
    bar=AKShareTencentProvider().daily_bars(symbol,date(2024,1,2),date(2024,1,2),mode)[0]
    assert bar.close==Decimal("10.005") and bar.volume==Decimal(3400)
