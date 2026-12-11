"""Hithink Financial API adapter for daily A-share bars and trading dates."""
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import httpx

from .market import SHANGHAI, Adjustment, MarketError
from .risk import Bar

ORIGIN = "https://fuyao.aicubes.cn"
ADJUSTMENTS = {Adjustment.RAW: "none", Adjustment.QFQ: "forward", Adjustment.HFQ: "backward"}
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def milliseconds(moment: datetime) -> int:
    elapsed = moment - EPOCH
    return (elapsed.days * 86400 + elapsed.seconds) * 1000 + elapsed.microseconds // 1000


class HithinkProvider:
    name = "hithink"

    def __init__(self, client: httpx.Client, api_key: str):
        self.client = client
        self.api_key = api_key

    def _items(self, endpoint: str, params: dict[str, str | int] | None = None) -> list[dict]:
        # Keep provider credentials scoped to the official HTTPS origin.
        try:
            response = self.client.get(
                f"{ORIGIN}/api/a-share/{endpoint}", params=params,
                headers={"X-api-key": self.api_key}, timeout=15, follow_redirects=False,
            )
        except httpx.RequestError as exc:
            raise MarketError(f"Hithink transport failure ({type(exc).__name__})") from exc
        if response.status_code != 200:
            raise MarketError(f"Hithink HTTP {response.status_code}")
        try:
            payload = json.loads(response.content, parse_float=Decimal)
            if not isinstance(payload, dict) or type(payload.get("code")) is not int:
                raise ValueError
            if payload["code"] != 0:
                raise MarketError(f"Hithink business code {payload['code']}")
            items = payload["data"]["item"]
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise ValueError
        except (ValueError, TypeError, KeyError) as exc:
            raise MarketError("Invalid Hithink response envelope") from exc
        return items

    def daily_bars(self, symbol: str, start: date, end: date, adjustment: Adjustment) -> list[Bar]:
        suffix = "SH" if symbol.startswith("60") else "SZ"
        items = self._items("prices/historical", {
            "thscode": f"{symbol}.{suffix}",
            "interval": "1d",
            "start": milliseconds(datetime.combine(start, time.min, SHANGHAI)),
            "end": milliseconds(datetime.combine(end, time.max, SHANGHAI)),
            "adjust": ADJUSTMENTS[adjustment],
        })
        return [
            Bar(
                day=(EPOCH + timedelta(milliseconds=item["date_ms"])).astimezone(SHANGHAI).date(),
                open=Decimal(str(item["open_price"])),
                high=Decimal(str(item["high_price"])),
                low=Decimal(str(item["low_price"])),
                close=Decimal(str(item["close_price"])),
                volume=Decimal(str(item["volume"])) if item.get("volume") is not None else None,
            )
            for item in items
        ]

    def calendar(self) -> list[date]:
        return [
            datetime.strptime(item["date"], "%Y%m%d").date()
            for item in self._items("calendar/trading-days")
        ]
