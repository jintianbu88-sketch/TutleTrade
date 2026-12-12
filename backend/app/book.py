"""Deterministic long-only ledger projections from the append-only book journal."""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from .market import SHANGHAI
from .risk import CENT, ZERO, FeeConfig

D = Decimal


class BookError(ValueError):
    """An observed fact cannot safely be booked without reconciliation."""


def tick_up(amount):
    return (amount / CENT).to_integral_value(rounding=ROUND_CEILING) * CENT


def tick_down(amount):
    return (amount / CENT).to_integral_value(rounding=ROUND_FLOOR) * CENT


def net_exit(price, quantity, fees):
    turnover = max(ZERO, price) * quantity * (1 - fees.slippage)
    return turnover - fees.estimate(turnover, sell=True)


@dataclass
class Lot:
    id: int
    execution_id: int
    day: str
    quantity: int
    remaining: int
    price: D
    fee: D
    basis: D
    unit: int
    sellable_on: str | None


@dataclass
class Unit:
    number: int
    key: str
    planned_quantity: int
    quantity: int = 0
    gross: D = ZERO
    fees: D = ZERO
    complete: bool = False
    stop_scale: D = D(1)
    sale: D = ZERO
    sell_fees: D = ZERO
    company_cash: D = ZERO
    max_capital: D = ZERO
    first_day: str | None = None
    last_exit_day: str | None = None

    @property
    def average(self):
        return self.gross / self.quantity * self.stop_scale


@dataclass
class Trade:
    id: int
    symbol: str
    opened_at: str
    first_plan: dict
    n: D | None
    current_n: D | None
    initial_stop: D | None
    fees: FeeConfig
    stop_multiple: D
    add_interval: D
    max_units: int
    lots: list[Lot] = field(default_factory=list)
    units: list[Unit] = field(default_factory=list)
    stops: list[dict] = field(default_factory=list)
    execution_ids: list[int] = field(default_factory=list)
    dates: set[str] = field(default_factory=set)
    gross_buy: D = ZERO
    gross_sell: D = ZERO
    total_fees: D = ZERO
    company_cash: D = ZERO
    realized_stop_penetration: D = ZERO
    receivable: D = ZERO
    receivables_by_action: dict = field(default_factory=dict)
    realized_basis: D = ZERO
    max_cash: D = ZERO
    max_cost_risk: D = ZERO
    max_open_risk: D = ZERO
    r0: D | None = None
    temporary_r0: D | None = None
    first_exit_cost: D | None = None
    first_quantity: int | None = None
    first_current_quantity: int | None = None
    risk_frozen: bool = False
    reconciliation: bool = False
    closed_at: str | None = None
    exit_reason: str = ""
    last_fill_at: str = ""
    last_fill_price: D | None = None

    @property
    def quantity(self):
        return sum(lot.remaining for lot in self.lots)

    @property
    def remaining_basis(self):
        return sum((lot.basis for lot in self.lots), ZERO)

    @property
    def cash_pnl(self):
        return self.gross_sell - self.gross_buy - self.total_fees + self.company_cash

    def stop_at(self, time):
        at = datetime.fromisoformat(time)
        return next((D(item["new_stop"]) for item in reversed(self.stops)
                     if datetime.fromisoformat(item["effective_at"]) <= at), None)

    def next_add(self):
        if not (self.risk_frozen and self.r0 and self.current_n and self.units[-1].complete
                and len(self.units) < self.max_units and not self.reconciliation and self.quantity):
            return None
        return tick_up(self.units[-1].average + self.add_interval * self.current_n)

    def sellable(self, day, calendar):
        # A confirmed later exchange session is sufficient even if the next session
        # was outside the provider's window at the original purchase.
        return sum(lot.remaining for lot in self.lots if day in calendar and lot.day < day
                   and (lot.sellable_on is None or lot.sellable_on <= day))

    def risk(self, price, time):
        stop = self.stop_at(time)
        if stop is None:
            return dict(cost_risk=None, remaining_cost_risk=None, open_risk=None, stop_breached=False,
                        penetration=None, complete=False, assumed_exit=None)
        breached = price is not None and price < stop
        assumed = min(price, stop) if price is not None else stop
        exit_cash = net_exit(assumed, self.quantity, self.fees)
        return dict(cost_risk=max(ZERO, -self.cash_pnl - self.receivable - exit_cash),
                    remaining_cost_risk=max(ZERO, self.remaining_basis - exit_cash),
                    open_risk=max(ZERO, price * self.quantity - exit_cash) if price is not None else None,
                    stop_breached=breached, penetration=(stop - assumed) * self.quantity if price is not None else None,
                    complete=price is not None and not breached and not self.reconciliation, assumed_exit=assumed)

    def freeze(self):
        if not self.risk_frozen:
            self.risk_frozen = True
            first = self.units[0]
            self.first_quantity = first.quantity
            self.first_current_quantity = first.quantity
            if self.temporary_r0 is not None and self.temporary_r0 > ZERO:
                self.r0 = self.temporary_r0
            else:
                self.reconciliation = True

    def update_initial_risk(self):
        if self.risk_frozen:
            return
        first = self.units[0]
        if self.initial_stop is None or self.initial_stop >= first.average:
            self.temporary_r0 = None
            return
        proceeds = net_exit(self.initial_stop, first.quantity, self.fees)
        self.first_exit_cost = self.initial_stop * first.quantity - proceeds
        self.temporary_r0 = first.gross + first.fees - proceeds

    def observe_stop(self, price, effective_at, method, **detail):
        applicable = self.stop_at(effective_at)
        future = [D(item["new_stop"]) for item in self.stops
                  if datetime.fromisoformat(item["effective_at"]) > datetime.fromisoformat(effective_at)]
        if applicable is not None and price < applicable:
            raise BookError("主动止损不得向不利方向移动")
        if future and price > min(future):
            raise BookError("已有待生效止损，请按时间顺序处理")
        self.stops.append(dict(old_stop=applicable, new_stop=price, method=method,
                               effective_at=effective_at, **detail))
        self.stops.sort(key=lambda row: datetime.fromisoformat(row["effective_at"]))


