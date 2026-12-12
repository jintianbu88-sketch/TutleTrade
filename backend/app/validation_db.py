from sqlalchemy import JSON, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class AccountMode(Base):
    __tablename__ = "account_mode"
    __table_args__ = (CheckConstraint("mode IN ('TEST','REPLAY','PAPER','LIVE')"),)

    account_id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str]
    label: Mapped[str]


class ReplaySession(Base):
    __tablename__ = "replay_sessions"

    id: Mapped[str] = mapped_column(primary_key=True)
    account_id: Mapped[str] = mapped_column(unique=True)
    mode: Mapped[str] = mapped_column(default="REPLAY")
    status: Mapped[str]
    revision: Mapped[int]
    cursor: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)
    state: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str]


class JobRun(Base):
    __tablename__ = "daily_job_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[str]
    status: Mapped[str]
    started_at: Mapped[str]
    completed_at: Mapped[str | None]
    details: Mapped[dict] = mapped_column(JSON)


class BackupRecord(Base):
    __tablename__ = "backup_records"

    id: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[str]
    digest: Mapped[str]
    revision: Mapped[str]
