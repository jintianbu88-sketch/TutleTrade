from datetime import UTC, date, datetime, timedelta
import os
import platform
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from . import account_scope as scope
from . import backup, planning_store as store, replay
from .book import BookError
from .config import settings
from .db import MarketCache
from .lifecycle_api import run_daily
from .local_backup import auto_after_snapshot, managed_root
from .lifecycle_db import DailySnapshot, RiskEvent
from .market import MAIN_BOARD, SHANGHAI, Adjustment, MarketError
from .planning_db import WatchItem
from .planning_types import StrictModel
from .reconciliation import reconcile
from .validation_db import BackupRecord, JobRun, ReplaySession


class CreatePaper(StrictModel):
    label: str = Field(min_length=1,max_length=60)


class ReplayCommand(StrictModel):
    revision: int = Field(ge=1)
    action: str


def replay_database(default):
    base=scope.database_path(default)
    path=base.with_name(base.name+".replays.sqlite")
    if path.is_symlink():
        raise ValueError("回放数据库路径无效")
    engine=scope.file_engine(str(path))
    with engine.begin() as conn:
        conn.execute(CreateTable(ReplaySession.__table__,if_not_exists=True))
    return engine


def logged_daily(engine, market, day=None):
    now=store.now_utc()
    selected=(day or now.astimezone(SHANGHAI).date()).isoformat()
    with Session(engine) as db:
        item=JobRun(day=selected,status="RUNNING",started_at=now.isoformat(),details={})
        db.add(item)
        db.flush()
        identity=item.id
        db.commit()
    try:
        report=run_daily(engine,market,day)
        root_path = managed_root()
        if root_path and report["complete"]:
            auto_after_snapshot(root_path, scope.database_path(engine), report["day"])
    except Exception as exc:
        with Session(engine) as db:
            item=db.get(JobRun,identity)
            item.status,item.completed_at,item.details="FAILED",store.now_utc().isoformat(),{"error_type":type(exc).__name__}
            db.commit()
        raise
    with Session(engine) as db:
        item=db.get(JobRun,identity)
        item.status,item.completed_at=report["status"],store.now_utc().isoformat()
        item.details={"complete":report["complete"],"status":report["status"]}
        db.commit()
    return report


