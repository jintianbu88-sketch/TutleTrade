"""All Phase 05 financial validations use explicitly isolated synthetic databases."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import main, planning_store
from app.account_scope import classify_fill
from app.backup import make_backup, restore_backup, root
from app.lifecycle_db import Execution, TradeRecord
from app.lifecycle_types import Fill
from app.planning_db import Account
from app.reconciliation import reconcile
from app.research import core, service
from app.research.scope import ResearchScope
from app.validation_db import AccountMode
from scripts.init_phase05_fixture import FIXTURE, initialize
from tests.planning_fixture import DAY, NOW, market_dependency
from tests.test_lifecycle import case, fill_payload, filled

D=Decimal


@pytest.mark.parametrize("scenario",["trend","stop","gap","statistics"])
def test_canonical_real_ledger_fixtures(tmp_path,scenario):
    database=tmp_path/(scenario+".sqlite")
    initialize(database,scenario)
    engine=create_engine(f"sqlite:///{database}")
    with Session(engine) as db:
        assert db.get(AccountMode,1).mode=="TEST"
        trades=list(db.scalars(select(TradeRecord)))
        expected=FIXTURE[scenario]["expected"]
        if scenario=="statistics":
            observations=service.read(db)
            usable,rs,_=core.subset(observations.trades)
            stats=core.summary(usable,rs)
            assert stats["completed"]==30
            assert stats["net_pnl"]==D(expected["pnl"])
            assert stats["mean_r"]==D(expected["expectancy"])
            assert stats["win_rate"].quantize(D(".00000001"))==D(expected["win_rate"])
            assert stats["amount_pf"]["value"].quantize(D(".00000001"))==D(expected["pf"])
        else:
            assert len(trades)==1
            trade=trades[0].data
            assert D(trade["net_pnl"])==D(expected["pnl"])
            assert D(trade["r_multiple"]).quantize(D(".00000001"))==D(expected["r"])
            if scenario=="trend":
                assert D(db.get(Account,1).cash)==D(expected["cash"])
                assert D(trade["buy_amount"])==D(expected["buy"]) and D(trade["sell_amount"])==D(expected["sell"])
                assert trade["quantity"]==expected["quantity"] and D(trade["frozen_r0"])==D(expected["r0"])
                assert [D(x["new_stop"]) for x in trade["stops"]]==list(map(D,expected["stops"]))
            else:
                assert D(trade["max_stop_penetration"])==D(expected["penetration"])
    assert reconcile(engine)["status"]=="PASS"
    with pytest.raises(FileExistsError):
        initialize(database,scenario)
    engine.dispose()


def test_reconciliation_identifies_projection_corruption_and_preserves_facts(tmp_path):
    path=tmp_path/"check.sqlite"
    initialize(path,"trend")
    engine=create_engine(f"sqlite:///{path}")
    with Session(engine) as db:
        db.get(Account,1).cash="62841"
        db.commit()
    report=reconcile(engine)
    assert report["status"]=="FAIL" and any(x["check"]=="现金流水守恒" and x["status"]=="FAIL" for x in report["checks"])
    with Session(engine) as db:
        assert db.get(Account,1).cash=="62841" and len(list(db.scalars(select(Execution))))==5


def test_backup_manifest_restore_and_stats(tmp_path):
    path=tmp_path/"account.sqlite"
    initialize(path,"trend")
    engine=create_engine(f"sqlite:///{path}")
    manifest=make_backup(engine)
    assert manifest["account_mode"]=="TEST" and manifest["database_revision"]=="0005"
    assert len(manifest["sha256"])==64 and manifest["risk_profile_versions"]
    result=restore_backup(engine,manifest["id"])
    restored=create_engine(f"sqlite:///{root(engine)/result['file']}")
    with Session(engine) as original,Session(restored) as clone:
        baseline=service.read(original)
        restored_data=service.read(clone)
        assert baseline.revision==restored_data.revision
        assert D(original.get(Account,1).cash)==D(clone.get(Account,1).cash)==62840
    assert reconcile(restored)["status"]=="PASS" and not result["activated"]
    with pytest.raises(FileExistsError):
        restore_backup(engine,manifest["id"])
    location=root(engine)/manifest["id"]/"account.sqlite"
    with location.open("ab") as f:
        f.write(b"synthetic corruption")
    with pytest.raises(ValueError,match="校验值"):
        restore_backup(engine,manifest["id"])


def test_paper_account_scope_and_live_fill_boundary(case):
    client,engine,_,_,_=case
    with planning_store.write(engine,lambda:NOW) as (db,_):
        db.add(AccountMode(account_id=1,mode="LIVE",label="synthetic LIVE boundary test"))
    profile=client.post("/api/accounts/paper",json={"label":"隔离验收"})
    assert profile.status_code==201,profile.text
    paper=profile.json()["id"]
    h={"X-Tutle-Account":paper}
    assert client.get("/api/account/summary",headers=h).json()["cash"]=="60000"
    supplied=fill_payload("shared")
    rejected=client.post("/api/executions",json=supplied)
    assert rejected.status_code==409
    recorded=client.post("/api/executions",json=supplied,headers=h)
    assert recorded.status_code==201 and recorded.json()["source"].startswith("paper:"),recorded.text
    assert client.get("/api/executions").json()==[]
    assert len(client.get("/api/executions",headers=h).json())==1
    assert client.get("/api/research/dataset",params={"account_kind":"real"},headers=h).status_code==404
    assert client.get("/api/account/summary",headers={"X-Tutle-Account":"../account"}).status_code==404
    assert client.get("/api/positions",headers=h).json()[0]["symbol"]=="600519"


def create_replay(client, **options):
    response=client.post("/api/replays",json={"start":"2026-12-07","end":"2026-12-10","symbols":["600519"],
        "config":{"allow_main_board_assumption":True,"slippage":"0","commission":"0","minimum_commission":"0","stamp":"0","transfer":"0",
                  "participation":"0.0002"}|options})
    assert response.status_code==201,response.text
    return response.json()


def control(client,row,action):
    response=client.post(f"/api/replays/{row['id']}/control",json={"revision":row["revision"],"action":action})
    assert response.status_code==200,response.text
    return response.json()


def submit(client,row,**options):
    return client.post(f"/api/replays/{row['id']}/orders",json={"symbol":"600519","side":"BUY","type":"MARKET",
              "quantity":200,"request_key":"buy"}|options)


def test_replay_clock_order_tplus_and_isolation(case):
    client,_,_,_,_=case
    row=create_replay(client)
    base=f"/api/replays/{row['id']}"
    assert row["mode"]=="REPLAY" and row["day"]=="2026-12-07"
    at_start=client.get(base+"/bars/600519").json()
    assert max(x["day"] for x in at_start["bars"])==row["day"]
    assert D(at_start["atr20"])==D(".6")
    assert client.get(base+"/bars/600519",params={"end":"2026-12-08"}).status_code==409
    assert client.get("/api/market/bars",params={"symbol":"600519","start":"2026-12-07","end":"2026-12-10"},
                      headers={"X-Tutle-Account":row["account_id"]}).status_code==404
    assert submit(client,row).status_code==200
    assert submit(client,row).json()["id"]==1
    assert submit(client,row,quantity=100).status_code==409
    row=client.get(base).json()
    row=control(client,row,"step")
    assert row["orders"][0]["status"]=="PARTIAL_EXPIRED"
    assert D(row["cash"])==58008 and row["positions"][0]["sellable"]==0
    assert submit(client,row,side="SELL",quantity=100,request_key="sell").status_code==200
    row=control(client,client.get(base).json(),"step")
    assert row["positions"]==[] and D(row["closed"][0]["net_pnl"])==0
    row=control(client,row,"pause")
    assert client.post(base+"/control",json={"revision":row["revision"],"action":"step"}).status_code==409
    reset=control(client,row,"reset")
    assert reset["day"]=="2026-12-07" and reset["fills"]==[]
    assert client.get("/api/executions").json()==[] and client.get("/api/account/summary").json()["cash"]=="60000"


@pytest.mark.parametrize(("assume","limit","expected"),[(True,"19.90","EXPIRED"),(False,"20.50","EXPIRED")])
def test_replay_no_low_touch_or_unverified_assumption(case,assume,limit,expected):
    client,*_=case
    row=create_replay(client,allow_main_board_assumption=assume)
    assert submit(client,row,type="LIMIT",limit=limit).status_code==200
    row=control(client,client.get(f"/api/replays/{row['id']}").json(),"step")
    assert row["orders"][0]["status"]==expected and not row["fills"]


def test_job_failure_attempt_persists(case):
    client,_,_,_,_=case
    result=client.post("/api/jobs/daily-sync")
    assert result.status_code==409
    report=client.get("/api/diagnostics/jobs").json()
    assert report[0]["status"]=="FAILED" and report[0]["completed_at"]


@pytest.mark.parametrize("count",[10,20,30])
def test_stress_losing_streaks_and_drawdown_caps(count):
    from app.research.sampling import simulate
    values=[-1.0]*count
    result=simulate(values,initial=60000,trades=count,risk=.01,paths=4,seed=42,mode="shuffle",block=2,threshold=.10)
    loss=1-.99**count
    assert result["max_drawdown"]["0.5"]==pytest.approx(loss)
    assert result["loss_streak"]=={count:4}
    assert result["threshold_frequency"]==(1 if count>=20 else 0)


@pytest.mark.parametrize("r",[-2,-3,-8])
def test_tail_losses_not_clamped(r):
    assert core.bin_index(D(r))==(1 if r==-2 else 0)


def test_pause_threshold_blocks_risk_but_accepts_reported_trade_and_exit(case):
    from tests.test_lifecycle import later
    from tests.test_planning import draft

    client,engine,_,now,_=case
    plan=draft(client)["id"]
    with planning_store.write(engine,lambda:now[0]) as (db,_):
        db.get(Account,1).peak="64000"
    warning=client.post("/api/plans/calculate",json={"symbol":"600900","entry":"20"}).json()
    assert any(c["name"]=="账户回撤限制" and c["status"]=="WARNING" for c in warning["checks"])
    with planning_store.write(engine,lambda:now[0]) as (db,_):
        db.get(Account,1).peak="68000"
    assert client.post(f"/api/plans/{plan}/validate").status_code==409
    buy=filled(client,"actual-despite-pause",price="20")
    add=client.post(f"/api/positions/{buy['trade_id']}/add-plan",json={})
    assert add.status_code==409 and "回撤" in add.json()["detail"]
    when=later(case)
    end=filled(client,"exit-despite-pause",side="SELL",price="18",when=when)
    assert end["status"]=="BOOKED" and D(end["actual_stop_penetration"])==160
    assert reconcile(engine)["status"]=="PASS"
    assert client.get("/api/risk/events",params={"kind":"STOP_BREACHED"}).json()


def test_book_and_job_concurrent_writes_repeatably_converge(case):
    client,engine,_,now,_=case
    now[0]+=timedelta(hours=6)
    with ThreadPoolExecutor(2) as work:
        post=work.submit(client.post,"/api/executions",json=fill_payload("overlap"))
        sync=work.submit(client.post,"/api/jobs/daily-sync")
        assert post.result().json()["status"]=="BOOKED"
        assert sync.result().status_code==200
    synced=client.post("/api/jobs/daily-sync")
    assert synced.status_code==200 and synced.json()["complete"]
    assert len(client.get("/api/account/snapshots").json())==1
    assert len(client.get("/api/diagnostics/jobs").json())==2
    assert reconcile(engine)["status"]=="PASS"


def test_expiry_and_late_fill_cannot_reserve_twice(case):
    from tests.test_lifecycle import planned

    client,engine,_,now,_=case
    identity=planned(client)
    now[0]+=timedelta(hours=6)
    with ThreadPoolExecutor(2) as work:
        balance=work.submit(client.get,"/api/account/summary")
        receipt=work.submit(client.post,"/api/executions",json=fill_payload("late",plan_id=identity,quantity=100))
        assert D(balance.result().json()["reserved"])==0
        fill=receipt.result().json()
        assert fill["status"]=="BOOKED"
    resulting=client.get(f"/api/positions/{fill['trade_id']}").json()
    assert resulting["risk_frozen"] and resulting["quantity"]==100
    assert D(client.get("/api/account/summary").json()["reserved"])==0
    assert reconcile(engine)["differences"]==0


def test_internal_projected_risk_preserves_full_decimal_precision():
    from app.planning_types import Position

    precise="530.253333333333333333333334"
    row=Position.model_validate({"symbol":"600519","industry":"合成","capital":"4000","cost_risk":"0","open_risk":precise})
    assert str(row.open_risk)==precise


def test_joint_stop_moving_gap_suspension_and_two_limit_down_days(case):
    from app.planning_db import Instrument
    from app.risk import Bar

    client,engine,market,now,_=case
    identities=[]
    for symbol in ("600519","600036"):
        fill=filled(client,"suspension:"+symbol,symbol=symbol)
        identities.append(fill["trade_id"])
        result=client.post(f"/api/positions/{fill['trade_id']}/stop",json={"method":"MANUAL","price":"19.2","reason":"合成移动止损"})
        assert result.status_code==200,result.text
    holiday=DAY+timedelta(days=3)
    original=market.daily_bars
    market.daily_bars=lambda *args: [bar for bar in original(*args) if bar.day!=holiday]
    now[0]+=timedelta(days=3,hours=6)
    assert client.post("/api/jobs/daily-sync").json()["status"]=="PARTIAL"
    assert len(client.get("/api/risk/events",params={"kind":"MARKET_DATA_MISSING"}).json())==2
    for phase,price in ((1,"18"),(2,"16.2")):
        now[0]+=timedelta(days=1)
        day=holiday+timedelta(days=phase)
        market.overrides[day]=Bar(day,D(price),D(price),D(price),D(price),D(100))
        with planning_store.write(engine,lambda:now[0]) as (db,_):
            for symbol in ("600519","600036"):
                db.get(Instrument,symbol).verified_day=day.isoformat()
        assert client.post("/api/jobs/daily-sync").status_code==200
    events=client.get("/api/risk/events",params={"kind":"EXIT_EXECUTION_BLOCKED"}).json()
    assert len(events)==4 and all(event["detail"]["limit_down_locked"] for event in events)
    assert {row["id"] for row in client.get("/api/positions").json()}==set(identities)
    assert len(client.get("/api/executions").json())==2


def test_simultaneous_add_plans_share_industry_headroom(case):
    from tests.test_planning import profile

    client,_,_,_,_=case
    profile(client,industry_risk=D(".011"))
    ids=[filled(client,"bank:"+symbol,symbol=symbol)["trade_id"] for symbol in ("000001","600036")]
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda identity:client.post(f"/api/positions/{identity}/add-plan",json={}),ids))
    accepted=[row.json() for row in results if row.status_code==200 and row.json().get("plan_id")]
    assert len(accepted)==1,[r.text for r in results]
    risk=client.get("/api/risk/portfolio").json()
    assert D(risk["industry_risk"]["银行"])<=D(risk["industry_limit"])


def test_restore_open_position_daily_snapshot_and_audit_trail(tmp_path):
    from datetime import date, datetime, UTC
    from app.daily_book import synchronize
    from app.lifecycle_store import record
    from app.lifecycle_db import DailySnapshot, PositionLot
    from app.market import Adjustment, BarSnapshot
    from app.planning_db import Audit, RiskProfile
    from app.risk import Bar

    path=tmp_path/"full.sqlite"
    initialize(path,"trend")
    engine=create_engine(f"sqlite:///{path}")
    day=date(2024,1,4)
    now=datetime(2024,1,4,8,tzinfo=UTC)
    stream={"2024-01-02","2024-01-03",day.isoformat()}
    with planning_store.write(engine,lambda:now) as (db,_):
        fact=Fill.model_validate(fill_payload("restore-asset",price="20",when=now-timedelta(hours=4)))
        assert record(db,fact,now,stream)["status"]=="BOOKED"
        snap=BarSnapshot(provider="synthetic-test",symbol="600519",adjustment=Adjustment.RAW,as_of=now,
                         bars=[Bar(day,D(20),D(22),D(19),D(21),D(500000))])
        assert synchronize(db,day.isoformat(),now,stream,{"600519":snap})["complete"]
    manifest=make_backup(engine)
    result=restore_backup(engine,manifest["id"])
    restored=create_engine(f"sqlite:///{root(engine)/result['file']}")
    with Session(engine) as original,Session(restored) as clone:
        for model in (Account,Execution,TradeRecord,PositionLot,DailySnapshot,Audit,RiskProfile):
            from sqlalchemy import inspect
            def fingerprint(db):
                return [tuple(getattr(row,col.key) for col in inspect(model).columns) for row in db.scalars(select(model))]
            assert fingerprint(original)==fingerprint(clone)
        assert D(clone.get(Account,1).cash)==58840 and D(clone.get(Account,1).equity)==63040
    assert reconcile(restored)["differences"]==0


def test_profile_update_racing_confirmation_never_leaves_old_reservation(case):
    from tests.test_planning import draft, profile

    client,engine,_,_,_=case
    plan=draft(client)
    with ThreadPoolExecutor(2) as workers:
        validate=workers.submit(client.post,f"/api/plans/{plan['id']}/validate")
        change=workers.submit(profile,client,first_risk=D(".001"))
        assert validate.result().status_code in {200,409}
        new_id=change.result()["id"]
    saved=client.get(f"/api/plans/{plan['id']}").json()
    assert saved["status"]=="DRAFT"
    assert client.get("/api/risk/profiles").json()[0]["id"]==new_id
    assert D(client.get("/api/account/summary").json()["reserved"])==0
    assert reconcile(engine)["status"]=="PASS"


def test_statistics_reads_committed_revision_during_execution_correction(case):
    from tests.test_lifecycle import later

    client,engine,_,now,_=case
    with planning_store.write(engine,lambda:now[0]) as (db,_):
        db.add(ResearchScope(account_id=1,kind="test"))
    filled(client,"correction-buy")
    at=later(case)
    sell=filled(client,"correction-close",side="SELL",price="21",when=at)
    correction={"replacement":fill_payload("correction-replacement",side="SELL",price="22",when=at),"reason":"核对收据"}
    with ThreadPoolExecutor(2) as workers:
        read=workers.submit(client.get,"/api/statistics/summary")
        update=workers.submit(client.post,f"/api/executions/{sell['execution_id']}/correct",json=correction)
    assert update.result().json()["status"]=="BOOKED"
    observed=read.result().json()["data"]
    assert observed["completed"]==1 and D(observed["net_pnl"]) in {D(200),D(400)}
    assert D(client.get("/api/statistics/summary").json()["data"]["net_pnl"])==400
    assert reconcile(engine)["status"]=="PASS"
