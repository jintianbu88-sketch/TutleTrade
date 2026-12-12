"""Read-only live checks. Exit nonzero if any real upstream check fails."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from inspect import signature
from tempfile import TemporaryDirectory

import akshare
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.market import Adjustment, AKShareProvider, AKShareTencentProvider, MarketError, MarketService

START = date(2024, 1, 2)
END = date(2024, 1, 10)
SYMBOL = "600519"


def probe(engine, adjustment, provider, symbol):
    with Session(engine) as session:
        market = MarketService(provider(), session, 900)
        try:
            if adjustment is None:
                calendar = market.calendar()
                assert START in calendar.dates and date(2024, 1, 1) not in calendar.dates
                print(f"calendar: {len(calendar.dates)} dates, {calendar.dates[0]} to {calendar.dates[-1]}")
                return calendar
            snapshot = market.daily_bars(symbol, START, END, adjustment)
            assert snapshot.bars[0].day == START and snapshot.bars[-1].day == END
            print(f"{adjustment}: {len(snapshot.bars)} bars, first close {snapshot.bars[0].close}")
            assert market.daily_bars(symbol, START, END, adjustment) == snapshot
            return snapshot
        except (MarketError, AssertionError) as exc:
            print(f"{adjustment or 'calendar'}: FAILED {exc or 'unexpected coverage'}")
            return None


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["akshare","akshare_tencent"], default="akshare")
    parser.add_argument("--symbol", default=SYMBOL)
    args = parser.parse_args()
    provider = AKShareTencentProvider if args.provider == "akshare_tencent" else AKShareProvider
    history = akshare.stock_zh_a_hist_tx if provider is AKShareTencentProvider else akshare.stock_zh_a_hist_em
    print(f"AKShare {akshare.__version__}; {provider.name}; {args.symbol}")
    for function in (history, akshare.calendar_trade_date_hist_sina):
        print(f"{function.__name__}{signature(function)}")
    with TemporaryDirectory() as directory:
        engine = create_engine(f"sqlite:///{directory}/market.sqlite")
        Base.metadata.create_all(engine)
        with ThreadPoolExecutor(max_workers=4) as pool:
            raw, qfq, hfq, calendar = pool.map(lambda mode: probe(engine, mode, provider, args.symbol), [*Adjustment, None])
        engine.dispose()
    if raw and qfq and hfq:
        dates = [bar.day for bar in raw.bars]
        if (
            dates != [bar.day for bar in qfq.bars]
            or dates != [bar.day for bar in hfq.bars]
            or len({raw.bars[0].close, qfq.bars[0].close, hfq.bars[0].close}) != 3
        ):
            print("adjustments: FAILED expected aligned dates and distinct first closing prices")
            return 1
        if calendar and not set(dates).issubset(calendar.dates):
            print("calendar: FAILED price bars include a non-trading date")
            return 1
    return 0 if all((raw, qfq, hfq, calendar)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
