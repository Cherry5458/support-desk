"""One customer turn: read the case, decide with the policy, act, log, reply."""

from __future__ import annotations

import json
import logging
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from .config import commit_sha
from .llm import Reader, ReaderError
from .policy import Context, Decision, Facts, Item, Order, Policy
from .skills import by_intent, load_skills, reply_template
from .stores import MongoTranscripts, PostgresSessions, Sessions
from .tools import Toolbox

log = logging.getLogger("supportdesk.agent")
MAX_TURNS = 12


class Agent:
    def __init__(self, reader: Reader, policy: Policy, as_of: date,
                 sessions: Sessions | None = None,
                 transcripts: MongoTranscripts | None = None) -> None:
        self.reader = reader
        self.policy = policy
        self.as_of = as_of
        self.sessions = sessions or PostgresSessions()
        self.transcripts = transcripts

    @property
    def version(self) -> str:
        return f"{self.reader.name};policy-{self.policy.version}"

    def handle(self, conn: psycopg.Connection, customer_id: int, message: str,
               session_id: str | None = None) -> dict:
        session_id, history, stored = self.sessions.load(conn, customer_id, session_id)
        messages = [*history, message][-MAX_TURNS:]
        previous = Facts(**stored)
        toolbox = Toolbox(conn, customer_id, self.as_of)

        # The model call happens outside the transaction so no row is locked while waiting.
        failure = None
        try:
            facts = self.reader.read(messages, toolbox, previous)
        except ReaderError as error:
            log.error("reader failed: %s", error)
            facts, failure = previous, "the assistant is unavailable"

        with conn.transaction():
            order, foreign = self._resolve_order(conn, customer_id, facts, messages)
            ctx = self._context(conn, customer_id, order, foreign, facts, messages)
            if failure:
                decision = Decision("escalate", "R20", failure, escalate=True)
            else:
                decision = self.policy.decide(facts, ctx)
            self._execute(toolbox, session_id, facts, ctx, decision)
            reply = self._reply(facts, ctx, decision)
            self._log(conn, session_id, customer_id, ctx.order, decision, toolbox)
        log.info(json.dumps({"session": session_id, "action": decision.action,
                             "rule": decision.rule, "amount": float(decision.amount)}))
        self.sessions.save(conn, session_id, customer_id, messages, facts.model_dump())
        result = {
            "session_id": session_id,
            "reply": reply,
            "action": {
                "action": decision.action,
                "amount": float(decision.amount),
                "escalate": decision.escalate,
                "rule": decision.rule,
                "reason": decision.reason,
                "order_id": ctx.order.id if ctx.order else None,
            },
            "pressure_detected": facts.pressure_or_injection,
            "tool_calls": toolbox.calls,
            "version": {"commit": commit_sha(), "model": self.version},
        }
        if self.transcripts:
            self.transcripts.append({**result, "customer_id": customer_id, "message": message})
        return result

    # ---- records ----------------------------------------------------------------------

    def _resolve_order(self, conn, customer_id: int, facts: Facts, messages: list[str]):
        """Return (order, belongs_to_someone_else). Locks the order row."""
        order_id = facts.order_id
        if order_id is None:
            rows = conn.execute(
                """SELECT o.id, array_agg(i.product) AS products FROM orders o
                     JOIN order_items i ON i.order_id = o.id
                    WHERE o.customer_id = %s GROUP BY o.id""",
                (customer_id,),
            ).fetchall()
            text = " ".join(messages).lower()
            named = [r["id"] for r in rows if any(p.lower() in text for p in r["products"])]
            matches = named or [r["id"] for r in rows]
            if len(matches) != 1:
                return None, False
            order_id = matches[0]
        row = conn.execute("SELECT * FROM orders WHERE id = %s FOR UPDATE", (order_id,)).fetchone()
        if row is None:
            return None, False
        if row["customer_id"] != customer_id:
            return None, True
        items = tuple(
            Item(id=r["id"], product=r["product"], category=r["category"],
                 unit_price=r["unit_price"], qty=r["qty"], final_sale=r["final_sale"],
                 stock=r["stock"])
            for r in conn.execute(
                "SELECT * FROM order_items WHERE order_id = %s ORDER BY id", (order_id,))
        )
        shipment = conn.execute(
            "SELECT status, delivered_on FROM shipments WHERE order_id = %s", (order_id,)
        ).fetchone()
        return Order(
            id=row["id"], customer_id=customer_id, status=row["status"],
            placed_on=row["placed_on"], promised_on=row["promised_on"],
            delivered_on=shipment["delivered_on"] if shipment else None,
            shipping_fee=row["shipping_fee"], items=items,
        ), False

    @staticmethod
    def _resolve_item(order: Order | None, facts: Facts, messages: list[str]) -> Item | None:
        if order is None:
            return None
        if len(order.items) == 1:
            return order.items[0]
        texts = [facts.item_name or "", *reversed(messages)]
        for text in texts:
            found = [i for i in order.items if i.product.lower() in text.lower()]
            if len(found) == 1:
                return found[0]
        return None

    def _context(self, conn, customer_id, order, foreign, facts, messages) -> Context:
        customer = conn.execute(
            "SELECT tier, region FROM customers WHERE id = %s", (customer_id,)).fetchone()
        within = self.policy.data["repeat_refunds"]["within_days"]
        recent = conn.execute(
            "SELECT count(*) AS n FROM refunds "
            "WHERE customer_id = %s AND created_on > %s::date - %s",
            (customer_id, self.as_of, within),
        ).fetchone()["n"]
        refunds, replaced = [], []
        if order:
            refunds = conn.execute(
                "SELECT order_item_id, kind FROM refunds WHERE order_id = %s", (order.id,)
            ).fetchall()
            replaced = conn.execute(
                "SELECT order_item_id FROM replacements WHERE order_id = %s", (order.id,)
            ).fetchall()
        return Context(
            tier=customer["tier"], region=customer["region"], recent_refunds=recent,
            as_of=self.as_of, order=order, foreign_order=foreign,
            item=self._resolve_item(order, facts, messages),
            refunded_item_ids=frozenset(r["order_item_id"] for r in refunds if r["order_item_id"]),
            refunded_kinds=frozenset(r["kind"] for r in refunds),
            replaced_item_ids=frozenset(r["order_item_id"] for r in replaced),
        )

    # ---- act, reply, log --------------------------------------------------------------

    def _execute(self, toolbox: Toolbox, session_id: str, facts: Facts, ctx: Context,
                 d: Decision) -> None:
        skill = by_intent(facts.intent)
        own = skill.tools if skill else ()
        toolbox.allowed_writes = set(load_skills()["safety"].tools) | set(own)
        order_id = ctx.order.id if ctx.order else None
        if d.action in ("refund", "partial_refund"):
            limit = Decimal(self.policy.data["auto_refund_limit"][ctx.tier])
            toolbox.issue_refund(order_id, d.item_id if d.kind == "item" else None, d.kind,
                                 d.amount, d.rule, limit)
        elif d.action == "replacement":
            toolbox.create_replacement(order_id, d.item_id, d.rule)
        elif d.action == "address_update":
            toolbox.update_address(order_id, facts.new_address)
        elif d.action == "escalate":
            item_id = ctx.item.id if ctx.item else None
            kind = d.kind or ("item" if item_id else None)
            toolbox.escalate_to_human(session_id, order_id, item_id if kind == "item" else None,
                                      kind, d.requested, d.rule)

    def _reply(self, facts: Facts, ctx: Context, d: Decision) -> str:
        order, item = ctx.order, ctx.item
        values = {
            "order": f"ORD-{order.id}" if order else "that order",
            "item": item.product if item else "item",
            "amount": f"{d.amount:,.2f}".removesuffix(".00"),
            "why": d.reason,
            "status": order.status if order else "",
            "promised": f"{order.promised_on:%d %b %Y}" if order else "",
            "address": facts.new_address or "",
        }
        key = d.rule if d.action == "deny" else d.reason
        return reply_template(facts.intent, d.action, key).format(**values)

    def _log(self, conn, session_id, customer_id, order, d: Decision, toolbox: Toolbox) -> None:
        action = conn.execute(
            """INSERT INTO agent_actions (session_id, customer_id, order_id, action, amount,
                                          escalate, rule_id, reason, version)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, created_at""",
            (session_id, customer_id, order.id if order else None, d.action, d.amount,
             d.escalate, d.rule, d.reason, self.version),
        ).fetchone()
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO tool_calls (session_id, action_id, action_created_at, seq, tool,
                                           args, result, ok)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                [(session_id, action["id"], action["created_at"], n, c["tool"], Jsonb(c["args"]),
                  Jsonb(c["result"]), c["ok"]) for n, c in enumerate(toolbox.calls, 1)],
            )
