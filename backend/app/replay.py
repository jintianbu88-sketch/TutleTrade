"""A closed-bar replay clock and conservative, versioned opening execution model."""
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import Field

from .book import Book, BookError, tick_down, tick_up
from .lifecycle_risk import add_calculation
from .market import SHANGHAI
from .plan_risk import Ledger
from .planning_store import wire
from .planning_types import Money, Positive, Profile, Rate, StrictModel, Symbol
from .risk import ZERO, Bar, atr, size_position, RiskConfig
from .planning_types import Position

D = Decimal
INITIAL = D("60000")
MODEL = "daily-open-participation/1.0"
LIMITATIONS = [
    "仅使用不复权已完成日线；当前行业、复权因子和交易状态不会注入历史时点",
    "手工标的，不含历史全市场标的全集；使用显式普通主板假设，不代表逐日权限核验",
    "仅模拟下一交易日开盘成交；无盘口成交量与队列证据，低点触及限价不算成交",
    "流动性容量依赖上一交易日成交量；缺数、异常缺口、涨跌停或疑似除权时不成交",
]


class ReplayConfig(StrictModel):
    slippage: Rate = D(".002")
    participation: Rate = D(".0005")
    commission: Rate = D(".00025")
    minimum_commission: Money = D(5)
    stamp: Rate = D(".0005")
    transfer: Rate = D(".00001")
    allow_main_board_assumption: bool = False


class CreateReplay(StrictModel):
    start: date
    end: date
    symbols: list[Symbol] = Field(default_factory=list, max_length=20)
    from_watchlist: bool = False
    config: ReplayConfig = Field(default_factory=ReplayConfig)


class ReplayOrder(StrictModel):
    symbol: Symbol
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0, le=1_000_000)
    type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit: Positive | None = None
    request_key: str = Field(min_length=1, max_length=100)


@dataclass(frozen=True)
class ReplayClock:
    sessions: tuple[str, ...]
    cursor: int

    @property
    def day(self):
        return self.sessions[self.cursor]

    def visible(self, rows):
        return [row for row in rows if row["day"] <= self.day]

    def next(self):
        if self.cursor+1 == len(self.sessions):
            raise BookError("已到回放末日")
        return ReplayClock(self.sessions, self.cursor+1)


def initial_state():
    return {"orders": [], "fills": [], "snapshots": [], "events": []}


def get_clock(row):
    return ReplayClock(tuple(row.data["sessions"]), row.cursor)


def book_at(state):
    book = Book(INITIAL)
    for fill in state["fills"]:
        book.apply(fill["execution_id"], "EXECUTION", fill)
    return book


def visible_marks(row):
    clock = get_clock(row)
    return {symbol: items[-1] for symbol, rows in row.data["bars"].items()
            if (items := clock.visible(rows)) and items[-1]["day"] == clock.day}


def view(row):
    state = row.state
    clock = get_clock(row)
    current = book_at(state)
    marks = visible_marks(row)
    complete = set(current.active).issubset(marks)
    equity = current.cash+sum((D(marks[symbol]["close"])*trade.quantity for symbol,trade in current.active.items()), ZERO) if complete else None
    return wire({"id": row.id, "account_id": row.account_id, "mode":"REPLAY", "status":row.status,
                 "revision":row.revision, "day":clock.day, "has_next":row.cursor+1<len(clock.sessions),
                 "cash":current.cash, "equity":equity, "symbols":list(row.data["bars"]), "provider":row.data["provider"],
                 "adjustment":"raw", "model":MODEL, "config":row.data["config"], "limitations":LIMITATIONS,
                 "orders":state["orders"], "fills":[x["fact"] for x in state["fills"]],
                 "snapshots":state["snapshots"],"events":state["events"],
                 "positions":[{"symbol":key,"shares":trade.quantity,"sellable":trade.sellable(clock.day,{clock.day}),
                               "stop":trade.stop_at(moment(clock.day,15)),"r0":trade.r0}
                              for key,trade in current.active.items()],
                 "closed":[{"id":trade.id,"symbol":trade.symbol,"closed_at":trade.closed_at,
                            "net_pnl":trade.cash_pnl,"r":trade.cash_pnl/trade.r0 if trade.r0 else None}
                           for trade in current.trades.values() if trade.closed_at]})


