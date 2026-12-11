"""Run local Phase 05 timings against a disposable, explicitly synthetic database."""
from datetime import timedelta
from decimal import Decimal
import json
from pathlib import Path
import resource
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import main, planning_store
from app.book import Book
from app.lifecycle_db import BookEvent, DailySnapshot, Execution
from app.lifecycle_store import sync
from app.planning_db import Instrument, WatchItem
from app.research.sampling import simulate
from app.research.scope import ResearchScope
from app.validation_db import AccountMode
from tests.planning_fixture import NOW, DAY, Synthetic, market_dependency

D=Decimal


def measured(call,n=15):
    times=[]
    for _ in range(n):
        start=perf_counter()
        result=call()
        times.append((perf_counter()-start)*1000)
        if hasattr(result,"raise_for_status"):
            result.raise_for_status()
    return {"count":n,"median_ms":round(median(times),2),"p95_ms":round(quantiles(times,n=20,method="inclusive")[-1],2)}


def seed(engine):
    code=[f"600{i:03d}" for i in range(100,200)]
    sessions=[DAY-timedelta(days=i) for i in range(1100,0,-1) if (DAY-timedelta(days=i)).weekday()<5]
    benchmark=Book(D(60000))
    next_event=1
    with planning_store.write(engine,lambda:NOW) as (db,now):
        db.get(ResearchScope,1).kind="test"
        row=db.get(AccountMode,1)
        row.mode,row.label="TEST","合成性能基准"
        config=planning_store.profile_row(db)
        config.parameters={**config.parameters,"fees":{k:"0" for k in config.parameters["fees"]}}
        for i,symbol in enumerate(code):
            db.add(Instrument(symbol=symbol,name=f"合成证券{i:03d}",exchange="SH",board="MAIN",
                              industry=f"合成行业{i%10}",status="TRADING",actions_clear=True,
                              verified_day=DAY.isoformat(),source="synthetic-test"))
            db.add(WatchItem(symbol=symbol,note="",reason="性能验收",entry_condition="",tags=[],created_at=NOW.isoformat()))

        def entry(symbol,day,side,price,seq):
            nonlocal next_event
            fact={"instrument_id":symbol,"side":side,"quantity":200,"price":str(price),"account_id":1,
                  "execution_time":day.isoformat()+f"T01:30:{seq:02d}.000000+00:00","execution_reason":"合成性能",
                  "commission":"0","stamp_duty":"0","transfer_fee":"0","other_fees":"0","source":"synthetic-test",
                  "request_key":f"perf:{next_event}"}
            data={"fact":fact,"execution_id":next_event,"trade_date":day.isoformat(),"calendar_confirmed":True,
                  "sellable_on":None,"plan":{"profile_id":config.id,"profile":config.parameters,"stop":"18.8","n":"0.6",
                  "strategy_version":"turtle/v1","entry_reference":{"industry":"合成行业"}}}
            result=benchmark.apply(next_event,"EXECUTION",data)
            db.add(BookEvent(id=next_event,key=f"perf:{next_event}",kind="EXECUTION",data=data,recorded_at=fact["execution_time"]))
            db.add(Execution(id=next_event,account_id=1,symbol=symbol,source="synthetic-test",request_key=f"perf:{next_event}",
                             status="BOOKED",trade_id=result["trade_id"],root_event=next_event,fact=fact,
                             result=planning_store.wire(result),recorded_at=fact["execution_time"]))
            next_event+=1

        prior=None
        for index,day in enumerate(sessions):
            if index in range(0,500,2):
                for j in range(2):
                    entry(code[j],day,"BUY",20,j)
            elif index in range(1,500,2):
                for j in range(2):
                    entry(code[j],day,"SELL",21,j)
            if index==len(sessions)-1:
                for j,symbol in enumerate(code[2:22]):
                    entry(symbol,day,"BUY",20,j)
            active={str(t.id):{"quantity":t.quantity,"market_value":str(D(20)*t.quantity),"market_source":"synthetic-test"}
                    for t in benchmark.active.values()}
            valuation=sum((D(p["market_value"]) for p in active.values()),D(0))
            db.add(DailySnapshot(day=day.isoformat(),complete=True,updated_at=NOW.isoformat(),
                                 data={"cash":str(benchmark.cash),"equity":str(benchmark.cash+valuation),
                                       "previous_session":prior,"positions":active,"receivables":"0","status":"COMPLETE"}))
            prior=day.isoformat()
        db.flush()
        marks={symbol:{"close":"20","provider":"synthetic-test","day":prior} for symbol in benchmark.active}
        sync(db,benchmark,now,marks=marks,calendar={d.isoformat() for d in sessions}|{DAY.isoformat()},valuation_complete=True)
    return {"watchlist":len(code),"open_positions":len(benchmark.active),"executions":next_event-1,
            "closed_trades":len(benchmark.trades)-len(benchmark.active),"daily_snapshots":len(sessions)}


def run():
    with TemporaryDirectory(prefix="tutle-phase05-bench-") as path:
        db=Path(path)/"benchmark.sqlite"
        engine=create_engine(f"sqlite:///{db}")
        config=Config("alembic.ini")
        with engine.connect() as conn:
            config.attributes["connection"]=conn
            command.upgrade(config,"head")
        counts=seed(engine)
        original=main.engine
        clock=planning_store.now_utc
        main.engine=engine
        planning_store.now_utc=lambda:NOW
        market=Synthetic()
        dependency=market_dependency(engine,market,lambda:NOW)
        main.app.dependency_overrides[main.market_service]=dependency
        main.app.dependency_overrides[main.lifecycle_market_service]=dependency
        try:
            begin=perf_counter()
            with TestClient(main.app) as client:
                client.get("/api/health").raise_for_status()
                timing={"application_start_to_health_ms":round((perf_counter()-begin)*1000,2)}
                bar_uri="/api/market/600100/bars"
                client.get(bar_uri).raise_for_status()
                endpoints={"cached_market":lambda:client.get(bar_uri),
                           "search":lambda:client.get("/api/instruments/search?q=600100"),
                           "positions":lambda:client.get("/api/positions"),
                           "statistics":lambda:client.get("/api/statistics/summary"),
                           "calculate":lambda:client.post("/api/plans/calculate",json={"symbol":"600150","entry":"20"}),
                           "daily_sync":lambda:client.post("/api/jobs/daily-sync?day=2026-12-10"),
                           "bootstrap":lambda:client.post("/api/research/bootstrap",json={"iterations":1000,"seed":42}),
                           "monte_carlo_kernel":lambda:simulate([1.2,-1]*250,initial=60000,trades=100,risk=.005,
                                                               paths=1000,seed=42,mode="iid",block=5,threshold=.1)}
                for name,call in endpoints.items():
                    timing[name]=measured(call,5 if name in {"daily_sync","bootstrap","monte_carlo_kernel"} else 15)
            return {"dataset":counts,"timing":timing,"sqlite_bytes":db.stat().st_size,
                    "process_peak_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    "network":"synthetic cached and in-process HTTP; no external latency"}
        finally:
            main.app.dependency_overrides.clear()
            main.engine=original
            planning_store.now_utc=clock
            engine.dispose()


if __name__=="__main__":
    print(json.dumps(run(),indent=2))
