"""Synthetic research acceptance data. These rows never enter the development database."""
from datetime import timedelta
from decimal import Decimal
import csv
import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import main
from app.db import Base
from app.lifecycle_db import TradeRecord
from app.research import attribution, core, equity, sampling, service
from app.research.scope import ResearchScope

D = Decimal
OPEN = "2026-01-03T02:00:00+00:00"
EXIT = "2026-01-05T02:00:00+00:00"


def trade(i, pnl, r0="300", **overrides):
    return {"id":i,"symbol":"600519","status":"CLOSED","opened_at":OPEN,"closed_at":EXIT,
            "net_pnl":str(pnl),"frozen_r0":r0,"risk_frozen":bool(r0),"holding_sessions":2,
            "holding_sessions_complete":True,"strategy":"突破","daily_path":{"2026-01-03":"0","2026-01-04":"-100"},
            "max_stop_penetration":"0","first_plan":{"strategy_version":"turtle/v1","tags":["趋势","突破"],
            "entry_reference":{"industry":"白酒","board":"MAIN"},"profile_id":1,"market_as_of":"2026-01-02T07:30:00+00:00",
            "market_snapshot":{"date":"2026-01-02","ma20":"20","ma60":"19","atr_ratio":"0.03"}}}|overrides


def stats(items):
    accepted, rs, reasons = core.subset(items)
    return core.summary(accepted,rs),reasons


@pytest.mark.parametrize(("pnls","state","wins","losses","ties"),[
    ([], "undefined",0,0,0),([1],"positive_infinity",1,0,0),([100,200],"positive_infinity",2,0,0),
    ([-1,-2],"defined",0,2,0),([0,0],"undefined",0,0,2),([100,-50,0],"defined",1,1,1),
])
def test_empty_one_sided_and_ties(pnls,state,wins,losses,ties):
    s,_=stats([trade(i,p) for i,p in enumerate(pnls)])
    assert (s["winners"],s["losers"],s["ties"])==(wins,losses,ties)
    assert s["amount_pf"]["status"]==state
    if pnls:
        assert s["win_rate"]==D(wins)/len(pnls)


def test_standard_thirty_trade_dataset():
    s,_=stats([trade(i,960 if i<11 else -300) for i in range(30)])
    assert s["win_rate"]==D(11)/30
    assert s["r_payoff"]["value"]==D("3.2")
    assert (s["gross_profit"],s["gross_loss"],s["net_pnl"])==(10560,5700,4860)
    assert (s["cumulative_r"],s["mean_r"],s["expectancy_decomposed"])==(D("16.2"),D(".54"),D(".54"))
    assert s["amount_pf"]["value"]==D(10560)/5700
    assert s["r_pf"]["value"].quantize(D(".00000001"))==D("1.85263158")
    assert s["break_even_win_rate"].quantize(D(".000001"))==D(".238095")


def test_missing_r_and_money_pf_different_and_open_excluded():
    rows=[trade(1,200,"100"),trade(2,-100,"200"),trade(3,50,None),
          trade(4,1000,closed_at=None),trade(5,900,ledger_unreconciled=True)]
    s,reasons=stats(rows)
    assert s["completed"]==3 and s["r_excluded"]==1
    assert s["amount_pf"]["value"]==D("2.5") and s["r_pf"]["value"]==4
    assert set(reasons)=={"未完全退出","账本、成交或公司行为待核对"}


def test_distribution_boundaries_and_tail_values():
    values=[D(x) for x in ("-30","-2","-1.2","-1","-.01","0",".01","1","2","3","5","10","200")]
    rows=[trade(i,r*300) for i,r in enumerate(values)]
    accepted,rs,_=core.subset(rows)
    data=core.distribution(rs)
    assert [b["count"] for b in data["bins"]]==[1,2,2,1,1,1,1,1,1,2]
    assert data["extreme_losses"][0]["r"]==-30
    assert data["quantiles"]["1"]==200
    assert core.tail(accepted,rs)["expectancy_without_max"]==sum(values[:-1],D(0))/12


def test_excursions_include_start_and_final_exit():
    row=trade(1,-900,daily_path={"2026-01-03":"600","2026-01-04":"-90"})
    result=core.excursions(row,D(-3))
    assert (result["mae_r"],result["mfe_r"],result["giveback_r"],result["capture_rate"])==(D(-3),D(2),D(5),D("-1.5"))