def moment(day, hour):
    return datetime.combine(date.fromisoformat(day),time(hour),SHANGHAI).isoformat()


def latest_for(row, symbol, day):
    return [bar for bar in row.data["bars"][symbol] if bar["day"] <= day]


def series_n(items):
    if not items:
        return None
    bars = [Bar(date.fromisoformat(b["day"]),*(D(b[k]) for k in ("open","high","low","close"))) for b in items]
    try:
        return atr(bars, completed_through=bars[-1].day)
    except ValueError:
        return None


def candidate(row, order):
    clock = get_clock(row)
    if order.symbol not in row.data["bars"]:
        raise BookError("证券不属于此回放")
    if order.type=="LIMIT" and (order.limit is None or order.limit%D(".01")):
        raise BookError("限价必须符合分位报价")
    if order.side=="BUY" and order.quantity%100:
        raise BookError("沪深普通主板买入以100股为单位")
    if not view(row)["has_next"]:
        raise BookError("没有下一交易日")
    return wire({**order.model_dump(mode="json"),"id":len(row.state["orders"])+1,"day":clock.day,
                 "status":"QUEUED","filled":0,"model":MODEL})


def profile_for(config):
    from .risk import FeeConfig
    return Profile(fees=FeeConfig(commission=config.commission,minimum_commission=config.minimum_commission,
                                  transfer=config.transfer,stamp_duty=config.stamp,slippage=config.slippage))


def risk_size(book, quotes, symbol, entry, n, profile, time, peak):
    if not set(book.active).issubset(quotes):
        return 0, None
    values = {key:D(bar["close"]) for key,bar in quotes.items()}
    equity = book.cash + sum((values[key]*trade.quantity for key,trade in book.active.items()),ZERO)
    exposures = []
    for key,trade in book.active.items():
        risk=trade.risk(values[key],time)
        if not risk["complete"]:
            return 0,None
        # No trustworthy historical industry split. Model all exposures in one bucket.
        exposures.append(Position(symbol=key,industry="assumed_single_industry",capital=trade.remaining_basis,
                                  cost_risk=risk["remaining_cost_risk"],open_risk=risk["open_risk"]))
    base=Ledger(equity,book.cash,ZERO,max(peak,equity),True,tuple(exposures),())
    if base.drawdown is None or base.drawdown>=profile.drawdown_block:
        return 0,None
    config=RiskConfig()
    if symbol in book.active:
        result=add_calculation(book.active[symbol],base,profile,"assumed_single_industry",entry,values[symbol],time)
        return result["shares"],result["stop"]
    result=size_position(equity,base.available,entry,n,config,profile.fees,base.exposure(symbol,"assumed_single_industry"))
    return result.shares,result.stop


