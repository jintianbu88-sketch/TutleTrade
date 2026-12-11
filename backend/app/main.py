from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
import logging
import os
from pathlib import Path
from threading import Lock
from starlette.concurrency import run_in_threadpool
from urllib.parse import urlsplit

import httpx

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import account_scope as scope
from .config import ProviderName, settings
from .db import MarketCache, engine
from .hithink import HithinkProvider
from .lifecycle_api import router as lifecycle_router, closed_session
from .lifecycle_db import DailySnapshot
from .planning_db import CashEntry
from .planning_store import now_utc
from .operations import logged_daily, router as operations_router
from .market import SHANGHAI, Adjustment, AKShareProvider, AKShareTencentProvider, BarSnapshot, CalendarSnapshot, MarketError, MarketService
from .planning_api import router as planning_router
from .research.api import router as research_router
from .version import APPLICATION_VERSION
from .risk import Exposure, FeeConfig, RiskConfig, SizeResult, size_position

@asynccontextmanager
async def lifespan(_):
    scheduler = None
    if settings().daily_sync_enabled:
        scheduler = BackgroundScheduler(timezone=SHANGHAI)
        scheduler.add_job(scheduled_daily, "cron", day_of_week="mon-fri", hour=15, minute="15,45",
                          max_instances=1, coalesce=True)
        if os.environ.get("TUTLE_MANAGED_ROOT") and settings().catchup_days:
            scheduler.add_job(scheduled_catchup, "date", run_date=now_utc()+timedelta(seconds=3))
        scheduler.start()
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(title="TutleTrade", version=APPLICATION_VERSION, lifespan=lifespan)
production_directory = os.environ.get("TUTLE_STATIC_DIR")
if production_directory:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
daily_lock = Lock()
logger = logging.getLogger(__name__)


@app.middleware("http")
async def guard_local_browser_writes(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in {"POST", "PATCH", "PUT", "DELETE"} and origin:
        parsed = urlsplit(origin)
        if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or production_directory and parsed.netloc != request.headers.get("host")):
            return JSONResponse(status_code=403, content={"detail": "仅允许本机应用发起写入"})
    identity=request.headers.get("x-tutle-account",scope.DEFAULT)
    if identity==scope.DEFAULT:
        return await call_next(request)
    selected=await run_in_threadpool(scope.resolve,engine,identity)
    if selected is None:
        return JSONResponse(status_code=404,content={"detail":"账户不存在或不可从此入口访问"})
    with scope.select_account(selected):
        return await call_next(request)


def active_engine():
    return scope.current_engine(engine)


def market_connection(provider, *, optional=False):
    config = settings()
    with Session(active_engine()) as session:
        selected = provider or config.market_provider
        if selected == "akshare":
            yield MarketService(AKShareProvider(), session, config.market_cache_seconds)
        elif selected == "akshare_tencent":
            yield MarketService(AKShareTencentProvider(), session, config.market_cache_seconds)
        else:
            key = config.hithink_finance_api_key
            if key is None or not key.get_secret_value().strip():
                if optional:
                    yield None
                    return
                raise HTTPException(503, "Hithink market data credentials are not configured")
            with httpx.Client() as client:
                yield MarketService(HithinkProvider(client, key.get_secret_value()), session, config.market_cache_seconds)


def market_service(provider: ProviderName | None = None):
    yield from market_connection(provider)


def lifecycle_market_service(provider: ProviderName | None = None):
    yield from market_connection(provider, optional=True)


def scheduled_daily():
    run_scheduled(catchup=False)


def scheduled_catchup():
    run_scheduled(catchup=True)


def missing_sessions(calendar, snapshots, opening, cutoff, days):
    if not opening or not cutoff:
        return []
    threshold = (date.fromisoformat(cutoff)-timedelta(days=days-1)).isoformat()
    return sorted(day for day in calendar if max(opening, threshold) <= day <= cutoff and day not in snapshots)


def run_scheduled(*, catchup):
    if not daily_lock.acquire(blocking=False):
        return
    try:
        sync_accounts(catchup)
    finally:
        daily_lock.release()


def sync_accounts(catchup):
    for account in scope.list_accounts(engine):
        if account["mode"] not in {"LIVE","PAPER"}:
            continue
        selected=scope.resolve(engine,account["id"])
        try:
            with scope.select_account(selected):
                for market in lifecycle_market_service():
                    if catchup:
                        if market is None:
                            logger.warning("Catch-up skipped: data source unavailable")
                            continue
                        try:
                            calendar = {day.isoformat() for day in market.calendar().dates}
                        except MarketError:
                            logger.warning("Catch-up skipped: trading calendar unavailable")
                            continue
                        now = now_utc()
                        with Session(selected) as db:
                            completed = set(db.scalars(select(DailySnapshot.day).where(DailySnapshot.complete.is_(True))))
                            start = db.scalar(select(CashEntry.created_at).order_by(CashEntry.created_at).limit(1))
                        opening = (datetime.fromisoformat(start).astimezone(SHANGHAI).date().isoformat() if start else None)
                        candidates = [date.fromisoformat(day) for day in missing_sessions(
                            calendar, completed, opening, closed_session(calendar, now), settings().catchup_days)]
                    else:
                        candidates = [None]
                    for day in candidates:
                        report = logged_daily(selected, market, day)
                        logger.info("Daily book synchronization %s: %s", report["day"], report["status"])
        except Exception:
            logger.exception("Daily book synchronization failed")


@app.get("/api/health")
def health():
    try:
        with Session(active_engine()) as session:
            session.execute(select(MarketCache.key).limit(1))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Database unavailable or migration pending") from exc
    return {"status": "ok"}


@app.get("/api/market/bars")
def daily_bars(
    symbol: str,
    start: date,
    end: date,
    adjustment: Adjustment = Adjustment.RAW,
    market: MarketService = Depends(market_service),
) -> BarSnapshot:
    try:
        return market.daily_bars(symbol, start, end, adjustment)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except MarketError as exc:
        logger.warning("Daily bars unavailable: %s", exc)
        raise HTTPException(502, "Upstream daily bars unavailable or invalid") from exc


@app.get("/api/market/calendar")
def calendar(market: MarketService = Depends(market_service)) -> CalendarSnapshot:
    try:
        return market.calendar()
    except MarketError as exc:
        logger.warning("Exchange calendar unavailable: %s", exc)
        raise HTTPException(502, "Upstream calendar unavailable or invalid") from exc


class SizeRequest(BaseModel):
    equity: Decimal
    cash: Decimal
    entry: Decimal
    n: Decimal
    config: RiskConfig = RiskConfig()
    fees: FeeConfig = FeeConfig()
    exposure: Exposure = Exposure()


@app.post("/api/risk/size")
def size(request: SizeRequest) -> SizeResult:
    try:
        return size_position(
            request.equity, request.cash, request.entry, request.n,
            request.config, request.fees, request.exposure,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# Resolve the engine at request time for isolated test databases.
app.include_router(planning_router(active_engine, market_service))

app.include_router(lifecycle_router(active_engine, lifecycle_market_service))

app.include_router(research_router(active_engine))

app.include_router(operations_router(lambda: engine, active_engine, lifecycle_market_service))

if production_directory:
    @app.get("/api/local/health")
    def local_health():
        return {"instance": os.environ.get("TUTLE_INSTANCE_MARKER"), "version": APPLICATION_VERSION, **health()}

    app.mount("/", StaticFiles(directory=Path(production_directory), html=True), name="workbench")