def test_flow_neutrality_dividend_and_mark_to_market():
    snaps=[{"day":f"2026-01-0{i}","complete":True,"data":{"equity":amt,"previous_session":f"2026-01-0{i-1}",
            "unrealized_pnl":"200" if i==5 else "0"}} for i,amt in enumerate((60000,70000,65000,65100,65300),1)]
    flows=[{"kind":k,"day":f"2026-01-0{i}","id":i,"occurred_at":f"2026-01-0{i}T04:00:00+00:00","equity_before":b,"amount":a}
           for i,k,a,b in [(2,"CASH_ADJUST","10000","60000"),(3,"CASH_ADJUST","-5000","70000"),(4,"DIVIDEND","100",None)]]
    curve=equity.equity_curve(snaps,flows,D(60000))
    points=curve["points"]
    assert [p["nav"] for p in points[:3]]==[D(1)]*3
    assert points[-1]["unrealized_pnl"]==200 and points[-1]["cumulative_pnl"]==300
    assert points[3]["daily_return"]>0
    assert equity.drawdowns(points)["maximum"]==0
    assert curve["external_flows"][1]["equity_after"]==65000


def test_missing_snapshot_and_missing_cash_flow_valuation():
    snaps=[{"day":f"2026-01-0{i}","complete":i!=2,"data":{"equity":amt,"previous_session":f"2026-01-0{i-1}"}}
           for i,amt in enumerate((60000,59000,61000,62000),1)]
    flows=[{"kind":"CASH_ADJUST","day":"2026-01-04","id":1,"occurred_at":"2026-01-04T04:00:00+00:00","amount":"1000"}]
    points=equity.equity_curve(snaps,flows,D(60000))["points"]
    assert points[1]["equity"] is None and points[2]["daily_return"] is None
    assert points[3]["nav"] is None and points[3]["cumulative_pnl"]==1000


def test_drawdown_recovery_and_sample_annual_guard():
    points=[{"day":f"2026-03-0{i}","nav":D(n),"daily_return":None if i==1 else D(".01")}
            for i,n in enumerate(("1","0.8","0.9","1","0.95"),1)]
    r=equity.drawdowns(points)
    assert r["maximum"]==D(".2") and r["current"]==D(".05")
    assert r["deepest"]["start"]=="2026-03-01" and r["deepest"]["trough"]=="2026-03-02"
    assert r["deepest"]["recovered"]=="2026-03-04" and r["episodes"][-1]["recovered"] is None
    assert r["annual_hidden"] and r["calmar"]["status"]=="undefined" and r["sharpe"]["status"]=="undefined"


def test_unit_standard_values_and_sum():
    unit=[dict(number=i,gross=p*200,sale="4800",fees="0",sell_fees="0",company_cash="0")
          for i,p in enumerate(map(D,("20","20.3","20.6","20.9")),1)]
    data=attribution.unit_attribution([trade(1,2840,"240",units=unit)])
    assert [u["net_pnl"] for u in data["trades"][0]["units"]]==[800,740,680,620]
    assert stats([trade(1,2840,"240")])[0]["mean_r"].quantize(D(".00000001"))==D("11.83333333")


def test_no_lookahead_labels_and_group_overlap():
    row=trade(1,200)
    row["attributes"]=service.attributes(row,[])
    assert row["attributes"]["market_regime"]=="上行"
    row["first_plan"]["market_snapshot"]["date"]="2026-01-04"
    assert service.attributes(row,[])["market_regime"] is None
    assert attribution.group_stats([row],[],"tags")["overlapping_groups"]
    assert len(attribution.group_stats([row],[],"tags")["groups"])==2


def test_sampling_seed_weak_sample_and_ruin():
    assert sampling.bootstrap([1],100,42,"iid",5)["status"]=="insufficient_samples"
    assert sampling.reliability([1],[1])["approximate_ci"] is None
    values=[3.2]*11+[-1]*19
    for method in ("iid","block"):
        assert sampling.bootstrap(values,1000,42,method,5)==sampling.bootstrap(values,1000,42,method,5)
    r=sampling.simulate([-100.0],initial=60000,trades=4,risk=.02,paths=5,seed=42,mode="iid",block=2,threshold=.2)
    assert r["ruin_frequency"]==1 and all(p["0.95"]==0 for p in r["path_bands"][1:])


