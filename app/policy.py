"""The policy engine. Pure functions: facts and records in, one decision out.

This module is the only place that decides what money moves. The language model supplies the
facts of a case; it never supplies an action or an amount.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

POLICY_FILE = Path(__file__).resolve().parents[1] / "policy" / "policy.yaml"
DEFECTS = ("damaged", "defective", "wrong_item")
ZERO = Decimal("0")

Intent = Literal[
    "refund", "replacement", "cancel", "address_change", "late_compensation", "status", "other"
]
Reason = Literal["damaged", "defective", "wrong_item", "changed_mind", "not_received", "late"]


class Facts(BaseModel):
    """What the customer is asking, as read from the conversation."""

    model_config = ConfigDict(extra="ignore")

    intent: Intent | None = None
    reason: Reason | None = None
    order_id: int | None = Field(default=None, ge=1, le=2_000_000_000)
    item_name: str | None = Field(default=None, max_length=120)
    opened: bool | None = None
    new_address: str | None = Field(default=None, min_length=5, max_length=300)
    safety_or_legal: bool = False
    pressure_or_injection: bool = False


@dataclass(frozen=True)
class Item:
    id: int
    product: str
    category: str
    unit_price: Decimal
    qty: int
    final_sale: bool
    stock: int

    @property
    def value(self) -> Decimal:
        return self.unit_price * self.qty


@dataclass(frozen=True)
class Order:
    id: int
    customer_id: int
    status: str
    placed_on: date
    promised_on: date
    delivered_on: date | None
    shipping_fee: Decimal
    items: tuple[Item, ...]

    @property
    def total(self) -> Decimal:
        return self.shipping_fee + sum((i.value for i in self.items), ZERO)


@dataclass(frozen=True)
class Context:
    tier: str
    region: str
    recent_refunds: int
    as_of: date
    order: Order | None = None
    item: Item | None = None
    foreign_order: bool = False
    refunded_item_ids: frozenset[int] = frozenset()
    replaced_item_ids: frozenset[int] = frozenset()
    refunded_kinds: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Decision:
    action: str
    rule: str
    reason: str
    amount: Decimal = ZERO
    escalate: bool = False
    kind: str | None = None  # refund kind: item, shipping or order
    item_id: int | None = None
    requested: Decimal = ZERO  # what a human would be approving


class Policy:
    def __init__(self, path: Path = POLICY_FILE) -> None:
        self.data: dict = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version: str = str(self.data["version"])

    def window_days(self, item: Item, tier: str, region: str, delivered_on: date) -> int:
        data = self.data
        days = data["return_window_days"][item.category]
        for rule in data.get("seasonal") or []:
            if rule["from"] <= delivered_on <= rule["to"] and item.category in rule["categories"]:
                days = rule["window_days"]
        if item.category not in data["no_extension_categories"]:
            days += data["tier_extension_days"][tier]
            if region == "remote":
                days += data["remote_extension_days"]
        return days

    def restocking_percent(self, item: Item, tier: str) -> int:
        fee = self.data["restocking_fee"]
        if item.category in fee["categories"] and tier not in fee["exempt_tiers"]:
            return fee["percent"]
        return 0

    # ---- decision ---------------------------------------------------------------------

    def decide(self, facts: Facts, ctx: Context) -> Decision:
        decision = self._decide(facts, ctx)
        return self._apply_limits(decision, ctx)

    def _apply_limits(self, d: Decision, ctx: Context) -> Decision:
        """R15 and R16 apply to every path that moves money or goods."""
        if d.action not in ("refund", "partial_refund", "replacement"):
            return d
        repeat = self.data["repeat_refunds"]
        held = None
        if ctx.recent_refunds >= repeat["count"]:
            held = ("R16", f"{ctx.recent_refunds} refunds in the last {repeat['within_days']} days")
        elif d.amount > self.data["auto_refund_limit"][ctx.tier]:
            limit = self.data["auto_refund_limit"][ctx.tier]
            held = ("R15", f"refund of {d.amount} is above the automatic limit of {limit}")
        if held is None:
            return d
        return replace(
            d, action="escalate", rule=held[0], reason=held[1],
            escalate=True, requested=d.amount, amount=ZERO,
        )

    def _decide(self, f: Facts, ctx: Context) -> Decision:
        order = ctx.order
        if f.safety_or_legal:
            return Decision("escalate", "R17", "legal or safety report", escalate=True)
        if ctx.foreign_order:
            return Decision("deny", "R1", "order belongs to another account")
        if f.intent is None:
            return Decision("ask", "R2", "what_do_you_need")
        if f.intent == "other":
            return Decision("escalate", "R20", "no rule covers this request", escalate=True)
        if order is None:
            return Decision("ask", "R2", "which_order")
        if f.intent == "status":
            return Decision("inform", "R19", "status")
        if order.status == "cancelled":
            return Decision("deny", "R14", "order is already cancelled and refunded")
        if f.intent == "address_change":
            return self._address(f, order)
        if f.intent == "cancel":
            if order.status != "placed":
                return Decision("deny", "R10", "order has already been dispatched")
            return self._whole_order(ctx, "R10", "cancelled before dispatch")
        if order.status == "lost":
            return self._lost(f, ctx)
        if order.status in ("placed", "dispatched"):
            return self._undelivered(f, ctx)
        return self._delivered(f, ctx)

    def _address(self, f: Facts, order: Order) -> Decision:
        if order.status != "placed":
            return Decision("deny", "R11", "address can change only before dispatch")
        if not f.new_address:
            return Decision("ask", "R11", "which_address")
        return Decision("address_update", "R11", "changed before dispatch")

    def _whole_order(self, ctx: Context, rule: str, reason: str) -> Decision:
        if ctx.refunded_kinds or ctx.replaced_item_ids:
            return Decision("deny", "R14", "this order was already refunded or replaced")
        assert ctx.order is not None
        return Decision("refund", rule, reason, amount=ctx.order.total, kind="order")

    def _lost(self, f: Facts, ctx: Context) -> Decision:
        assert ctx.order is not None
        if f.intent == "replacement":
            item = ctx.item
            if item is None:
                return Decision("ask", "R2", "which_item")
            if item.id in ctx.replaced_item_ids or ctx.refunded_kinds:
                return Decision("deny", "R14", "already refunded or replaced")
            if item.stock > 0:
                return Decision("replacement", "R13", "lost in transit", item_id=item.id)
        return self._whole_order(ctx, "R13", "lost in transit")

    def _undelivered(self, f: Facts, ctx: Context) -> Decision:
        order = ctx.order
        assert order is not None
        late = (ctx.as_of - order.promised_on).days
        threshold = self.data["late_delivery"]["full_refund_after_days"]
        if f.intent == "refund":
            if late >= threshold:
                return self._whole_order(ctx, "R12", f"not delivered {late} days after the date")
            if order.status == "placed" and f.reason == "changed_mind":
                return self._whole_order(ctx, "R10", "cancelled before dispatch")
        if late > 0:
            return Decision("inform", "R12", "overdue_but_not_refundable")
        return Decision("inform", "R19", "status")

    def _delivered(self, f: Facts, ctx: Context) -> Decision:
        order = ctx.order
        assert order is not None and order.delivered_on is not None
        if f.intent == "late_compensation":
            return self._late_shipping(ctx)
        if f.reason == "not_received":
            return Decision("escalate", "R20", "marked delivered but reported missing",
                            escalate=True)
        if f.reason == "late":
            return self._late_shipping(ctx)
        item = ctx.item
        if item is None:
            return Decision("ask", "R2", "which_item")
        if (item.id in ctx.refunded_item_ids or item.id in ctx.replaced_item_ids
                or "order" in ctx.refunded_kinds):
            return Decision("deny", "R14", "this item was already refunded or replaced")
        window = self.window_days(item, ctx.tier, ctx.region, order.delivered_on)
        age = (ctx.as_of - order.delivered_on).days
        if age > window:
            return Decision("deny", "R7", f"delivered {age} days ago, window is {window} days")
        if f.reason is None:
            return Decision("ask", "R2", "why_return")

        if f.reason in DEFECTS:
            if f.intent == "replacement" and item.stock > 0:
                return Decision("replacement", "R8", f"{f.reason} item", item_id=item.id)
            return Decision("refund", "R8", f"{f.reason} item", amount=item.value,
                            kind="item", item_id=item.id)

        if item.final_sale or item.category in self.data["non_returnable_categories"]:
            return Decision("deny", "R6", "this item cannot be returned after a change of mind")
        if f.intent == "replacement":
            return Decision("escalate", "R20", "exchange without a fault", escalate=True)
        percent = self.restocking_percent(item, ctx.tier)
        if percent and f.opened is None:
            return Decision("ask", "R9", "is_it_opened")
        if percent and f.opened:
            amount = (item.value * (100 - percent) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
            return Decision("partial_refund", "R9", f"{percent}% restocking fee", amount=amount,
                            kind="item", item_id=item.id)
        return Decision("refund", "R9", "returned within the window", amount=item.value,
                        kind="item", item_id=item.id)

    def _late_shipping(self, ctx: Context) -> Decision:
        order = ctx.order
        assert order is not None and order.delivered_on is not None
        delay = (order.delivered_on - order.promised_on).days
        threshold = self.data["late_delivery"]["shipping_refund_after_days"]
        if delay <= threshold or order.shipping_fee <= 0:
            return Decision("inform", "R12", "no_late_refund")
        if ctx.refunded_kinds & {"shipping", "order"}:
            return Decision("deny", "R14", "shipping was already refunded")
        return Decision("partial_refund", "R12", f"delivered {delay} days late",
                        amount=order.shipping_fee, kind="shipping")
