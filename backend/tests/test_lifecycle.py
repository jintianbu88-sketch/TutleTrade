"""Phase 03 acceptance tests. Every price and receipt here is synthetic."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import main, planning_store
from app.book import BookError
from app.db import Base
from app.lifecycle_db import DailySnapshot
from app.lifecycle_store import replay
from app.planning_db import Instrument
from app.risk import Bar
from scripts.backup_book import copy_book
from tests.planning_fixture import DAY, NOW, Synthetic, market_dependency, seed
from tests.test_planning import account, confirm, draft, profile

D = Decimal


class LifecycleMarket(Synthetic):
    def __init__(self):
        super().__init__()
        self.overrides = {}

    def calendar(self):
        return super().calendar() + [
            DAY + timedelta(days=i) for i in range(1, 31)
            if (DAY + timedelta(days=i)).weekday() < 5 and i != 21
        ]

    def daily_bars(self, symbol, start, end, adjustment):
        return [self.overrides.get(bar.day, bar) for bar in super().daily_bars(symbol, start, end, adjustment)]


@pytest.fixture
def case(tmp_path, monkeypatch):
    database = tmp_path / "book.sqlite"
    engine = create_engine(f"sqlite:///{database}")
    Base.metadata.create_all(engine)
    now = [NOW]
    provider = LifecycleMarket()
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(planning_store, "now_utc", lambda: now[0])
    dependency = market_dependency(engine, provider, lambda: now[0])
    main.app.dependency_overrides[main.market_service] = dependency
    main.app.dependency_overrides[main.lifecycle_market_service] = dependency
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        seed(db)
    try:
        with TestClient(main.app) as client:
            profile(client)
            yield client, engine, provider, now, database
    finally:
        main.app.dependency_overrides.clear()
        engine.dispose()


def fill_payload(key, *, side="BUY", quantity=200, price="20", when=NOW-timedelta(minutes=10), plan_id=None,
                 reason="合成验收", symbol="600519", fee="0"):
    return dict(request_key=key, instrument_id=symbol, plan_id=plan_id, side=side,
                execution_reason=reason, quantity=quantity, price=price, commission=fee,
                execution_time=when.isoformat(), source="synthetic-test",
                manual_n="0.6", manual_initial_stop="18.8")


def filled(client, key, expected="BOOKED", **kwargs):
    response = client.post("/api/executions", json=fill_payload(key, **kwargs))
    assert response.status_code == 201, response.text
    assert response.json()["status"] == expected, response.text
    return response.json()


def detail(client, trade_id):
    response = client.get(f"/api/positions/{trade_id}")
    assert response.status_code == 200, response.text
    return response.json()


def planned(client):
    plan = draft(client)
    assert confirm(client, plan).status_code == 200
    return plan["id"]


def later(context, days=3, hours=0):
    client, engine, provider, now, _ = context
    now[0] += timedelta(days=days, hours=hours)
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        db.get(Instrument, "600519").verified_day = now[0].date().isoformat()
    return now[0] - timedelta(minutes=10)


def test_first_fill_deducts_amount_and_fees_and_is_idempotent(case):
    client, *_ = case
    plan_id = planned(client)
    buy = filled(client, "fill-1", plan_id=plan_id, fee="5")
    same = filled(client, "fill-1", plan_id=plan_id, fee="5")
    assert buy["execution_id"] == same["execution_id"]
    assert D(account(client)["cash"]) == 55995
    position = detail(client, buy["trade_id"])
    assert position["quantity"] == 200 and position["sellable"] == 0
    assert D(position["frozen_r0"]) == 245
    assert client.get(f"/api/plans/{plan_id}").json()["status"] == "FILLED"
    assert D(account(client)["reserved"]) == 0
    assert position["lots"][0]["sellable_on"] == "2026-12-14"


def test_concurrent_broker_delivery_posts_one_cash_flow(case):
    client, *_ = case
    payload = {**fill_payload("broker-1"), "broker_execution_id": "broker-stable"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/api/executions", json=payload), range(2)))
    assert responses[0].json()["execution_id"] == responses[1].json()["execution_id"]
    assert len(client.get("/api/account/cash-flows").json()["items"]) == 2


@pytest.mark.parametrize("complete", [False, True])
def test_partial_fill_recomputes_and_releases_reservation(case, complete):
    client, *_ = case
    plan_id = planned(client)
    first = filled(client, "partial", plan_id=plan_id, quantity=100, price="20.1")
    assert client.get(f"/api/plans/{plan_id}").json()["status"] == "PARTIALLY_FILLED"
    assert D(account(client)["reserved"]) == 2000
    assert D(account(client)["reserved_risk"]) == 120
    position = detail(client, first["trade_id"])
    assert not position["risk_frozen"]
    assert D(position["temporary_r0"]) == 130
    if complete:
        filled(client, "rest", plan_id=plan_id, quantity=100, price="20.2")
    else:
        assert client.post(f"/api/plans/{plan_id}/cancel").json()["status"] == "CANCELLED"
    assert D(account(client)["reserved"]) == 0
    final = detail(client, first["trade_id"])
    assert final["quantity"] == (200 if complete else 100)
    assert D(final["frozen_r0"]) == (270 if complete else 130)


def test_tplus_fifo_partial_exit_and_cash(case):
    client, *_ = case
    entry = filled(client, "first", fee="5")
    pending = filled(client, "same-day", side="SELL", price="21", quantity=100, expected="RECONCILIATION_REQUIRED")
    assert "T+1" in pending["reconciliation_reason"]
    assert D(account(client)["cash"]) == 55995
    second_time = later(case)
    filled(client, "second", quantity=100, price="20.3", when=second_time, fee="5")
    later_time = later(case, days=1)
    filled(client, "out", side="SELL", quantity=150, price="21", when=later_time, fee="2")
    trade = detail(client, entry["trade_id"])
    assert trade["quantity"] == 150
    assert D(trade["realized_basis"]) == D("3003.75")
    assert D(trade["remaining_basis"]) == D("3036.25")
    assert trade["lots"][0]["remaining"] == 50
    assert D(account(client)["cash"]) == D("57108")


@pytest.mark.parametrize(("when", "symbol", "quantity"), [
    (NOW + timedelta(days=1), "600519", 100),
    (NOW + timedelta(days=21), "600519", 100),
    (NOW - timedelta(minutes=10), "600519", 1_000_000),
])
def test_calendar_or_cash_failure_preserves_facts(case, when, symbol, quantity):
    client, engine, _, now, _ = case
    now[0] = max(now[0], when + timedelta(minutes=1))
    row = filled(client, "nonbookable", when=when, quantity=quantity, symbol=symbol, expected="RECONCILIATION_REQUIRED")
    assert row["quantity"] == quantity and D(account(client)["cash"]) == 60000
    assert client.get("/api/positions").json() == []


def test_standard_turtle_path_and_risk_violations(case):
    client, *_ = case
    first = filled(client, "unit1")
    identity = first["trade_id"]
    for index, (price, stop, cost, average) in enumerate((
        ("20.3", "19.1", "420", "20.15"), ("20.6", "19.4", "540", "20.3"), ("20.9", "19.7", "600", "20.45")
    ), 2):
        previous = detail(client, identity)
        assert D(previous["next_add"]) == D(price)
        filled(client, f"unit{index}", price=price)
        actual = detail(client, identity)
        assert actual["quantity"] == 200 * index
        assert D(actual["frozen_r0"]) == 240
        assert D(actual["stop"]) == D(stop)
        assert D(actual["cost_risk"]) == D(cost)
        assert D(actual["average_cost"]) == D(average)
    assert D(detail(client, identity)["buy_amount"]) == 16360
    excess = filled(client, "unit5", price="21.2", quantity=500)
    assert "UNIT_LIMIT_EXCEEDED" in excess["violations"]
    assert client.get("/api/risk/events", params={"kind": "ACTUAL_RISK_EXCEEDED"}).json()


def test_add_plan_recalculates_and_blocks_duplicate(case):
    client, *_ = case
    identity = filled(client, "open")["trade_id"]
    preview = client.post(f"/api/positions/{identity}/add-plan", json={"preview": True})
    assert preview.status_code == 200, preview.text
    assert preview.json()["shares"] == 200
    late = client.post(f"/api/positions/{identity}/add-plan", json={"candidate_price": "200", "preview": True})
    assert late.status_code == 200 and not late.json()["valid"]
    real = client.post(f"/api/positions/{identity}/add-plan", json={})
    assert real.status_code == 200, real.text
    plan_id = real.json()["plan_id"]
    assert client.post(f"/api/positions/{identity}/add-plan", json={}).status_code == 409
    filled(client, "fill-add", plan_id=plan_id, quantity=100, price="20.4")
    assert client.get(f"/api/plans/{plan_id}").json()["status"] == "PARTIALLY_FILLED"
    assert D(detail(client, identity)["stop"]) == D("19.20")
    assert D(detail(client, identity)["frozen_r0"]) == 240


def test_close_net_pnl_r_and_reopen(case):
    client, *_ = case
    first = filled(client, "open", fee="5")
    instant = later(case)
    filled(client, "close", side="SELL", price="21", when=instant, fee="7")
    archived = detail(client, first["trade_id"])
    assert archived["status"] == "CLOSED"
    assert D(archived["net_pnl"]) == 188
    assert D(archived["r_multiple"]) == D(188) / D(245)
    assert D(account(client)["cash"]) == 60188
    new = filled(client, "new", when=instant)
    assert new["trade_id"] != first["trade_id"]


def test_record_then_correct_with_audited_cash_and_inventory(case):
    client, *_ = case
    old = filled(client, "old")
    response = client.post(f"/api/executions/{old['execution_id']}/correct",
                           json={"replacement": fill_payload("corrected", quantity=100, price="20.5"), "reason": "券商数量更正"})
    assert response.status_code == 201 and response.json()["status"] == "BOOKED", response.text
    assert detail(client, old["trade_id"])["quantity"] == 100
    flows = client.get("/api/account/cash-flows").json()
    assert sum(D(item["amount"]) for item in flows["items"]) == D(flows["balance"]) == 57950
    assert flows["items"][-1]["kind"] == "EXECUTION_CORRECTION"
    assert {row["status"] for row in client.get("/api/executions").json()} == {"BOOKED", "SUPERSEDED"}
    instant = later(case)
    filled(client, "sell", side="SELL", quantity=100, when=instant)
    response = client.post(f"/api/executions/{response.json()['execution_id']}/correct", json={
        "replacement": fill_payload("invalid-correction", quantity=50), "reason": "冲销后库存不足",
    })
    assert response.json()["status"] == "RECONCILIATION_REQUIRED"
    assert D(account(client)["cash"]) == 59950


def test_manual_stop_monotonicity_and_future_bar_exclusion(case):
    client, _, market, now, _ = case
    trade = filled(client, "open")
    route = f"/api/positions/{trade['trade_id']}/stop"
    assert client.post(route, json={"method": "MANUAL", "price": "18.7", "reason": "lower"}).status_code == 409
    assert client.post(route, json={"method": "MANUAL", "price": "19.2", "reason": "raise"}).status_code == 200
    now[0] += timedelta(hours=6)
    market.overrides[DAY + timedelta(days=3)] = Bar(DAY + timedelta(days=3), D(45), D(50), D(45), D(50))
    result = client.post(route, json={"method": "DONCHIAN_10", "reason": "收盘通道"})
    assert result.status_code == 200, result.text
    assert result.json()["market_snapshot"]["day"] == DAY.isoformat()
    assert max(bar["day"] for bar in result.json()["market_snapshot"]["bars"]) == DAY.isoformat()
    assert result.json()["effective_at"].startswith("2026-12-14")
    assert D(detail(client, trade["trade_id"])["stop"]) == D("19.2")


def test_daily_gap_limit_and_intraday_order_no_fills(case):
    client, _, market, _, _ = case
    trade = filled(client, "open")
    later(case, hours=6)
    day = DAY + timedelta(days=3)
    market.overrides[day] = Bar(day, D(18), D(18), D(18), D(18), D(100))
    first = client.post("/api/jobs/daily-sync", params={"day": day.isoformat()})
    assert first.status_code == 200, first.text
    assert first.json()["complete"]
    again = client.post("/api/jobs/daily-sync", params={"day": day.isoformat()})
    assert again.json() == first.json()
    assert len(client.get("/api/account/snapshots").json()) == 1
    event_types = {item["kind"] for item in client.get("/api/risk/events").json()}
    assert {"STOP_TRIGGERED", "STOP_BREACHED", "EXIT_EXECUTION_BLOCKED"}.issubset(event_types)
    position = detail(client, trade["trade_id"])
    assert position["quantity"] == 200 and position["stop_breached"]
    assert D(position["penetration"]) == 160 and not position["complete"]
    market.overrides[day] = Bar(day, D(20), D("20.5"), D("18.5"), D(20), D(200))
    # Evict just the synthetic provider cache for the changed fixture.
    from sqlalchemy import delete
    from app.db import MarketCache
    with planning_store.write(case[1], lambda: case[3][0]) as (db, _):
        db.execute(delete(MarketCache))
    assert client.post("/api/jobs/daily-sync", params={"day": day.isoformat()}).status_code == 200
    assert client.get("/api/risk/events", params={"kind": "INTRADAY_ORDER_UNKNOWN"}).json()
    assert len(client.get("/api/executions").json()) == 1


def test_corporate_actions_preserve_history_and_settle_cash(case):
    client, _, _, _, _ = case
    trade = filled(client, "open")
    day = DAY + timedelta(days=3)
    common = dict(trade_id=trade["trade_id"], source="Synthetic corporate action fixture",
                  announcement_date=DAY.isoformat(), record_date=DAY.isoformat(), ex_date=day.isoformat())
    dividend = common | {"external_key": "dividend", "kind": "DIVIDEND", "cash_amount": "120", "payment_date": (day + timedelta(days=1)).isoformat()}
    split = common | {"external_key": "split", "kind": "BONUS", "share_factor": "2", "price_factor": "0.5"}
    for data in (dividend, split):
        first = client.post("/api/corporate-actions", json=data)
        assert first.status_code == 201
        assert client.post("/api/corporate-actions", json=data).json()["id"] == first.json()["id"]
    later(case, hours=6)
    assert client.post("/api/jobs/daily-sync", params={"day": day.isoformat()}).status_code == 200
    changed = detail(client, trade["trade_id"])
    assert changed["quantity"] == 400
    assert D(changed["average_cost"]) == 10
    assert D(changed["frozen_r0"]) == 240 and D(changed["frozen_n"]) == D("0.6")
    assert D(changed["current_n"]) == D("0.3") and D(changed["stop"]) == D("9.4")
    flows = client.get("/api/account/cash-flows").json()
    assert D(flows["receivables"]) == 120 and D(flows["balance"]) == 56000
    later(case, days=1)
    assert client.post("/api/jobs/daily-sync", params={"day": (day + timedelta(days=1)).isoformat()}).status_code == 200
    flows = client.get("/api/account/cash-flows").json()
    assert D(flows["receivables"]) == 0 and D(flows["balance"]) == 56120
    assert len([item for item in flows["items"] if item["kind"] == "DIVIDEND"]) == 1


def test_backup_restore_balances_with_book_journal(case):
    client, engine, _, _, source = case
    filled(client, "open", fee="5")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE alembic_version (version_num TEXT)")
        conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('0003')")
    backup, restored = source.with_name("backup.sqlite"), source.with_name("restored.sqlite")
    copy_book(source, backup)
    copy_book(backup, restored)
    with sqlite3.connect(restored) as db:
        assert db.execute("SELECT cash FROM accounts WHERE id=1").fetchone() == ("55995",)
        assert db.execute("SELECT remaining FROM position_lots").fetchone() == (200,)
        assert db.execute("SELECT count(*) FROM executions").fetchone() == (1,)
    with pytest.raises(FileExistsError):
        copy_book(source, restored)
