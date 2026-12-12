from datetime import UTC, date
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, Field, field_validator, model_validator

from .planning_types import Money, Note, Positive, StrictModel, Symbol


class Fill(StrictModel):
    request_key: str = Field(min_length=1, max_length=150)
    account_id: Literal[1] = 1
    instrument_id: Symbol
    plan_id: int | None = Field(default=None, gt=0)
    broker_execution_id: str | None = Field(default=None, min_length=1, max_length=120)
    side: Literal["BUY", "SELL"]
    execution_reason: str = Field(min_length=1, max_length=500)
    quantity: int = Field(gt=0, le=100_000_000)
    price: Positive
    commission: Money = Decimal(0)
    stamp_duty: Money = Decimal(0)
    transfer_fee: Money = Decimal(0)
    other_fees: Money = Decimal(0)
    execution_time: AwareDatetime
    reference_price: Positive | None = None
    source: str = Field(default="manual", min_length=1, max_length=80)
    notes: Note = ""
    manual_initial_stop: Positive | None = None
    manual_n: Positive | None = None

    @field_validator("execution_time")
    @classmethod
    def utc_time(cls, value):
        return value.astimezone(UTC)


class Correction(StrictModel):
    replacement: Fill
    reason: str = Field(min_length=1, max_length=500)


class StopRequest(StrictModel):
    method: Literal["MANUAL", "ATR_TRAIL", "DONCHIAN_10", "DONCHIAN_20"]
    price: Positive | None = None
    multiple: Positive = Decimal(2)
    reason: str = Field(min_length=1, max_length=500)


class AddRequest(StrictModel):
    candidate_price: Positive | None = None
    preview: bool = False


class CashAdjustment(StrictModel):
    flow_class: Literal["EXTERNAL", "RECONCILIATION"] = "EXTERNAL"
    equity_before: Positive | None = None
    valuation_source: str | None = Field(default=None, min_length=1, max_length=500)
    request_key: str = Field(min_length=1, max_length=150)
    amount: Decimal = Field(max_digits=20, decimal_places=8)
    reason: str = Field(min_length=1, max_length=500)


class ActionInput(StrictModel):
    external_key: str = Field(min_length=1, max_length=150)
    trade_id: int = Field(gt=0)
    kind: Literal["DIVIDEND", "BONUS", "TRANSFER", "SPLIT", "MERGE", "COMPLEX"]
    source: str = Field(min_length=1, max_length=500)
    announcement_date: date
    record_date: date
    ex_date: date
    payment_date: date | None = None
    share_factor: Positive | None = None
    price_factor: Positive | None = None
    cash_amount: Money | None = None

    @model_validator(mode="after")
    def check_dates(self):
        if not self.announcement_date <= self.record_date <= self.ex_date:
            raise ValueError("公司行为日期顺序无效")
        if self.payment_date and self.payment_date < self.ex_date:
            raise ValueError("到账日不能早于除权日")
        return self


class Review(StrictModel):
    entry_logic: Note = ""
    exit_reason: Note = ""
    followed_rules: bool | None = None
    execution_issues: Note = ""
    improvements: Note = ""
