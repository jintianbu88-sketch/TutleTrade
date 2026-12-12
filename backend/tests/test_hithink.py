"""Synthetic REST fixtures for the documented Hithink contract."""
from datetime import date
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.hithink import HithinkProvider
from app.main import app
from app.market import Adjustment, MarketError


@pytest.mark.parametrize(("symbol", "adjustment", "thscode", "mode"), [
    ("600519", Adjustment.RAW, "600519.SH", "none"),
    ("000001", Adjustment.QFQ, "000001.SZ", "forward"),
    ("600519", Adjustment.HFQ, "600519.SH", "backward"),
])
def test_daily_bars(symbol, adjustment, thscode, mode):
    def upstream(request):
        assert request.url.host == "fuyao.aicubes.cn"
        assert request.headers["X-api-key"] == "synthetic"
        assert request.url.path == "/api/a-share/prices/historical"
        assert dict(request.url.params) == {
            "thscode": thscode, "interval": "1d", "start": "1704124800000",
            "end": "1704211199999", "adjust": mode,
        }
        return httpx.Response(200, content=b'{"code":0,"data":{"item":[{"date_ms":1704124800000,'
            b'"open_price":10.01,"high_price":11.00,"low_price":10.00,"close_price":10.1234567890123456789}]}}')

    with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
        bars = HithinkProvider(client, "synthetic").daily_bars(symbol, date(2024, 1, 2), date(2024, 1, 2), adjustment)
    assert bars[0].day == date(2024, 1, 2)
    assert bars[0].close == Decimal("10.1234567890123456789")


def test_calendar():
    def upstream(request):
        assert request.url.path == "/api/a-share/calendar/trading-days"
        assert not request.url.query
        return httpx.Response(200, json={"code": 0, "data": {"item": [{"date": "20240102"}]}})

    with httpx.Client(transport=httpx.MockTransport(upstream)) as client:
        assert HithinkProvider(client, "synthetic").calendar() == [date(2024, 1, 2)]


@pytest.mark.parametrize(("status", "payload", "error"), [
    (200, {"code": 2003, "message": "synthetic"}, "business code 2003"),
    (200, {"code": 0, "data": {"item": None}}, "Invalid Hithink response"),
    (302, {}, "HTTP 302"),
    (429, {}, "HTTP 429"),
])
def test_failed_requests_do_not_expose_headers(status, payload, error):
    transport = httpx.MockTransport(lambda request: httpx.Response(
        status, json=payload, headers={"Location": "https://example.org"},
    ))
    with httpx.Client(transport=transport) as client, pytest.raises(MarketError, match=error) as exc:
        HithinkProvider(client, "synthetic").calendar()
    assert "synthetic" not in str(exc.value)


def test_explicit_hithink_source_requires_binding(monkeypatch):
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "")
    settings.cache_clear()
    try:
        response = TestClient(app).get("/api/market/calendar", params={"provider": "hithink"})
    finally:
        settings.cache_clear()
    assert response.status_code == 503


def test_market_route_returns_hithink_source_and_uses_cache(monkeypatch, tmp_path):
    from sqlalchemy import create_engine

    from app import main
    from app.db import Base

    database = create_engine(f"sqlite:///{tmp_path / 'route.sqlite'}")
    Base.metadata.create_all(database)
    monkeypatch.setattr(main, "engine", database)
    monkeypatch.setenv("HITHINK_FINANCE_API_KEY", "synthetic")
    requests = []

    def upstream(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"item": [{"date": "20240102"}]}})

    with httpx.Client(transport=httpx.MockTransport(upstream)) as mock_client:
        monkeypatch.setattr(main, "HithinkProvider", lambda client, key: HithinkProvider(mock_client, key))
        settings.cache_clear()
        try:
            with TestClient(app) as client:
                first = client.get("/api/market/calendar", params={"provider": "hithink"})
                cached = client.get("/api/market/calendar", params={"provider": "hithink"})
        finally:
            settings.cache_clear()
            database.dispose()

    assert first.status_code == cached.status_code == 200
    assert first.json() == cached.json()
    assert first.json()["provider"] == "hithink"
    assert first.json()["dates"] == ["2024-01-02"]
    assert len(requests) == 1
