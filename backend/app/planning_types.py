from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .risk import FeeConfig

D = Decimal
Money = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=8)]
Positive = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=8)]
Rate = Annotated[Decimal, Field(ge=0, le=1, max_digits=10, decimal_places=8)]
Symbol = Annotated[str, Field(pattern=r"^[0-9]{6}$")]
Note = Annotated[str, Field(max_length=2000)]
Units = Annotated[int, Field(ge=1, le=4)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(StrictModel):
    first_risk: Rate = D("0.005")
    symbol_risk: Rate = D("0.01")
    portfolio_risk: Rate = D("0.03")
    industry_risk: Rate = D("0.015")
    symbol_capital: Rate = D("0.30")
    total_capital: Rate = D("0.90")
    atr_period: int = Field(default=20, ge=2, le=250)
    stop_multiple: Positive = D("2")
    add_interval: Positive = D("0.5")
    max_units: Units = 4
    drawdown_warning: Rate = D("0.05")
    drawdown_block: Annotated[Rate, Field(gt=0)] = D("0.10")
    fees: FeeConfig = FeeConfig()

    @model_validator(mode="after")
    def thresholds(self):
        if self.drawdown_warning > self.drawdown_block:
            raise ValueError("回撤预警不能超过暂停阈值")
        return self


class ProfileInput(StrictModel):
    parameters: Profile
    reason: str = Field(min_length=1, max_length=500)


class PlanSpec(StrictModel):
    symbol: Symbol
    entry: Positive
    trade_day: date | None = None
    risk_ratio: Rate | None = None
    mode: Literal["fixed", "turtle"] = "fixed"
    stop_multiple: Positive | None = None
    add_interval: Positive | None = None
    max_units: Units | None = None
    strategy: Note = ""
    tags: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=20)
    entry_reason: Note = ""
    exit_rule: Note = ""
    target: Positive | None = None


class PlanEdit(PlanSpec):
    revision: int = Field(ge=1)


class WatchDetails(StrictModel):
    reason: Note = ""
    entry_condition: Note = ""
    tags: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=20)
    note: Note = ""


class WatchInput(WatchDetails):
    symbol: Symbol


class WatchPatch(StrictModel):
    reason: Note | None = None
    entry_condition: Note | None = None
    tags: list[Annotated[str, Field(max_length=60)]] | None = Field(default=None, max_length=20)
    note: Note | None = None


class Position(StrictModel):
    symbol: Symbol
    industry: str = Field(min_length=1)
    capital: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
    cost_risk: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
    open_risk: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class ReferenceInstrument(StrictModel):
    symbol: Symbol
    name: str = Field(min_length=1)
    exchange: Literal["SH", "SZ"]
    board: str = Field(min_length=1)
    industry: str | None = None
    status: Literal["TRADING", "SUSPENDED", "ST", "DELISTING", "UNKNOWN"]
    actions_clear: bool
    verified_day: date
    source: str = Field(min_length=3)


class Check(BaseModel):
    name: str
    current: Decimal | int | str | None
    after: Decimal | int | str | None
    limit: Decimal | int | str | None
    status: Literal["PASS", "WARNING", "BLOCK"]
    reason: str
