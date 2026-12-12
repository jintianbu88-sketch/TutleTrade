"""Database operations called from the deployment launcher after installing dependencies."""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app import planning_store as store
from app.lifecycle_db import BookEvent, Execution
from app.planning_db import Account, CashEntry, RiskProfile
from app.reconciliation import reconcile
from app.research.scope import ResearchScope
from app.research import service, core
from app.validation_db import AccountMode
from app.version import APPLICATION_VERSION, STRATEGY_VERSION

BACKEND = Path(__file__).resolve().parents[1]


def migrate(path, kind=None):
    if not path.exists():
        path.touch(mode=0o600)
    if kind is not None:
        os.environ["TUTLE_RESEARCH_KIND"] = kind
    engine=create_engine("sqlite:///"+str(path))
    config=Config(str(BACKEND/"alembic.ini"))
    with engine.connect() as connection:
        config.attributes["connection"]=connection
        command.upgrade(config,"head")
    with store.write(engine,store.now_utc) as (db,_):
        selected=db.get(ResearchScope,1)
        if kind and selected.kind!=kind:
            raise ValueError("现有账户类别与请求不同；请选择独立数据目录")
    engine.dispose()


def verify_opening(path, amount, reference):
    value=Decimal(amount)
    if not value.is_finite() or value<=0 or value!=value.quantize(Decimal(".01")) or not reference.strip():
        raise ValueError("余额应为正数（精确到分），并提供核对依据")
    engine=create_engine("sqlite:///"+str(path))
    with store.write(engine,store.now_utc) as (db, now):
        mode=db.get(AccountMode,1)
        if mode is None or mode.mode!="LIVE":
            raise ValueError("只能在单独的 LIVE 数据库核对初始余额")
        booked = db.scalar(select(func.count()).select_from(Execution).where(Execution.status == "BOOKED"))
        if (db.scalar(select(func.count()).select_from(CashEntry)) or booked
                or db.scalar(select(func.count()).select_from(BookEvent))):
            raise ValueError("已有账本记录，请走正常对账和调整流程")
        account=db.get(Account,1)
        for field in ("cash","equity","peak"):
            setattr(account,field,str(value))
        account.complete = not db.scalar(select(func.count()).select_from(Execution))
        db.add(CashEntry(account_id=1,kind="VERIFIED_LIVE_OPENING",amount=str(value),created_at=now.isoformat()))
        store.audit(db,"VERIFY_LIVE_OPENING","account",1,{"amount":str(value),"reference":reference},now)
    engine.dispose()


def archive(path, output, goal, conclusion):
    engine=create_engine("sqlite:///"+str(path))
    with Session(engine) as db:
        data=service.read(db)
        if data is None:
            raise ValueError("缺少账户研究模式")
        accepted,rs,reasons=core.subset(data.trades)
        entries=list(db.scalars(select(CashEntry).order_by(CashEntry.id)))
        profiles=[store.fields(p,"id","previous_id","created_at","reason") for p in
                  db.scalars(select(RiskProfile).order_by(RiskProfile.id))]
        payload=store.wire({"application":APPLICATION_VERSION,"strategy_version":STRATEGY_VERSION,
                            "started_at":entries[0].created_at if entries else None,"goal":goal,"conclusion":conclusion,
                            "account_kind":data.kind,"initial_funds":str(data.opening) if data.opening is not None else None,
                            "money_sample_count":len(accepted),"r_sample_count":len(rs),"exclusions":dict(reasons),
                            "data_revision":data.revision,"as_of":data.as_of,"risk_history":profiles,
                            "notes":"阶段结论由用户记录；保留周报和月报；不据此自动调整仓位"})
    with output.open("x") as handle:
        json.dump(payload,handle,ensure_ascii=False,indent=2)
    engine.dispose()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("task",choices=["migrate","reconcile","verify-opening","archive"])
    parser.add_argument("database",type=Path)
    parser.add_argument("--kind",choices=["simulation","real","test","backtest"])
    parser.add_argument("--opening")
    parser.add_argument("--reference")
    parser.add_argument("--output",type=Path)
    parser.add_argument("--goal")
    parser.add_argument("--conclusion",default="")
    args=parser.parse_args()
    if args.task=="migrate":
        migrate(args.database,args.kind)
    elif args.task=="reconcile":
        print(json.dumps(reconcile(create_engine("sqlite:///"+str(args.database))),ensure_ascii=False))
    elif args.task=="verify-opening":
        verify_opening(args.database,args.opening or "",args.reference or "")
    else:
        archive(args.database,args.output,args.goal,args.conclusion)


if __name__=="__main__":
    main()
