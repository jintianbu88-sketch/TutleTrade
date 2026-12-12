from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Execution(Base):
    __tablename__ = "executions"
    __table_args__ = (UniqueConstraint("account_id", "source", "broker_execution_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), default=1)
    symbol: Mapped[str] = mapped_column(index=True)
    source: Mapped[str]
    broker_execution_id: Mapped[str | None]
    request_key: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(index=True)
    trade_id: Mapped[int | None] = mapped_column(index=True)
    replaces_id: Mapped[int | None] = mapped_column(ForeignKey("executions.id"))
    root_event: Mapped[int | None]
    fact: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    recorded_at: Mapped[str]


class BookEvent(Base):
    __tablename__ = "book_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    kind: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)
    recorded_at: Mapped[str]


class TradeRecord(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    symbol: Mapped[str] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(index=True)
    data: Mapped[dict] = mapped_column(JSON)


class PositionLot(Base):
    __tablename__ = "position_lots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trades.id"), index=True)
    remaining: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)


class BookCashFlow(Base):
    __tablename__ = "book_cash_flows"

    event_id: Mapped[int] = mapped_column(ForeignKey("book_events.id"), primary_key=True)
    trade_id: Mapped[int | None] = mapped_column(ForeignKey("trades.id"), index=True)
    kind: Mapped[str]
    amount: Mapped[str]
    occurred_at: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON)


class RiskEvent(Base):
    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(unique=True)
    trade_id: Mapped[int | None] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(index=True)
    detail: Mapped[dict] = mapped_column(JSON)
    recorded_at: Mapped[str]
    acknowledged_at: Mapped[str | None]


class CorporateAction(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_key: Mapped[str] = mapped_column(unique=True)
    trade_id: Mapped[int] = mapped_column(index=True)
    status: Mapped[str]
    data: Mapped[dict] = mapped_column(JSON)


class DailySnapshot(Base):
    __tablename__ = "account_snapshots"

    day: Mapped[str] = mapped_column(primary_key=True)
    complete: Mapped[bool]
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[str]


class TradeReview(Base):
    __tablename__ = "trade_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    trade_id: Mapped[int] = mapped_column(index=True)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str]
