from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    equity: Mapped[str]
    cash: Mapped[str]
    frozen: Mapped[str]
    peak: Mapped[str]
    complete: Mapped[bool]
    positions: Mapped[list] = mapped_column(JSON)


class CashEntry(Base):
    __tablename__ = "cash_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    kind: Mapped[str]
    amount: Mapped[str]
    created_at: Mapped[str]


class Instrument(Base):
    __tablename__ = "instruments"

    symbol: Mapped[str] = mapped_column(String(6), primary_key=True)
    name: Mapped[str]
    exchange: Mapped[str]
    board: Mapped[str]
    industry: Mapped[str | None]
    status: Mapped[str]
    actions_clear: Mapped[bool]
    verified_day: Mapped[str | None]
    source: Mapped[str]


class WatchItem(Base):
    __tablename__ = "watch_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("instruments.symbol"), unique=True)
    reason: Mapped[str]
    entry_condition: Mapped[str]
    tags: Mapped[list] = mapped_column(JSON)
    note: Mapped[str]
    created_at: Mapped[str]


class RiskProfile(Base):
    __tablename__ = "risk_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    previous_id: Mapped[int | None] = mapped_column(ForeignKey("risk_profiles.id"))
    parameters: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str]
    created_at: Mapped[str]


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(ForeignKey("instruments.symbol"))
    profile_id: Mapped[int] = mapped_column(ForeignKey("risk_profiles.id"))
    status: Mapped[str]
    revision: Mapped[int]
    spec: Mapped[dict] = mapped_column(JSON)
    profile_snapshot: Mapped[dict] = mapped_column(JSON)
    validation_snapshot: Mapped[dict | None] = mapped_column(JSON)
    expires_at: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]


class Reservation(Base):
    __tablename__ = "plan_reservations"

    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id"), primary_key=True)
    symbol: Mapped[str]
    industry: Mapped[str]
    cash: Mapped[str]
    risk: Mapped[str]


class Audit(Base):
    __tablename__ = "planning_audit"

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[str]
    entity: Mapped[str]
    entity_id: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str]