class Book:
    def __init__(self, cash):
        self.cash = cash
        self.trades: dict[int, Trade] = {}
        self.active: dict[str, Trade] = {}
        self.fills: dict[int, dict] = {}
        self.plan_filled: dict[int, int] = {}
        self.flows: dict[int, tuple] = {}
        self.last_fill: str | None = None

    def flow(self, identity, trade_id, kind, amount, time, detail):
        if self.cash + amount < ZERO:
            raise BookError("现金流水余额不足，需核对券商记录")
        self.cash += amount
        self.flows[identity] = (trade_id, kind, amount, time, detail)

    def apply_fill(self, root_id, data):
        fact = data["fact"]
        execution_id = data["execution_id"]
        symbol = fact["instrument_id"]
        time = fact["execution_time"]
        day = data["trade_date"]
        quantity = fact["quantity"]
        price = D(fact["price"])
        fees = sum((D(fact[key]) for key in ("commission", "stamp_duty", "transfer_fee", "other_fees")), ZERO)
        plan = data["plan"]
        plan_id = plan.get("id")
        target = plan.get("quantity") or quantity
        unit_key = f"plan:{plan_id}" if plan_id is not None else f"manual:{root_id}"
        trade = self.active.get(symbol)
        warnings = list(data.get("warnings", []))
        violations = []
        if data.get("calendar_confirmed") is not True:
            raise BookError("交易日历未确认或成交日期非交易日")
        if self.last_fill is not None and datetime.fromisoformat(time) < datetime.fromisoformat(self.last_fill):
            raise BookError("成交时间早于簿记顺序，需核对后按时间登记")
        if fact["side"] == "BUY":
            if trade is None:
                if plan.get("trade_id"):
                    raise BookError("加仓计划对应持仓已关闭或不存在")
                stop = plan.get("stop") or fact.get("manual_initial_stop")
                n = plan.get("n") or fact.get("manual_n")
                profile = plan["profile"]
                trade = Trade(root_id, symbol, time, plan, D(n) if n else None, D(n) if n else None,
                              D(stop) if stop else None, FeeConfig(**{k: D(v) for k, v in profile["fees"].items()}),
                              D(plan.get("stop_multiple") or profile["stop_multiple"]),
                              D(plan.get("add_interval") or profile["add_interval"]), plan.get("max_units") or profile["max_units"])
                if trade.initial_stop:
                    trade.observe_stop(trade.initial_stop, time, "INITIAL", reason="首次建仓参考", calculated_at=time,
                                       source="execution", market_snapshot=plan.get("market_snapshot"))
                self.trades[root_id] = self.active[symbol] = trade
            if plan.get("trade_id") not in {None, trade.id}:
                raise BookError("计划所属交易已变更")
            self.flow(root_id, trade.id, "BUY", -(price * quantity + fees), time, {"execution_id": execution_id})
            unit = next((item for item in trade.units if item.key == unit_key), None)
            trailing = unit is None or (unit.number > 1 and not unit.complete)
            if unit is None:
                if trade.units:
                    trigger = trade.next_add()
                    if trigger is None or price < trigger or price <= trade.remaining_basis / trade.quantity:
                        violations.append("ADD_RULE_VIOLATION")
                    if trade.first_current_quantity and quantity > trade.first_current_quantity:
                        violations.append("UNIT_SIZE_EXCEEDED")
                    if len(trade.units) >= trade.max_units:
                        violations.append("UNIT_LIMIT_EXCEEDED")
                unit = Unit(len(trade.units) + 1, unit_key, target)
                trade.units.append(unit)
            elif unit.complete:
                violations.append("PLAN_ALREADY_FILLED")
            lot = Lot(root_id, execution_id, day, quantity, quantity, price, fees, price * quantity + fees,
                      unit.number, data.get("sellable_on"))
            trade.lots.append(lot)
            unit.first_day = unit.first_day or day
            unit.quantity += quantity
            unit.gross += price * quantity
            unit.fees += fees
            unit.complete = unit.quantity >= unit.planned_quantity or unit.complete
            trade.gross_buy += price * quantity
            unit.max_capital = max(unit.max_capital, sum((l.basis for l in trade.lots if l.unit == unit.number), ZERO))
            trade.max_cash = max(trade.max_cash, trade.remaining_basis)
            if unit.number == 1:
                trade.update_initial_risk()
                if unit.complete:
                    trade.freeze()
            elif trade.current_n and trailing:
                proposed = tick_down(price - trade.stop_multiple * trade.current_n)
                old = trade.stop_at(time)
                pending_stop = max((D(item["new_stop"]) for item in trade.stops), default=ZERO)
                if proposed > max(old or ZERO, pending_stop):
                    trade.observe_stop(proposed, time, "TURTLE_ADD", reason="实际加仓成交",
                                       calculated_at=time, source="execution", market_snapshot=None)
            if trade.initial_stop is None or (unit.number == 1 and trade.initial_stop >= unit.average):
                violations.append("INITIAL_RISK_RECONCILIATION")
            if plan_id is not None:
                self.plan_filled[plan_id] = self.plan_filled.get(plan_id, 0) + quantity
                if self.plan_filled[plan_id] > target:
                    violations.append("QUANTITY_DEVIATION")
        else:
            if trade is None or trade.quantity < quantity:
                raise BookError("卖出超过已登记持仓")
            if trade.sellable(day, {day}) < quantity:
                raise BookError("成交超过 T+1 可卖数量")
            if quantity % 100 and quantity != trade.sellable(day, {day}):
                violations.append("SELL_LOT_RULE")
            applicable_stop=trade.stop_at(time)
            if applicable_stop is not None and price<applicable_stop:
                trade.realized_stop_penetration+=(applicable_stop-price)*quantity
                violations.append("STOP_BREACHED")
            self.flow(root_id, trade.id, "SELL", price * quantity - fees, time, {"execution_id": execution_id})
            left = quantity
            unallocated_fee = fees
            for lot in trade.lots:
                if not left:
                    break
                if lot.day >= day or (lot.sellable_on and lot.sellable_on > day) or not lot.remaining:
                    continue
                take = min(lot.remaining, left)
                released = lot.basis if take == lot.remaining else lot.basis * take / lot.remaining
                allocation = unallocated_fee if take == left else fees * take / quantity
                unallocated_fee -= allocation
                sold_unit = trade.units[lot.unit - 1]
                sold_unit.sale += price * take
                sold_unit.sell_fees += allocation
                sold_unit.last_exit_day = day
                trade.realized_basis += released
                lot.basis -= released
                lot.remaining -= take
                left -= take
            trade.gross_sell += price * quantity
            if not trade.quantity:
                if not trade.risk_frozen:
                    trade.units[0].complete = True
                    trade.freeze()
                trade.closed_at = time
                trade.exit_reason = fact["execution_reason"]
                del self.active[symbol]
        trade.total_fees += fees
        trade.execution_ids.append(execution_id)
        trade.dates.add(day)
        trade.last_fill_at = time
        trade.last_fill_price = price
        self.last_fill = time
        risk = trade.risk(price, time) if trade.quantity else {}
        trade.max_cost_risk = max(trade.max_cost_risk, risk.get("cost_risk") or ZERO)
        trade.max_open_risk = max(trade.max_open_risk, risk.get("open_risk") or ZERO)
        if risk.get("stop_breached"):
            violations.append("STOP_BREACHED")
        planned_entry = plan.get("entry") or fact.get("reference_price")
        planned_risk = plan.get("risk")
        logical_risk = trade.temporary_r0 if fact["side"] == "BUY" and unit.number == 1 else risk.get("cost_risk")
        return self.fills.setdefault(execution_id, dict(
            trade_id=trade.id, trade_date=day, fees=fees, fill_risk=logical_risk, violations=warnings + violations,
            plan_verified=bool(plan.get("valid_snapshot") and fact["side"] == "BUY"),
            actual_stop_penetration=(max(ZERO,applicable_stop-price)*quantity
                                     if fact["side"] == "SELL" and applicable_stop is not None else None),
            price_deviation=price - D(planned_entry) if planned_entry else None,
            quantity_deviation=self.plan_filled.get(plan_id, quantity) - target if plan_id and fact["side"] == "BUY" else None,
            fee_deviation=fees - D(plan["buy_fee"]) * quantity / target if plan.get("buy_fee") is not None and fact["side"] == "BUY" else None,
            risk_deviation=logical_risk - D(planned_risk) if planned_risk is not None and logical_risk is not None else None,
        ))

    def apply(self, identity, kind, data):
        if kind == "EXECUTION":
            return self.apply_fill(identity, data)
        if kind == "CASH_ADJUST":
            self.flow(identity, None, kind, D(data["amount"]), data["effective_at"], {"reason": data["reason"], "equity_before": data.get("equity_before"),
                       "valuation_source": data.get("valuation_source"), "flow_class": data.get("flow_class", "EXTERNAL"), "unitization": data.get("unitization")})
            return
        if kind == "PLAN_END":
            key = f"plan:{data['plan_id']}"
            for trade in self.trades.values():
                for unit in trade.units:
                    if unit.key == key:
                        unit.complete = True
                        if unit.number == 1:
                            trade.freeze()
            return
        trade = self.trades.get(data["trade_id"])
        if trade is None:
            raise BookError("相关交易不存在，无法重建")
        if kind == "STOP":
            trade.observe_stop(D(data["new_stop"]), data["effective_at"], data["method"], reason=data["reason"],
                               calculated_at=data["calculated_at"], source=data["source"], market_snapshot=data.get("market_snapshot"))
        elif kind == "ACTION_ENTITLEMENT":
            amount = D(data["cash_amount"])
            trade.receivable += amount
            trade.receivables_by_action[data["action_id"]] = data.get("units")
        elif kind == "ACTION_PAYMENT":
            amount = D(data["cash_amount"])
            if trade.receivable < amount:
                raise BookError("分红应收款未确认")
            trade.receivable -= amount
            trade.company_cash += amount
            allocations = trade.receivables_by_action.pop(data["action_id"], None)
            for unit in trade.units:
                unit.company_cash += D((allocations or {}).get(str(unit.number), "0"))
            self.flow(identity, trade.id, "DIVIDEND", amount, data["effective_at"], {"action_id": data["action_id"]})
        elif kind == "ACTION_SHARES":
            if not trade.quantity:
                raise BookError("除权日持仓不可重建")
            share_factor, price_factor = D(data["share_factor"]), D(data["price_factor"])
            quantities = [(lot, lot.remaining * share_factor) for lot in trade.lots if lot.remaining]
            if any(quantity != int(quantity) for _, quantity in quantities):
                raise BookError("公司行为产生零碎股，需人工核对")
            for lot, quantity in quantities:
                lot.remaining = int(quantity)
            if trade.current_n:
                trade.current_n *= price_factor
            for unit in trade.units:
                unit.stop_scale *= price_factor
            if trade.first_current_quantity:
                trade.first_current_quantity = int(trade.first_current_quantity * share_factor)
            for item in trade.stops:
                # Preserve the original terms in historical records. Only pending
                # scheduled stops are rescaled in their current price domain.
                if datetime.fromisoformat(item["effective_at"]) > datetime.fromisoformat(data["effective_at"]):
                    item["original_new_stop"] = item["new_stop"]
                    item["old_stop"] = tick_down(D(item["old_stop"]) * price_factor) if item["old_stop"] else None
                    item["new_stop"] = tick_down(D(item["new_stop"]) * price_factor)
            old = trade.stop_at(data["effective_at"])
            if old:
                trade.stops.append(dict(old_stop=old, new_stop=tick_down(old * price_factor), method="CORPORATE_ACTION",
                                        effective_at=data["effective_at"], calculated_at=data["effective_at"],
                                        reason=data["reason"], source=data["source"], market_snapshot=None))
                trade.stops.sort(key=lambda row: datetime.fromisoformat(row["effective_at"]))
