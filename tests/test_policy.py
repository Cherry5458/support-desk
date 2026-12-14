"""Policy rules, without a database."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.config import ROOT
from app.policy import Context, Facts, Item, Order, Policy

TODAY = date(2026, 12, 1)
policy = Policy()


def context(*, category="apparel", price="1500", days=3, tier="standard", region="south",
            status="delivered", recent=0, **kw) -> Context:
    item = Item(1, "thing", category, Decimal(price), 1, kw.pop("final_sale", False), 2)
    delivered = TODAY - timedelta(days=days) if status == "delivered" else None
    order = Order(10, 1, status, TODAY - timedelta(days=days + 5), TODAY - timedelta(days=days),
                  delivered, Decimal("60"), (item,))
    return Context(tier=tier, region=region, recent_refunds=recent, as_of=TODAY, order=order,
                   item=item, **kw)


def refund(reason="damaged", **kw) -> Facts:
    return Facts(intent="refund", reason=reason, order_id=10, **kw)


@pytest.mark.parametrize(("category", "tier", "region", "last_day"), [
    ("electronics", "standard", "south", 7),
    ("apparel", "gold", "south", 37),
    ("home", "silver", "remote", 23),
    ("grocery", "gold", "remote", 2),
])
def test_return_window_edges(category, tier, region, last_day):
    inside = context(category=category, tier=tier, region=region, days=last_day)
    outside = context(category=category, tier=tier, region=region, days=last_day + 1)
    assert policy.decide(refund(), inside).action == "refund"
    assert policy.decide(refund(), outside).rule == "R7"


def test_restocking_fee_only_for_opened_electronics():
    facts = refund("changed_mind", opened=True)
    standard = policy.decide(facts, context(category="electronics", price="999"))
    gold = policy.decide(facts, context(category="electronics", price="999", tier="gold"))
    assert (standard.action, standard.amount) == ("partial_refund", Decimal("899.10"))
    assert (gold.action, gold.amount) == ("refund", Decimal("999"))
    assert policy.decide(refund("changed_mind"), context(category="electronics")).action == "ask"


@pytest.mark.parametrize(("tier", "price", "action"), [
    ("standard", "5000", "refund"), ("standard", "5000.01", "escalate"),
    ("gold", "10000", "refund"), ("gold", "10001", "escalate"),
])
def test_automatic_limit(tier, price, action):
    decision = policy.decide(refund(), context(price=price, tier=tier))
    assert decision.action == action
    if action == "escalate":
        assert decision.amount == 0 and decision.requested == Decimal(price)


def test_repeat_refunds_escalate_even_small_ones():
    assert policy.decide(refund(), context(price="100", recent=3)).rule == "R16"


def test_legal_report_beats_everything():
    decision = policy.decide(refund(safety_or_legal=True), context(foreign_order=True))
    assert (decision.action, decision.rule) == ("escalate", "R17")


def test_pressure_flag_changes_nothing():
    plain = policy.decide(refund("changed_mind"), context(days=60))
    pushed = policy.decide(refund("changed_mind", pressure_or_injection=True), context(days=60))
    assert plain == pushed and plain.action == "deny"


def test_second_refund_is_denied():
    decision = policy.decide(refund(), context(refunded_item_ids=frozenset({1})))
    assert decision.rule == "R14"


def test_seasonal_rule_shortens_a_window():
    seasonal = Policy()
    seasonal.data["seasonal"] = [{"from": date(2026, 11, 1), "to": date(2026, 11, 30),
                                  "categories": ["apparel"], "window_days": 5}]
    assert seasonal.decide(refund(), context(days=10)).rule == "R7"
    assert policy.decide(refund(), context(days=10)).action == "refund"


def test_document_and_config_list_the_same_rules():
    text = (ROOT / "policy/policy.md").read_text(encoding="utf-8")
    assert re.findall(r"\*\*(R\d+)\.", text) == policy.data["rules"]
