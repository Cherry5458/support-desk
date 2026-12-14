"""The store tools. Read tools are offered to the model; write tools run only on a Decision.

Each call is recorded so it can be written to the audit log with the action it belongs to.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import psycopg


class GuardError(RuntimeError):
    """A write was refused by a safety check."""


class Toolbox:
    def __init__(self, conn: psycopg.Connection, customer_id: int, as_of: date) -> None:
        self.conn = conn
        self.customer_id = customer_id
        self.as_of = as_of
        self.calls: list[dict] = []
        self.allowed_writes: set[str] = set()

    def record(self, tool: str, args: dict, result: Any, ok: bool = True) -> Any:
        self.calls.append({"tool": tool, "args": args, "result": result, "ok": ok})
        return result

    def _require(self, tool: str) -> None:
        if tool not in self.allowed_writes:
            self.record(tool, {}, {"error": "not allowed for this skill"}, ok=False)
            raise GuardError(f"{tool} is not allowed for this kind of case")

    # ---- reads: always limited to the signed-in customer ------------------------------

    def find_orders(self) -> list[dict]:
        rows = self.conn.execute(
            """SELECT o.id AS order_id, o.status, o.placed_on,
                      array_agg(i.product ORDER BY i.id) AS products
                 FROM (SELECT * FROM orders WHERE customer_id = %s
                        ORDER BY placed_on DESC LIMIT 10) o
                 JOIN order_items i ON i.order_id = o.id
                GROUP BY o.id, o.status, o.placed_on ORDER BY o.placed_on DESC""",
            (self.customer_id,),
        ).fetchall()
        result = [{**r, "placed_on": r["placed_on"].isoformat()} for r in rows]
        return self.record("find_orders", {}, result)

    def get_order(self, order_id: int) -> dict:
        rows = self.conn.execute(
            """SELECT o.status, o.placed_on, o.promised_on, o.shipping_fee,
                      i.product, i.category, i.unit_price, i.qty, i.final_sale
                 FROM orders o JOIN order_items i ON i.order_id = o.id
                WHERE o.id = %s AND o.customer_id = %s ORDER BY i.id""",
            (order_id, self.customer_id),
        ).fetchall()
        if not rows:
            return self.record("get_order", {"order_id": order_id}, {"error": "not found"}, False)
        head = rows[0]
        result = {
            "order_id": order_id,
            "status": head["status"],
            "placed_on": head["placed_on"].isoformat(),
            "promised_on": head["promised_on"].isoformat(),
            "shipping_fee": float(head["shipping_fee"]),
            "items": [
                {"product": r["product"], "category": r["category"], "qty": r["qty"],
                 "unit_price": float(r["unit_price"]), "final_sale": r["final_sale"]}
                for r in rows
            ],
        }
        return self.record("get_order", {"order_id": order_id}, result)

    def get_shipment_status(self, order_id: int) -> dict:
        row = self.conn.execute(
            """SELECT s.status, s.shipped_on, s.delivered_on
                 FROM shipments s JOIN orders o ON o.id = s.order_id
                WHERE s.order_id = %s AND o.customer_id = %s""",
            (order_id, self.customer_id),
        ).fetchone()
        result = (
            {k: v.isoformat() if isinstance(v, date) else v for k, v in row.items()}
            if row else {"status": "no shipment"}
        )
        return self.record("get_shipment_status", {"order_id": order_id}, result)

    # ---- writes: called by the agent with a policy decision ---------------------------

    def issue_refund(self, order_id: int, item_id: int | None, kind: str, amount: Decimal,
                     rule: str, limit: Decimal | None, approved_by: str | None = None) -> None:
        self._require("issue_refund")
        args = {"order_id": order_id, "kind": kind, "amount": float(amount), "rule": rule}
        if approved_by is None and (limit is None or amount > limit):
            self.record("issue_refund", args, {"error": "needs human approval"}, ok=False)
            raise GuardError("refund above the automatic limit needs human approval")
        key = f"refund:{order_id}:{item_id or '-'}:{kind}"
        row = self.conn.execute(
            """INSERT INTO refunds (order_id, order_item_id, customer_id, kind, amount, rule_id,
                                    idempotency_key, approved_by, created_on)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (idempotency_key) DO NOTHING RETURNING id""",
            (order_id, item_id, self.customer_id, kind, amount, rule, key, approved_by,
             self.as_of),
        ).fetchone()
        if row is None:
            self.record("issue_refund", args, {"error": "already refunded"}, ok=False)
            raise GuardError("this refund was already issued")
        if kind == "order":
            self.conn.execute(
                "UPDATE orders SET status = 'cancelled' WHERE id = %s AND status = 'placed'",
                (order_id,),
            )
        self.record("issue_refund", args, {"refund_id": row["id"]})

    def create_replacement(self, order_id: int, item_id: int, rule: str) -> None:
        self._require("create_replacement")
        stocked = self.conn.execute(
            "UPDATE order_items SET stock = stock - 1 WHERE id = %s AND order_id = %s "
            "AND stock > 0 RETURNING stock",
            (item_id, order_id),
        ).fetchone()
        if stocked is None:
            raise GuardError("out of stock")
        row = self.conn.execute(
            """INSERT INTO replacements (order_id, order_item_id, rule_id, created_on)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (order_item_id) DO NOTHING RETURNING id""",
            (order_id, item_id, rule, self.as_of),
        ).fetchone()
        if row is None:
            raise GuardError("this item was already replaced")
        self.record("create_replacement", {"order_id": order_id, "item_id": item_id},
                    {"replacement_id": row["id"]})

    def update_address(self, order_id: int, address: str) -> None:
        self._require("update_address")
        row = self.conn.execute(
            "UPDATE orders SET address = %s WHERE id = %s AND customer_id = %s "
            "AND status = 'placed' RETURNING id",
            (address, order_id, self.customer_id),
        ).fetchone()
        if row is None:
            raise GuardError("address can change only before dispatch")
        self.record("update_address", {"order_id": order_id, "address": address}, {"ok": True})

    def escalate_to_human(self, session_id: str, order_id: int | None, item_id: int | None,
                          kind: str | None, requested: Decimal, rule: str) -> None:
        self._require("escalate_to_human")
        row = self.conn.execute(
            """SELECT id FROM escalations WHERE customer_id = %s AND status = 'open'
                  AND order_id IS NOT DISTINCT FROM %s
                  AND order_item_id IS NOT DISTINCT FROM %s""",
            (self.customer_id, order_id, item_id),
        ).fetchone()
        if row is None:
            row = self.conn.execute(
                """INSERT INTO escalations (session_id, customer_id, order_id, order_item_id,
                                            kind, requested_amount, rule_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                (session_id, self.customer_id, order_id, item_id, kind, requested, rule),
            ).fetchone()
        self.record("escalate_to_human", {"order_id": order_id, "rule": rule},
                    {"escalation_id": row["id"]})
