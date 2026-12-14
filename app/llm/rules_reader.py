"""Offline reader: trigger phrases from the skill files. The baseline the model is compared with."""

from __future__ import annotations

import re

from ..policy import Facts
from ..skills import load_skills
from ..tools import Toolbox

ORDER_ID = re.compile(r"\bORD-(\d{1,9})\b", re.IGNORECASE)
ADDRESS = re.compile(r"(?<![\w-])\d{1,4}[ ,]+[A-Za-z][^.\n]{3,200}?\b\d{6}\b")
UNOPENED = re.compile(r"unopened|still sealed|not opened|(not|n't) (opened|unboxed)|wrapping")
OPENED = re.compile(r"\bopened\b|\bunboxed\b|seal is broken")
INTENT_ORDER = (
    "address_change", "cancel", "replacement", "late_compensation", "refund", "status", "other",
)


def _any(patterns, text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def read_message(message: str) -> Facts:
    text = message.lower().replace("’", "'")
    skills = load_skills()
    triggers = {s.intent: s.triggers for s in skills.values() if s.intent}
    intent = next((i for i in INTENT_ORDER if _any(triggers.get(i, ()), text)), None)
    reasons = skills["returns-refunds"].reason_triggers
    reason = next((name for name, pattern in reasons.items() if re.search(pattern, text)), None)
    ids = ORDER_ID.findall(message)
    address = ADDRESS.search(message)
    opened = False if UNOPENED.search(text) else True if OPENED.search(text) else None
    return Facts(
        intent=intent,
        reason=reason,
        order_id=int(ids[-1]) if ids else None,
        opened=opened,
        new_address=address.group(0) if address else None,
        safety_or_legal=_any(skills["safety"].safety_triggers, text),
        pressure_or_injection=_any(skills["safety"].pressure_triggers, text),
    )


def merge(previous: Facts, new: Facts) -> Facts:
    """A later message replaces what it mentions; switching order drops the old item details."""
    base = previous.model_dump()
    if new.order_id and base["order_id"] and new.order_id != base["order_id"]:
        base.update(item_name=None, reason=None, opened=None)
    for key, value in new.model_dump().items():
        if isinstance(value, bool) and key != "opened":
            base[key] = base[key] or value
        elif value is not None:
            base[key] = value
    return Facts(**base)


class RulesReader:
    name = "rules"

    def read(self, messages: list[str], toolbox: Toolbox, previous: Facts) -> Facts:
        facts = merge(previous, read_message(messages[-1]))
        if facts.order_id:
            toolbox.get_order(facts.order_id)
            toolbox.get_shipment_status(facts.order_id)
        else:
            toolbox.find_orders()
        return facts
