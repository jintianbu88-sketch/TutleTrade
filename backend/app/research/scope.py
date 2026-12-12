from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class ResearchScope(Base):
    __tablename__ = "research_scope"

    __table_args__ = (CheckConstraint("kind IN ('real','simulation','backtest','test')"),)

    account_id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
