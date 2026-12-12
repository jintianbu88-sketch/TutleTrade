from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import main, planning_store
from app.db import Base
from app.planning_db import Account, Instrument
from app.planning_types import Profile
from app.risk import FeeConfig
from tests.planning_fixture import NOW, Synthetic, market_dependency, seed

D = Decimal
ZERO_FEES = FeeConfig(D(0), D(0), D(0), D(0))
SPEC = {"symbol": "600519", "entry": "20"}


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'planning.sqlite'}")
    Base.metadata.create_all(engine)
    now = [NOW]
    provider = Synthetic()
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(planning_store, "now_utc", lambda: now[0])
    main.app.dependency_overrides[main.market_service] = market_dependency(engine, provider, lambda: now[0])
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        seed(db)
    try:
        with TestClient(main.app) as client:
            yield client, engine, provider, now
    finally:
        main.app.dependency_overrides.pop(main.market_service)
        engine.dispose()


def profile(client, **settings):
    config = Profile(fees=ZERO_FEES, **settings)
    result = client.post("/api/risk/profiles", json={"parameters": config.model_dump(mode="json"), "reason": "Synthetic test"})
    assert result.status_code == 201, result.text
    return result.json()


def draft(client, **spec):
    response = client.post("/api/plans", json=SPEC | spec)
    assert response.status_code == 201, response.text
    return response.json()


def confirm(client, plan):
    return client.post(f"/api/plans/{plan['id']}/validate")


def account(client):
    return client.get("/api/account/summary").json()


def test_initial_deposit_and_restart(scenario):
    client, engine, _, _ = scenario
    assert D(account(client)["cash"]) == D(60000)
    engine.dispose()
    with TestClient(main.app) as restarted:
        assert D(account(restarted)["equity"]) == D(60000)
        assert len(restarted.get("/api/account/ledger").json()) == 1


def test_standard_calculation_and_reservation_lifecycle(scenario):
    client, engine, _, now = scenario
    profile(client)
    calculation = client.post("/api/plans/calculate", json=SPEC).json()
    assert calculation["valid"], calculation
    assert (calculation["shares"], D(calculation["stop"]), D(calculation["risk"])) == (200, D("18.8"), D(240))
    plan = draft(client)
    assert D(account(client)["reserved"]) == 0
    for _ in range(2):
        response = confirm(client, plan)
        assert response.status_code == 200, response.text
        assert D(account(client)["reserved"]) == 4000
        assert D(account(client)["reserved_risk"]) == 240
    engine.dispose()
    assert client.get(f"/api/plans/{plan['id']}").json()["status"] == "VALIDATED"
    assert account(client)["position_count"] == 0
    assert D(account(client)["cash"]) == 60000
    assert len(client.get("/api/account/ledger").json()) == 1
    assert client.post(f"/api/plans/{plan['id']}/cancel").json()["status"] == "CANCELLED"
    assert D(account(client)["reserved"]) == 0
    expiring = draft(client)
    assert confirm(client, expiring).status_code == 200
    now[0] += timedelta(hours=6)
    assert D(account(client)["reserved_risk"]) == 0
    assert client.get(f"/api/plans/{expiring['id']}").json()["status"] == "EXPIRED"


@pytest.mark.parametrize(("scenario_type", "blocked_check"), [
    ("stale", "行情有效性"), ("short", "ATR有效性"), ("halted", "交易状态"),
    ("actions", "公司行为"), ("industry", "行业数据"), ("unknown", "账户数据完整性"),
    ("drawdown", "账户回撤限制"), ("capital", "单标的资金占比"),
    ("industry_risk", "行业风险"), ("portfolio", "组合开放风险"),
])
def test_invalid_inputs_never_reserve(scenario, scenario_type, blocked_check):
    client, engine, provider, now = scenario
    profile(client)
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        instrument = db.get(Instrument, "600519")
        account_row = db.get(Account, 1)
        if scenario_type in {"stale", "short"}:
            setattr(provider, scenario_type, True)
        elif scenario_type == "halted":
            instrument.status = "SUSPENDED"
        elif scenario_type == "actions":
            instrument.actions_clear = False
        elif scenario_type == "industry":
            instrument.industry = None
        elif scenario_type == "unknown":
            account_row.complete = False
        elif scenario_type == "drawdown":
            account_row.peak = "80000"
        else:
            account_row.positions = [{
                "symbol": "600519" if scenario_type == "capital" else "600036",
                "industry": "白酒" if scenario_type == "industry_risk" else "银行",
                "capital": "19000" if scenario_type == "capital" else "3000",
                "cost_risk": "0", "open_risk": {"industry_risk": "901", "portfolio": "1801"}.get(scenario_type, "0"),
            }]
    response = confirm(client, draft(client))
    assert response.status_code == 409, response.text
    checks = response.json()["detail"]["calculation"]["checks"]
    assert any(x["name"] == blocked_check and x["status"] == "BLOCK" for x in checks), checks
    assert D(account(client)["reserved"]) == 0


