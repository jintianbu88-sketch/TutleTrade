from fastapi.testclient import TestClient

from app.main import app


def test_risk_endpoint_standard_case():
    response = TestClient(app).post("/api/risk/size", json={
        "equity": "60000", "cash": "60000", "entry": "20", "n": "0.6",
        "fees": {"commission": "0", "minimum_commission": "0", "transfer": "0", "stamp_duty": "0"},
    })
    assert response.status_code == 200
    assert response.json() == {
        "stop": "18.80", "risk_budget": "300.000", "turtle_unit": "1000.0", "shares": 200,
        "notional": "4000", "cash_required": "4000.00", "planned_risk": "240.00",
    }


def test_invalid_risk_config_rejected():
    response = TestClient(app).post("/api/risk/size", json={
        "equity": "60000", "cash": "60000", "entry": "20", "n": "0.6", "config": {"lot": 0},
    })
    assert response.status_code == 422
