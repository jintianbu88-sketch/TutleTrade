"""Read-only comparison against independent ledger equations and journal replay."""
from collections import Counter
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .book import BookError
from .daily_book import date_time
from .lifecycle_db import BookCashFlow, DailySnapshot, Execution, PositionLot, TradeRecord
from .lifecycle_store import audited_flows, replay
from .planning_db import Account, CashEntry, Plan, Reservation
from .planning_store import wire
from .risk import ZERO

D = Decimal


def reconcile(engine,*,include_history=True):
    checks = []

    def compare(name, expected, actual, reference=None):
        checks.append({"check":name,"expected":expected,"actual":actual,"reference":reference,
                       "status":"PASS" if expected==actual else "FAIL"})

    with Session(engine) as db:
        db.execute(text("BEGIN"))
        account = db.get(Account,1)
        if account is None:
            return {"status":"UNINITIALIZED","checks":[],"differences":0}
        executions = list(db.scalars(select(Execution)))
        trades={row.id:row for row in db.scalars(select(TradeRecord))}
        lots={row.id:row for row in db.scalars(select(PositionLot))}
        flows={row.event_id:row for row in db.scalars(select(BookCashFlow))}
        opening=sum((D(row.amount) for row in db.scalars(select(CashEntry).where(CashEntry.account_id==1))),ZERO)
        compare("现金流水守恒",opening+sum((D(row.amount) for row in flows.values()),ZERO),D(account.cash))
        compare("现金非负",True,D(account.cash)>=0)
        compare("无重复幂等键",len(executions),len({row.request_key for row in executions}))
        compare("待核对成交",0,sum(row.status=="RECONCILIATION_REQUIRED" for row in executions))
        try:
            book=replay(db)
            expected_flows=audited_flows(db,book)
        except (BookError, ArithmeticError, KeyError) as exc:
            compare("事件日志可重放",True,False,type(exc).__name__)
        else:
            compare("重放现金",book.cash,D(account.cash))
            compare("正式成交与账本关联",sorted(book.fills),sorted(row.id for row in executions if row.status=="BOOKED"))
            compare("全量现金流水ID",sorted(expected_flows),sorted(flows))
            compare("全量交易ID",sorted(book.trades),sorted(trades))
            compare("全量批次ID",sorted(lot.id for trade in book.trades.values() for lot in trade.lots),sorted(lots))
            for identity, (_,kind,amount,_,_) in expected_flows.items():
                row=flows.get(identity)
                compare("流水类别和金额",(kind,amount),(row.kind,D(row.amount)) if row else None,identity)
            ready=True
            market_value=ZERO
            for identity, trade in book.trades.items():
                row=trades.get(identity)
                if not row:
                    ready=False
                    continue
                compare("交易持仓数量",trade.quantity,row.data["quantity"],identity)
                compare("批次非负",True,all(lot.remaining>=0 for lot in trade.lots),identity)
                compare("生命周期闭合",trade.quantity==0,bool(row.data["closed_at"]),identity)
                for lot in trade.lots:
                    compare("批次剩余数量和成本",(lot.remaining,lot.basis),
                            (lots[lot.id].remaining,D(lots[lot.id].data["basis"])) if lot.id in lots else None,lot.id)
                if trade.closed_at:
                    compare("已关闭交易净盈亏",trade.cash_pnl,D(row.data["net_pnl"]) if row.data.get("net_pnl") is not None else None,identity)
                    units=sum((u.sale-u.gross-u.fees-u.sell_fees+u.company_cash for u in trade.units),ZERO)
                    compare("Unit 归因守恒",trade.cash_pnl,units,identity)
                elif row.data.get("market_value") is None:
                    ready=False
                else:
                    market_value+=D(row.data["market_value"])
            if ready and account.complete:
                compare("权益恒等式",book.cash+market_value+sum((t.receivable for t in book.trades.values()),ZERO),D(account.equity))
            else:
                checks.append({"check":"权益恒等式","status":"BLOCKED","reference":"账户估值或账本完整性未确认"})
            historical = db.scalars(select(DailySnapshot).where(DailySnapshot.complete.is_(True))) if include_history else ()
            for snapshot in historical:
                cutoff=date_time(snapshot.day)
                daily=replay(db,cutoff)
                compare("日快照现金",daily.cash,D(snapshot.data["cash"]),snapshot.day)
                historical_positions=snapshot.data.get("positions") or {}
                for trade in daily.active.values():
                    key=str(trade.id)
                    compare("日快照持仓",trade.quantity,historical_positions.get(key,{}).get("quantity"),snapshot.day)
                valuation=sum((D(item.get("market_value") or 0) for item in historical_positions.values()),ZERO)
                receivable=sum((t.receivable for t in daily.trades.values()),ZERO)
                compare("日快照权益",daily.cash+valuation+receivable,
                        D(snapshot.data["equity"]) if snapshot.data.get("equity") is not None else None,snapshot.day)
        reservations={row.plan_id:row for row in db.scalars(select(Reservation))}
        plans={row.id:row for row in db.scalars(select(Plan))}
        for identity, reservation in reservations.items():
            row=plans.get(identity)
            compare("预占属于有效计划",True,bool(row and row.status in {"VALIDATED","PARTIALLY_FILLED"}),identity)
            compare("预占金额和风险非负",True,min(D(reservation.cash),D(reservation.risk))>=0,identity)
        for identity, plan in plans.items():
            if plan.status in {"VALIDATED","PARTIALLY_FILLED"}:
                compare("有效计划有预占",True,identity in reservations,identity)
    counts=Counter(item["status"] for item in checks)
    return wire({"status":"FAIL" if counts["FAIL"] else "PARTIAL" if counts["BLOCKED"] else "PASS",
                 "counts":dict(counts),"differences":counts["FAIL"],"checks":checks})