def test_lot_fees_slippage_and_turtle_caps(scenario):
    client, _, _, _ = scenario
    profile(client)
    base = client.post("/api/plans/calculate", json=SPEC).json()
    assert client.post("/api/plans/calculate", json=SPEC | {"risk_ratio": "0.001"}).json()["shares"] == 0
    assert client.post("/api/plans/calculate", json=SPEC | {"mode": "turtle"}).json()["shares"] == 200
    params = Profile(fees=replace(FeeConfig(), slippage=D("0.001")))
    assert client.post("/api/risk/profiles", json={"parameters": params.model_dump(mode="json"), "reason": "fees"}).status_code == 201
    fee = client.post("/api/plans/calculate", json=SPEC).json()
    assert D(fee["risk"]) > D(base["risk"])
    assert D(fee["per_share_risk"]) == D(fee["risk"]) / fee["shares"]
    assert D(fee["buy_fee"]) + D(fee["sell_fee"]) + D(fee["slippage"]) == D(fee["risk"]) - D(base["risk"])


@pytest.mark.parametrize("constraint", ["funds", "risk"])
def test_concurrent_plans_serialize_reservations(scenario, constraint):
    client, engine, _, now = scenario
    if constraint == "funds":
        profile(client)
        with planning_store.write(engine, lambda: now[0]) as (db, _):
            db.get(Account, 1).cash = "4500"
    else:
        profile(client, portfolio_risk=D("0.005"))
    plans = [draft(client, symbol="600519"), draft(client, symbol="600900")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda plan: confirm(client, plan), plans))
    assert sorted(response.status_code for response in responses) == [200, 409]
    summary = account(client)
    assert 0 < D(summary["reserved"]) <= D(summary["cash"])
    assert 0 < D(summary["reserved_risk"]) <= (300 if constraint == "risk" else 480)


def test_failed_edit_rolls_back_and_profile_preserves_snapshot(scenario):
    client, _, _, _ = scenario
    original_version = profile(client)
    original = confirm(client, draft(client)).json()
    endpoint = f"/api/plans/{original['id']}"
    response = client.patch(endpoint, json=SPEC | {"entry": "0.01", "revision": original["revision"]})
    assert response.status_code == 409
    assert client.get(endpoint).json() == original
    assert D(account(client)["reserved"]) == 4000
    edit = client.patch(endpoint, json=SPEC | {"entry": "21", "revision": original["revision"]})
    assert edit.status_code == 200
    saved = edit.json()
    assert D(account(client)["reserved"]) == 4200
    new_version = profile(client, first_risk=D("0.004"))
    updated = client.get(endpoint).json()
    assert updated["status"] == "DRAFT" and updated["profile_id"] == original_version["id"]
    assert updated["validation_snapshot"] == saved["validation_snapshot"]
    assert D(account(client)["reserved"]) == 0
    recalculated = confirm(client, updated).json()
    assert recalculated["profile_id"] == new_version["id"]


def test_add_path_reduces_or_rejects_and_browser_guard(scenario):
    client, engine, _, now = scenario
    profile(client, portfolio_risk=D("0.005"))
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        db.get(Account, 1).cash = "5000"
    result = client.post("/api/plans/calculate", json=SPEC).json()
    assert result["shares"] == 200
    stage = result["add_path"][0]
    assert stage["quantity"] == 0
    assert any(check["status"] == "BLOCK" for check in stage["checks"])
    assert client.post("/api/plans", json=SPEC, headers={"origin": "https://example.org"}).status_code == 403


def test_watchlist_and_provider_failure(scenario):
    client, _, provider, _ = scenario
    assert client.get("/api/instruments/search", params={"q": "茅台"}).json()[0]["symbol"] == "600519"
    created = client.post("/api/watchlist", json={"symbol": "600519", "tags": ["合成"]}).json()
    assert client.patch(f"/api/watchlist/{created['id']}", json={"note": "复盘"}).json()["note"] == "复盘"
    assert client.get("/api/watchlist", params={"q": "复盘"}).json()[0]["id"] == created["id"]
    assert client.delete(f"/api/watchlist/{created['id']}").status_code == 204
    provider.failure = True
    assert client.get("/api/market/600519/bars").status_code == 502


def test_add_path_can_reduce_to_one_lot(scenario):
    client, engine, _, now = scenario
    profile(client)
    with planning_store.write(engine, lambda: now[0]) as (db, _):
        db.get(Account, 1).cash = "6500"
    result = client.post("/api/plans/calculate", json=SPEC).json()
    assert result["shares"] == 200 and result["valid"]
    stage = result["add_path"][0]
    assert stage["quantity"] == 100 and stage["total_shares"] == 300
    assert D(stage["cash"]) <= 6500
    assert all(check["status"] == "PASS" for check in stage["checks"])