def process_order(row, state, order, clock, book, used):
    config=ReplayConfig.model_validate(row.data["config"])
    profile=profile_for(config)
    symbol=order["symbol"]
    bars=latest_for(row,symbol,clock.day)
    if len(bars)<2 or bars[-1]["day"]!=clock.day or not bars[-1].get("volume"):
        raise BookError("无当日可交易日线或成交量")
    prior_day=row.data["sessions"][clock.cursor-1]
    bar,prior=bars[-1],bars[-2]
    if prior["day"]!=prior_day or not prior.get("volume"):
        raise BookError("前一交易日缺数、停牌或恢复后跳空待核对")
    if not config.allow_main_board_assumption:
        raise BookError("缺历史主板交易状态和公司行为证据；未启用显式模拟假设")
    opening,previous=D(bar["open"]),D(prior["close"])
    upper=(previous*D("1.10")).quantize(D(".01"),rounding="ROUND_HALF_UP")
    lower=(previous*D(".90")).quantize(D(".01"),rounding="ROUND_HALF_UP")
    if (not lower<=opening<=upper or opening>=upper and order["side"]=="BUY"
            or opening<=lower and order["side"]=="SELL"):
        raise BookError("涨跌停、异常跳空或公司行为待复核")
    is_buy=order["side"]=="BUY"
    price=tick_up(opening*(1+config.slippage)) if is_buy else tick_down(opening*(1-config.slippage))
    if price>upper or price<lower or not price:
        raise BookError("滑点后报价越过涨跌停或无效")
    limit=D(order["limit"]) if order["limit"] is not None else None
    if limit is not None and (price>limit if is_buy else price<limit):
        raise BookError("开盘含滑点价不满足限价；不推断盘中成交")
    capacity=max(0,int(D(prior["volume"])*config.participation)-used.get(symbol,0))//100*100
    maximum=min(order["quantity"],capacity)
    at=moment(clock.day,9)
    stop=n=None
    if is_buy:
        n=series_n(bars[:-1])
        if n is None:
            raise BookError("回放预热历史不足")
        # Only prior-session closes and volume enter sizing. Today's opening price
        # is observed at execution. The rest of today's candle cannot size a buy.
        quotes={key: past[-1] for key in row.data["bars"] if (past:=latest_for(row,key,prior_day)) and past[-1]["day"]==prior_day}
        peak=max([INITIAL]+[D(item["equity"]) for item in state["snapshots"] if item["equity"] is not None])
        sized,stop=risk_size(book,quotes,symbol,price,n,profile,at,peak)
        maximum=min(maximum,sized)//100*100
    else:
        trade=book.active.get(symbol)
        maximum=min(maximum,trade.sellable(clock.day,{clock.day}) if trade else 0)
        if trade and maximum!=trade.sellable(clock.day,{clock.day}):
            maximum=maximum//100*100
    if maximum<=0:
        raise BookError("风险、资金、流动性或 T+1 不足")
    turnover=price*maximum
    total_fee=profile.fees.estimate(turnover,sell=not is_buy)
    identity=len(state["fills"])+1
    fact={"execution_time":at,"instrument_id":symbol,"quantity":maximum,"price":price,"side":order["side"],
          "execution_reason":"回放开盘模型","source":"replay","execution_model":MODEL,
          "account_id":row.account_id,"order_id":order["id"],"commission":total_fee,"stamp_duty":ZERO,"other_fees":ZERO,
          "transfer_fee":ZERO}
    plan={"id":order["id"],"quantity":maximum,"entry":price,"stop":stop,"n":n,"profile":profile.model_dump(mode="json")}
    payload=wire({"execution_id":identity,"fact":fact,"plan":plan,"trade_date":clock.day,"calendar_confirmed":True,
                  "sellable_on":clock.sessions[clock.cursor+1] if clock.cursor+1<len(clock.sessions) else None})
    # Replay in-memory project before publishing a new journal. A rejected trade
    # cannot leave a partially modified cash or lot projection.
    trial=book_at({"fills":[*state["fills"],payload]})
    state["fills"].append(payload)
    used[symbol]=used.get(symbol,0)+maximum
    order.update(filled=maximum,status="FILLED" if maximum==order["quantity"] else "PARTIAL_EXPIRED", execution_day=clock.day)
    return trial


def advance(row):
    if row.status!="RUNNING":
        raise BookError("请先继续回放")
    clock=get_clock(row).next()
    state={**row.state,"orders":[dict(item) for item in row.state["orders"]],"fills":list(row.state["fills"]),
           "snapshots":list(row.state["snapshots"]),"events":list(row.state["events"])}
    book=book_at(state)
    used={}
    for order in state["orders"]:
        if order["status"]!="QUEUED":
            continue
        try:
            book=process_order(row,state,order,clock,book,used)
        except (BookError, ValueError) as exc:
            order.update(status="EXPIRED",reason=str(exc),execution_day=clock.day)
    row.cursor=clock.cursor
    row.state=state
    marks=visible_marks(row)
    for symbol,trade in book.active.items():
        if symbol not in marks:
            state["events"].append({"kind":"MISSING_BAR","symbol":symbol,"day":clock.day})
            continue
        stop=trade.stop_at(moment(clock.day,15))
        if stop and D(marks[symbol]["low"])<=stop:
            state["events"].append(wire({"kind":"STOP_OBSERVED","symbol":symbol,"day":clock.day,"stop":stop,
                                        "available":trade.sellable(clock.day,{clock.day}),"execution_uncertain":True}))
    review=view(row)
    state["snapshots"].append({"day":clock.day,"cash":review["cash"],"equity":review["equity"]})
    row.state=state
    if not review["has_next"]:
        row.status="COMPLETE"