def router(get_default,get_engine,get_market):
    api=APIRouter(prefix="/api")

    @api.get("/accounts")
    def accounts():
        return scope.list_accounts(get_default())

    @api.post("/accounts/paper",status_code=201)
    def create_paper(body:CreatePaper):
        return scope.create_paper(get_default(),body.label)

    @api.get("/diagnostics")
    def diagnostics():
        engine=get_engine()
        with Session(engine) as db:
            revision=db.scalar(text("SELECT version_num FROM alembic_version"))
            status=db.scalar(select(JobRun).order_by(JobRun.id.desc()).limit(1))
            job={"day":status.day,"status":status.status,"started_at":status.started_at,
                 "completed_at":status.completed_at,"details":status.details} if status else None
            last=db.scalar(select(DailySnapshot).order_by(DailySnapshot.day.desc()).limit(1))
            provider=settings().market_provider
            provider_cache=MarketCache.key.startswith(f'["{provider}",')
            cache=db.scalar(select(func.max(MarketCache.fetched_at)).where(provider_cache))
            latest_quote=db.scalar(select(func.max(func.json_extract(MarketCache.payload,"$.bars[#-1].day"))).where(provider_cache))
            last_backup=db.scalar(select(func.max(BackupRecord.created_at)))
            unresolved=db.scalar(select(func.count()).select_from(RiskEvent).where(RiskEvent.acknowledged_at.is_(None)))
        account=scope.account_info(engine,"selected")
        production = managed_root()
        if production:
            manifests = list((production/"backups").glob("*/*/manifest.json"))
            if manifests:
                managed_date = datetime.fromtimestamp(max(p.stat().st_mtime for p in manifests), tz=UTC).isoformat()
                last_backup = max(last_backup or "", managed_date)
        proof=reconcile(engine,include_history=False)
        return store.wire({"app_version":backup.APPLICATION_VERSION,"db_version":revision,
                           "git_commit":os.environ.get("TUTLE_GIT_COMMIT"),
                           "platform":platform.system(),"system_version":platform.mac_ver()[0] or platform.release(),
                           "architecture":platform.machine(),"python":platform.python_version(),
                           "node":os.environ.get("TUTLE_NODE_VERSION"),"listen":os.environ.get("TUTLE_LISTEN"),
                           "data_directory":str(production/"data") if production else None,
                           "mode":account["mode"] if account else None,"provider":settings().market_provider,
                           "provider_status":"CACHE_PRESENT" if cache else "UNVERIFIED",
                           "last_cache_refresh":cache,"latest_quote_day":latest_quote,"last_snapshot":last.day if last else None,
                           "data_complete":last.complete if last else None,"daily_job":job,"unresolved_risk_events":unresolved,
                           "last_backup":last_backup,"reconciliation":{"status":proof["status"],"differences":proof["differences"]}})

    @api.get("/diagnostics/export")
    def export_diagnostics():
        details=diagnostics()
        details.pop("data_directory",None)
        return JSONResponse(details,headers={"Content-Disposition":"attachment; filename=tutle-diagnostics.json"})

    @api.get("/diagnostics/reconciliation")
    def reconciliation():
        return reconcile(get_engine())

    @api.get("/diagnostics/jobs")
    def jobs():
        with Session(get_engine()) as db:
            return [store.fields(row,"id","day","status","started_at","completed_at","details")
                    for row in db.scalars(select(JobRun).order_by(JobRun.id.desc()).limit(100))]

    @api.get("/diagnostics/backups")
    def backups():
        with Session(get_engine()) as db:
            return [store.fields(row,"id","created_at","digest","revision")
                    for row in db.scalars(select(BackupRecord).order_by(BackupRecord.created_at.desc()))]

    @api.post("/diagnostics/backups",status_code=201)
    def backup_create():
        return backup.make_backup(get_engine())

    @api.post("/diagnostics/backups/{identity}/restore")
    def backup_restore(identity:str):
        try:
            return backup.restore_backup(get_engine(),identity)
        except (FileNotFoundError,FileExistsError,ValueError) as exc:
            raise HTTPException(409,str(exc) if not isinstance(exc,FileExistsError) else "恢复文件已存在") from exc

    def get_replay(db,identity):
        row=db.get(ReplaySession,identity)
        if row is None:
            raise HTTPException(404,"回放不存在")
        return row

    @api.post("/replays",status_code=201)
    def replay_create(body:replay.CreateReplay, market=Depends(get_market)):
        if body.start>=body.end or (body.end-body.start).days>366:
            raise HTTPException(422,"回放需选择最多366自然日的区间")
        now=market.clock().astimezone(SHANGHAI) if market else None
        if now is None or body.end>now.date() or body.end==now.date() and now.hour<15:
            raise HTTPException(409,"行情源不可用或区间包含未完成交易日")
        symbols=list(dict.fromkeys(body.symbols))
        if body.from_watchlist:
            with Session(get_engine()) as db:
                symbols=list(dict.fromkeys(symbols+list(db.scalars(select(WatchItem.symbol)))))
        if not symbols or len(symbols)>20 or any(not MAIN_BOARD.fullmatch(symbol) for symbol in symbols):
            raise HTTPException(422,"请选择1至20只沪深普通主板代码")
        start=body.start-timedelta(days=510)
        try:
            calendar=market.calendar()
            sessions=[day.isoformat() for day in calendar.dates if body.start<=day<=body.end]
            if len(sessions)<2:
                raise MarketError("日历覆盖不足")
            bars={}
            for symbol in symbols:
                snapshot=market.daily_bars(symbol,start,body.end,Adjustment.RAW)
                bars[symbol]=snapshot.model_dump(mode="json")["bars"]
        except (MarketError,ValueError) as exc:
            raise HTTPException(502,"无法载入真实回放日历及不复权历史日线") from exc
        identity=uuid4().hex
        with Session(replay_database(get_default())) as db:
            row=ReplaySession(id=identity,account_id=uuid4().hex,mode="REPLAY",status="RUNNING",revision=1,cursor=0,
                              data={"sessions":sessions,"bars":bars,"provider":market.provider.name,
                                    "config":body.config.model_dump(mode="json")},
                              state=replay.initial_state(),created_at=store.now_utc().isoformat())
            db.add(row)
            value=replay.view(row)
            db.commit()
            return value

    @api.get("/replays")
    def replay_list():
        with Session(replay_database(get_default())) as db:
            return [replay.view(row) for row in db.scalars(select(ReplaySession).order_by(ReplaySession.created_at.desc()))]

    @api.get("/replays/{identity}")
    def replay_read(identity:str):
        with Session(replay_database(get_default())) as db:
            return replay.view(get_replay(db,identity))

    @api.get("/replays/{identity}/bars/{symbol}")
    def replay_bars(identity:str,symbol:str, end:date|None=None):
        with Session(replay_database(get_default())) as db:
            row=get_replay(db,identity)
            clock=replay.get_clock(row)
            if symbol not in row.data["bars"]:
                raise HTTPException(404,"证券不在回放清单内")
            if end and end.isoformat()>clock.day:
                raise HTTPException(409,"不能请求回放时钟之后的行情")
            items=clock.visible(row.data["bars"][symbol])
            if end:
                items=[bar for bar in items if bar["day"]<=end.isoformat()]
            return store.wire({"day":clock.day,"bars":items,"atr20":replay.series_n(items),"adjustment":"raw",
                               "provider":row.data["provider"],"limitations":replay.LIMITATIONS})

    @api.get("/replays/{identity}/export")
    def replay_export(identity:str):
        return JSONResponse(replay_read(identity),headers={"Content-Disposition":"attachment; filename=tutle-replay.json"})

    @api.post("/replays/{identity}/orders")
    def replay_order(identity:str,body:replay.ReplayOrder):
        with Session(replay_database(get_default())) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            row=get_replay(db,identity)
            previous=next((order for order in row.state["orders"] if order["request_key"]==body.request_key),None)
            if previous is not None:
                if any(previous[key]!=value for key,value in body.model_dump(mode="json").items()):
                    raise HTTPException(409,"订单幂等键已用于其他内容")
                return previous
            if row.status!="RUNNING":
                raise HTTPException(409,"回放已暂停或结束")
            try:
                order=replay.candidate(row,body)
            except BookError as exc:
                raise HTTPException(409,str(exc)) from exc
            row.state={**row.state,"orders":[*row.state["orders"],order]}
            row.revision+=1
            db.commit()
            return order

    @api.post("/replays/{identity}/orders/{order_id}/cancel")
    def replay_cancel(identity:str,order_id:int):
        with Session(replay_database(get_default())) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            row=get_replay(db,identity)
            orders=[dict(order) for order in row.state["orders"]]
            order=next((value for value in orders if value["id"]==order_id),None)
            if not order or order["status"] not in {"QUEUED","CANCELLED"}:
                raise HTTPException(409,"订单不能取消")
            if order["status"]=="QUEUED":
                order["status"]="CANCELLED"
                row.state={**row.state,"orders":orders}
                row.revision+=1
                db.commit()
            return order

    @api.post("/replays/{identity}/control")
    def replay_control(identity:str,body:ReplayCommand):
        with Session(replay_database(get_default())) as db:
            db.execute(text("BEGIN IMMEDIATE"))
            row=get_replay(db,identity)
            if row.revision!=body.revision:
                raise HTTPException(409,"进度已变更，请刷新")
            try:
                match body.action:
                    case "step": replay.advance(row)
                    case "pause" if row.status=="RUNNING": row.status="PAUSED"
                    case "resume" if row.status=="PAUSED": row.status="RUNNING"
                    case "reset" if row.status!="RUNNING":
                        row.cursor,row.state,row.status=0,replay.initial_state(),"PAUSED"
                    case _: raise BookError("当前状态不允许该操作")
            except BookError as exc:
                raise HTTPException(409,str(exc)) from exc
            row.revision+=1
            response=replay.view(row)
            db.commit()
            return response

    return api