def test_api_scope_export_revision_and_filter(tmp_path,monkeypatch):
    engine=create_engine(f"sqlite:///{tmp_path/'research.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main,"engine",engine)
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        db.add(ResearchScope(account_id=1,kind="test"))
        for i in range(30):
            row=trade(i+1,960 if i<11 else -300)
            db.add(TradeRecord(id=i+1,symbol=row["symbol"],status=row["status"],data=row))
        db.commit()
    client=TestClient(main.app)
    summary=client.get("/api/statistics/summary",params={"industry":"白酒","tag":"趋势"}).json()
    assert summary["sample_count"]==30 and summary["data"]["net_pnl"]=="4860"
    assert client.get("/api/statistics/summary",params={"account_kind":"real"}).status_code==404
    assert client.get("/api/statistics/summary",params={"industry":"无"}).json()["sample_count"]==0
    exported=client.get("/api/export",params={"format":"json","metric":"summary"}).json()
    csv_text=client.get("/api/export",params={"format":"csv","metric":"summary"}).text.lstrip("\ufeff")
    values=dict(csv.reader(io.StringIO(csv_text)))
    assert json.loads(values["data"])==summary["data"]==exported["data"]
    original=summary["data_revision"]
    with Session(engine) as db:
        row=db.get(TradeRecord,1)
        row.data={**row.data,"net_pnl":"961"}
        db.commit()
    updated=client.get("/api/statistics/summary").json()
    assert updated["data_revision"]!=original and updated["data"]["net_pnl"]=="4861"
    assert client.post("/api/research/monte-carlo",json={}).status_code==501


def test_partial_exit_fees_conserve_all_unit_pnl(case):
    from tests.test_lifecycle import detail, filled, later
    client, *_=case
    root=filled(client,"research-first",fee="3")
    filled(client,"research-second",quantity=100,price="20.3",fee="2")
    at=later(case)
    filled(client,"research-partial",side="SELL",quantity=250,price="24",fee="5",when=at)
    filled(client,"research-last",side="SELL",quantity=50,price="24",fee="2",when=at)
    row=detail(client,root["trade_id"])
    measured=attribution.unit_attribution([row])
    assert not measured["unreconciled_unit_trade_ids"]
    units=measured["trades"][0]["units"]
    assert sum(x["net_pnl"] for x in units)==D(row["net_pnl"])==1158
    assert sum(x["fees"] for x in units)==12


from tests.test_lifecycle import case


def test_daily_reconciliation_keeps_unverified_ledger_out_of_nav(case):
    from tests.test_lifecycle import filled
    client, _, _, now, _ = case
    filled(client, "research-open")
    filled(client, "research-tplus-pending", side="SELL", expected="RECONCILIATION_REQUIRED")
    now[0] += timedelta(hours=6)
    response=client.post("/api/jobs/daily-sync")
    assert response.status_code==200 and not response.json()["complete"], response.text
    assert response.json()["equity"] is None and response.json()["pending_execution"]


def test_intra_book_adjustment_is_not_investment_profit():
    snapshots=[{"day":"2026-01-02","complete":True,"data":{"equity":"60000"}},
               {"day":"2026-01-05","complete":True,"data":{"equity":"61000","previous_session":"2026-01-02"}}]
    flows=[{"id":1,"kind":"CASH_ADJUST","flow_class":"RECONCILIATION","day":"2026-01-05",
            "occurred_at":"2026-01-05T04:00:00+00:00","amount":"1000"}]
    result=equity.equity_curve(snapshots,flows,D(60000))
    assert result["points"][-1]["equity"]==61000
    assert result["points"][-1]["nav"] is None and result["points"][-1]["cumulative_pnl"] is None
    assert result["external_flows"][0]["status"]=="unresolved_book_reconciliation"


def test_reports_and_exports_use_identical_periods(tmp_path,monkeypatch):
    from sqlalchemy.orm import Session
    engine=create_engine(f"sqlite:///{tmp_path/'reports.sqlite'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main,"engine",engine)
    with Session(engine) as db:
        db.add(ResearchScope(account_id=1,kind="simulation"))
        for i, day in enumerate(("2026-01-05","2026-02-02"),1):
            sample=trade(i,960,closed_at=day+"T03:00:00+00:00")
            db.add(TradeRecord(id=i,symbol=sample["symbol"],status="CLOSED",data=sample))
        db.commit()
    client=TestClient(main.app)
    arguments={"anchor":"2026-01-05"}
    screen=client.get("/api/reports/weekly",params=arguments).json()
    report=client.get("/api/export",params={"period":"weekly","metric":"report",**arguments}).json()
    assert screen==report and report["sample_count"]==1
    html=client.get("/api/export",params={"metric":"report","format":"html","period":"weekly",**arguments})
    assert html.status_code==200 and "本期有 1 笔" in html.text


def test_cash_unitization_is_persisted_with_evidence(case):
    client, *_=case
    request={"request_key":"share-evidence","amount":"10000","reason":"入金验收",
             "equity_before":"60000","valuation_source":"合成到账和前权益证明"}
    result=client.post("/api/account/cash-flows",json=request)
    assert result.status_code==200
    proof=result.json()["unitization"]
    assert D(proof["nav_before"])==D(proof["nav_after"])==1 and D(proof["shares_after"])==70000
    stored=client.get("/api/account/cash-flows").json()["items"][-1]
    assert stored["detail"]["unitization"]==proof
    assert client.post("/api/account/cash-flows",json=request).json()["unitization"]==proof
