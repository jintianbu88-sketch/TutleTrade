"""Write a new standalone TEST account from the deterministic Phase 05 fixture."""
import argparse
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from app import planning_store as store
from app.lifecycle_store import record
from app.lifecycle_types import Fill
from app.research.scope import ResearchScope
from app.validation_db import AccountMode

BACKEND=Path(__file__).resolve().parents[1]
FIXTURE=json.loads((BACKEND/"tests/fixtures/phase05.json").read_text())


def make_data(name):
    if name!="statistics":
        return FIXTURE[name]
    data=FIXTURE[name]
    start=date(2024,1,2)
    days=[start+timedelta(days=i) for i in range(120) if (start+timedelta(days=i)).weekday()<5]
    fills=[]
    for k in range(data["wins"]+data["losses"]):
        fills.extend([[days[2*k].isoformat(),"BUY",200,"20"],
                      [days[2*k+1].isoformat(),"SELL",200,"24.8" if k<data["wins"] else "18.5"]])
    return {"initial_n":"0.75","initial_stop":"18.5","fills":fills}


def initialize(target:Path, case:str):
    target=target.absolute()
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent,prefix=".tutle-test-") as scratch:
        source=Path(scratch)/"test.sqlite"
        source.touch(mode=0o600)
        engine=create_engine(f"sqlite:///{source}")
        config=Config(str(BACKEND/"alembic.ini"))
        with engine.connect() as conn:
            config.attributes["connection"]=conn
            command.upgrade(config,"head")
        dataset=make_data(case)
        calendar={line[0] for line in dataset["fills"]}
        now=datetime(2024,6,1,12,tzinfo=UTC)
        with store.write(engine,lambda:now) as (db,_):
            db.get(ResearchScope,1).kind="test"
            mode=db.get(AccountMode,1)
            mode.mode,mode.label="TEST","确定性测试夹具 "+case
            profile=store.profile_row(db)
            profile.parameters={**profile.parameters,"fees":{key:"0" for key in profile.parameters["fees"]}}
            for i,(day,side,qty,price) in enumerate(dataset["fills"]):
                payload=Fill(request_key=f"phase05:{case}:{i}",instrument_id=FIXTURE["symbol"],side=side,quantity=qty,price=price,
                             execution_reason="合成确定性验收",execution_time=datetime.fromisoformat(day+"T01:30:00+00:00")+timedelta(seconds=i),
                             source=FIXTURE["source"],manual_initial_stop=Decimal(dataset["initial_stop"]),
                             manual_n=Decimal(dataset["initial_n"]))
                result=record(db,payload,now,calendar)
                if result["status"]!="BOOKED":
                    raise RuntimeError(result.get("reconciliation_reason","fixture failed"))
        engine.dispose()
        os.link(source,target)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",type=Path)
    parser.add_argument("--case",choices=["trend","stop","gap","statistics"],default="trend")
    args=parser.parse_args()
    initialize(args.target,args.case)
    print("Initialized isolated TEST database",args.target.name,args.case)


if __name__=="__main__":
    main()
