from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
import json
import re
from typing import Protocol
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from .db import MarketCache
from .risk import Bar

SHANGHAI = ZoneInfo("Asia/Shanghai")
MAIN_BOARD = re.compile(r"(?:60[0135]|00[0123])\d{3}", re.ASCII)


class MarketError(Exception):
    """The upstream returned unusable data or could not be reached."""


class Adjustment(StrEnum):
    RAW = "raw"
    QFQ = "qfq"
    HFQ = "hfq"


class MarketProvider(Protocol):
    name: str

    def daily_bars(self, symbol: str, start: date, end: date, adjustment: Adjustment) -> list[Bar]: ...

    def calendar(self) -> list[date]: ...


class AKShareProvider:
    name = "akshare"

    def daily_bars(self, symbol: str, start: date, end: date, adjustment: Adjustment) -> list[Bar]:
        import akshare as ak

        frame = ak.stock_zh_a_hist_em(
            symbol=symbol, period="daily", start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"), adjust="" if adjustment == Adjustment.RAW else adjustment.value,
        )
        return [
            Bar(
                day=date.fromisoformat(str(row["日期"])),
                open=Decimal(str(row["开盘"])),
                high=Decimal(str(row["最高"])),
                low=Decimal(str(row["最低"])),
                close=Decimal(str(row["收盘"])),
                volume=Decimal(str(row["成交量"])) * 100 if "成交量" in row else None,
            )
            for row in frame.to_dict("records")
        ]

    def calendar(self) -> list[date]:
        import akshare as ak

        return [date.fromisoformat(str(value)) for value in ak.calendar_trade_date_hist_sina()["trade_date"]]


class AKShareTencentProvider(AKShareProvider):
    """Explicit Tencent quote selection with the same verified Sina calendar."""
    name = "akshare_tencent"

    def daily_bars(self, symbol: str, start: date, end: date, adjustment: Adjustment) -> list[Bar]:
        import akshare as ak

        prefix = "sh" if symbol.startswith("6") else "sz"
        frame = ak.stock_zh_a_hist_tx(
            symbol=prefix + symbol, start_date=start.strftime("%Y%m%d"), end_date=end.strftime("%Y%m%d"),
            adjust="" if adjustment == Adjustment.RAW else adjustment.value,
        )
        return [
            Bar(day=date.fromisoformat(str(row["date"])), open=Decimal(str(row["open"])),
                high=Decimal(str(row["high"])), low=Decimal(str(row["low"])), close=Decimal(str(row["close"])),
                volume=Decimal(str(row["volume"])))
            for row in frame.to_dict("records")
        ]


class BarSnapshot(BaseModel):
    provider: str
    symbol: str
    adjustment: Adjustment
    as_of: datetime
    bars: list[Bar]


class CalendarSnapshot(BaseModel):
    provider: str
    as_of: datetime
    dates: list[date]


def utc_now() -> datetime:
    return datetime.now(UTC)


class MarketService:
    def __init__(self, provider: MarketProvider, session: Session, ttl_seconds: int, clock: Callable[[], datetime] = utc_now):
        self.provider = provider
        self.session = session
        self.ttl = timedelta(seconds=ttl_seconds)
        self.clock = clock

    def _read(self, key: str, now: datetime) -> str | None:
        row = self.session.get(MarketCache, key)
        if row and timedelta(0) <= now - row.fetched_at.replace(tzinfo=UTC) < self.ttl:
            return row.payload
        # End the read transaction before upstream I/O.
        self.session.rollback()
        return None

    def _save(self, key: str, snapshot: BarSnapshot | CalendarSnapshot) -> None:
        record = insert(MarketCache).values(
            key=key, payload=snapshot.model_dump_json(),
            fetched_at=snapshot.as_of.astimezone(UTC).replace(tzinfo=None),
        )
        self.session.execute(record.on_conflict_do_update(
            index_elements=[MarketCache.key],
            set_={"payload": record.excluded.payload, "fetched_at": record.excluded.fetched_at},
            where=record.excluded.fetched_at >= MarketCache.fetched_at,
        ))
        self.session.commit()

    def _upstream(self, operation, fetch, validate):
        try:
            data = fetch()
            validate(data)
            return data
        except Exception as exc:
            raise MarketError(f"{self.provider.name} {operation}: {type(exc).__name__}: {exc}") from exc

    def daily_bars(self, symbol: str, start: date, end: date, adjustment: Adjustment) -> BarSnapshot:
        if not MAIN_BOARD.fullmatch(symbol):
            raise ValueError("Phase 01 supports Shanghai and Shenzhen main-board code prefixes only")
        if start > end:
            raise ValueError("Start must not be after end")
        now = self.clock()
        local = now.astimezone(SHANGHAI)
        completed_through = local.date()
        if local.time() < time(15):
            completed_through -= timedelta(days=1)
        end = min(end, completed_through)
        if start > end:
            raise ValueError("Requested range has no completed days")
        key = json.dumps([self.provider.name, "daily-v2", symbol, adjustment, start.isoformat(), end.isoformat()])
        cached = self._read(key, now)
        if cached is not None:
            return BarSnapshot.model_validate_json(cached)

        def validate(bars: list[Bar]) -> None:
            if not bars:
                raise ValueError("No daily bars returned for the requested window")
            if any(not start <= bar.day <= end or bar.day.weekday() >= 5 for bar in bars):
                raise ValueError("Bar date outside the requested trading window")
            if any(left.day >= right.day for left, right in zip(bars, bars[1:])):
                raise ValueError("Duplicate or unordered trading dates")

        bars = self._upstream(
            "daily bars", lambda: self.provider.daily_bars(symbol, start, end, adjustment), validate,
        )
        result = BarSnapshot(provider=self.provider.name, symbol=symbol, adjustment=adjustment, as_of=now, bars=bars)
        self._save(key, result)
        return result

    def calendar(self) -> CalendarSnapshot:
        now = self.clock()
        key = json.dumps([self.provider.name, "calendar"])
        cached = self._read(key, now)
        if cached is not None:
            return CalendarSnapshot.model_validate_json(cached)

        def validate(days: list[date]) -> None:
            if not days or any(day.weekday() >= 5 for day in days):
                raise ValueError("Invalid or empty exchange calendar")
            if any(left >= right for left, right in zip(days, days[1:])):
                raise ValueError("Duplicate or unordered exchange dates")

        days = self._upstream("calendar", self.provider.calendar, validate)
        result = CalendarSnapshot(provider=self.provider.name, as_of=now, dates=days)
        self._save(key, result)
        return result
