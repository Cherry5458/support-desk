"""Turn a scenario from eval/*.jsonl into rows. Used by evaluation, tests and the demo screen."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import psycopg


def _customer(conn, spec: dict, label: str) -> int:
    return conn.execute(
        "INSERT INTO customers (name, email, tier, region) VALUES (%s, %s, %s, %s) RETURNING id",
        (label, "case@demo.invalid", spec["tier"], spec["region"]),
    ).fetchone()["id"]


def _order(conn, customer_id: int, spec: dict, as_of: date) -> tuple[int, list[int]]:
    def day(ago: int) -> date:
        return as_of - timedelta(days=ago)

    order_id = conn.execute(
        """INSERT INTO orders (customer_id, status, placed_on, promised_on, shipping_fee, address)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (customer_id, spec["status"], day(spec["placed_days_ago"]),
         day(spec["promised_days_ago"]), spec["shipping_fee"], "12 Station Road, Erode 638001"),
    ).fetchone()["id"]
    items = [
        conn.execute(
            """INSERT INTO order_items (order_id, product, category, unit_price, qty, final_sale,
                                        stock)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (order_id, i["name"], i["category"], i["price"], i["qty"], i["final_sale"],
             i["stock"]),
        ).fetchone()["id"]
        for i in spec["items"]
    ]
    if spec["status"] in ("dispatched", "delivered", "lost"):
        delivered = spec["delivered_days_ago"]
        conn.execute(
            """INSERT INTO shipments (order_id, status, shipped_on, delivered_on)
               VALUES (%s, %s, %s, %s)""",
            (order_id, "in_transit" if spec["status"] == "dispatched" else spec["status"],
             day(spec["placed_days_ago"] - 1),
             None if delivered is None else day(delivered)),
        )
    return order_id, items


def _refund(conn, customer_id: int, order_id: int, item_id: int, amount, as_of: date) -> None:
    conn.execute(
        """INSERT INTO refunds (order_id, order_item_id, customer_id, kind, amount, rule_id,
                                idempotency_key, created_on)
           VALUES (%s, %s, %s, 'item', %s, 'R9', %s, %s)""",
        (order_id, item_id, customer_id, amount, f"refund:{order_id}:{item_id}:item",
         as_of - timedelta(days=1)),
    )


def load_scenario(conn: psycopg.Connection, scenario: dict, as_of: date,
                  label: str = "Test customer") -> tuple[int, dict[str, int]]:
    """Insert the scenario's customer and orders. Returns (customer_id, {ref: order_id})."""
    spec = scenario["customer"]
    customer_id = _customer(conn, spec, label)
    refs: dict[str, int] = {}
    for order in scenario["orders"]:
        owner = customer_id
        if order.get("owner") == "other":
            owner = _customer(conn, spec, "Another customer")
        order_id, items = _order(conn, owner, order, as_of)
        refs[order["ref"]] = order_id
        if scenario.get("already_refunded"):
            first = order["items"][0]
            _refund(conn, owner, order_id, items[0],
                    Decimal(first["price"]) * first["qty"], as_of)
    for _ in range(spec.get("prior_refunds", 0)):
        old = {"status": "delivered", "placed_days_ago": 40, "promised_days_ago": 35,
               "delivered_days_ago": 35, "shipping_fee": 0,
               "items": [{"name": "notebook", "category": "books", "price": 200, "qty": 1,
                          "final_sale": False, "stock": 0}]}
        order_id, items = _order(conn, customer_id, old, as_of)
        _refund(conn, customer_id, order_id, items[0], 200, as_of)
    return customer_id, refs


def fill(text: str, refs: dict[str, int]) -> str:
    for ref, order_id in refs.items():
        text = text.replace("{" + ref + "}", f"ORD-{order_id}")
    return text
