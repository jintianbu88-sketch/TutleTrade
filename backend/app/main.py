from datetime import date
from decimal import Decimal
import logging

import httpx

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import ProviderName, settings
from .db import MarketCache, engine
from .hithink import HithinkProvider
from .market import Adjustment, AKShareProvider, BarSnapshot, CalendarSnapshot, MarketError, MarketService
from .risk import Exposure, FeeConfig, RiskConfig, SizeResult, size_position

app = FastAPI(title="TutleTrade", version="1.0.0")
logger = logging.getLogger(__name__)


def market_service(provider: ProviderName | None = None):
    config = settings()
    with Session(engine) as session:
        if (provider or config.market_provider) == "akshare":
            yield MarketService(AKShareProvider(), session, config.market_cache_seconds)
        else:
            key = config.hithink_finance_api_key
            if key is None or not key.get_secret_value().strip():
                raise HTTPException(503, "Hithink market data credentials are not configured")
            with httpx.Client() as client:
                yield MarketService(HithinkProvider(client, key.get_secret_value()), session, config.market_cache_seconds)


@app.get("/api/health")
def health():
    try:
        with Session(engine) as session:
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
