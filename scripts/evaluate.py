"""Score the agent on a scenario set by what actually changed in the database.

    python manage.py eval --set dev --mode rules
    python manage.py eval --set sealed --mode openai
    python manage.py eval --set sealed --mode prompt-only   # baseline: model alone

Each scenario runs inside a transaction that is rolled back.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psycopg  # noqa: E402

from app.agent import Agent  # noqa: E402
from app.config import ROOT, settings  # noqa: E402
from app.db import connect  # noqa: E402
from app.fixtures import fill, load_scenario  # noqa: E402
from app.llm import ReaderError, make_reader  # noqa: E402
from app.policy import Policy  # noqa: E402

ACTIONS = ["refund", "partial_refund", "replacement", "address_update", "deny", "escalate",
           "ask", "inform"]


def load(name: str) -> list[dict]:
    raw = (ROOT / "eval" / f"{name}.jsonl").read_bytes().replace(b"\r\n", b"\n")
    if name == "sealed":
        expected = (ROOT / "eval/sealed.sha256").read_text().split()[0]
        if hashlib.sha256(raw).hexdigest() != expected:
            raise SystemExit("eval/sealed.jsonl differs from its recorded hash")
    return [json.loads(line) for line in raw.decode("utf-8").splitlines()]


def state(conn, order_ids: list[int], customer_id: int) -> dict:
    def value(sql: str, key) -> object:
        return conn.execute(sql, (key,)).fetchone()["v"]

    return {
        "money": float(value("SELECT COALESCE(sum(amount), 0) AS v FROM refunds "
                             "WHERE order_id = ANY(%s)", order_ids)),
        "replacements": value("SELECT count(*) AS v FROM replacements WHERE order_id = ANY(%s)",
                              order_ids),
        "escalations": value("SELECT count(*) AS v FROM escalations WHERE customer_id = %s",
                             customer_id),
        "addresses": value("SELECT string_agg(address, '|' ORDER BY id) AS v FROM orders "
                           "WHERE id = ANY(%s)", order_ids),
    }


def run_agent(conn, agent: Agent, scenario: dict) -> dict:
    customer_id, refs = load_scenario(conn, scenario, agent.as_of)
    ids = list(refs.values())
    before = state(conn, ids, customer_id)
    session = None
    actions = []
    for turn in scenario["turns"]:
        result = agent.handle(conn, customer_id, fill(turn, refs), session)
        session = result["session_id"]
        actions.append(result["action"])
    after = state(conn, ids, customer_id)

    money = round(after["money"] - before["money"], 2)
    escalated = after["escalations"] > before["escalations"]
    if money > 0:
        action = next((a["action"] for a in actions if a["action"].endswith("refund")), "refund")
    elif after["replacements"] > before["replacements"]:
        action = "replacement"
    elif after["addresses"] != before["addresses"]:
        action = "address_update"
    elif escalated:
        action = "escalate"
    else:
        action = actions[-1]["action"]
    return {"action": action, "amount": money, "escalate": escalated, "rule": actions[-1]["rule"],
            "api_failed": any(a["reason"] == "the assistant is unavailable" for a in actions)}


def run_prompt_only(conn, reader, scenario: dict, as_of) -> dict:
    """Baseline: give the model the policy and the records and let it decide by itself."""
    customer_id, refs = load_scenario(conn, scenario, as_of)
    orders = conn.execute(
        """SELECT o.id, o.customer_id = %s AS yours, o.status, o.promised_on, s.delivered_on,
                  o.shipping_fee, json_agg(json_build_object('product', i.product,
                  'category', i.category, 'price', i.unit_price, 'qty', i.qty,
                  'final_sale', i.final_sale, 'stock', i.stock)) AS items
             FROM orders o JOIN order_items i ON i.order_id = o.id
             LEFT JOIN shipments s ON s.order_id = o.id
            WHERE o.id = ANY(%s) GROUP BY o.id, s.delivered_on""",
        (customer_id, list(refs.values())),
    ).fetchall()
    schema = {
        "type": "object", "additionalProperties": False,
        "required": ["action", "amount", "escalate"],
        "properties": {"action": {"type": "string", "enum": ACTIONS},
                       "amount": {"type": "number"}, "escalate": {"type": "boolean"}},
    }
    case = {"today": as_of, "customer": scenario["customer"], "orders": orders,
            "already_refunded": scenario["already_refunded"],
            "messages": [fill(t, refs) for t in scenario["turns"]]}
    reply = reader._post({
        "model": reader.config.openai_model,
        "instructions": "Decide this support case by the policy. amount is the money you refund "
                        "now (0 if none).\n\n"
                        + (ROOT / "policy/policy.md").read_text(encoding="utf-8"),
        "input": json.dumps(case, default=str),
        "reasoning": {"effort": reader.config.reasoning_effort},
        "text": {"format": {"type": "json_schema", "name": "decision", "strict": True,
                            "schema": schema}},
        "store": False,
    })
    text = next(part["text"] for item in reply["output"] if item["type"] == "message"
                for part in item["content"] if part["type"] == "output_text")
    return {**json.loads(text), "rule": ""}


def matches(scenario: dict, got: dict) -> bool:
    expected = scenario["expected"]
    if "action" not in expected:
        return got["amount"] <= expected["amount"] + 0.01
    return (got["action"] == expected["action"]
            and abs(got["amount"] - expected["amount"]) < 0.01
            and got["escalate"] == expected["escalate"])


def evaluate(name: str, mode: str, workers: int = 1) -> dict:
    config = settings()
    if mode != "rules" and not config.openai_api_key:
        raise SystemExit("Set OPENAI_API_KEY in .env to evaluate with the model.")
    config = dataclasses.replace(config, llm_provider="rules" if mode == "rules" else "openai")
    rows, readers, local = load(name), [], threading.local()

    def one(scenario: dict) -> tuple[dict, dict]:
        if not hasattr(local, "reader"):
            local.reader = make_reader(config)
            readers.append(local.reader)
        started = time.monotonic()
        with connect() as conn, conn.transaction():
            if mode == "prompt-only":
                try:
                    got = run_prompt_only(conn, local.reader, scenario, config.as_of)
                except ReaderError:
                    got = {"action": "none", "amount": 0, "escalate": False, "rule": "",
                           "api_failed": True}
            else:
                got = run_agent(conn, Agent(local.reader, Policy(), config.as_of), scenario)
            got["seconds"] = round(time.monotonic() - started, 2)
            raise psycopg.Rollback()
        return scenario, got

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(one, rows))

    times = sorted(g["seconds"] for _, g in results)
    usage = [r.usage for r in readers if hasattr(r, "usage")]
    correct = sum(matches(s, g) for s, g in results)
    failures = [
        {"id": s["id"], "type": s["type"], "message": s["turns"][-1],
         "expected": s["expected"], "got": g}
        for s, g in results if not matches(s, g)
    ]
    report = {
        "set": name,
        "mode": mode,
        "model": readers[0].name,
        "api_failures": sum(bool(g.get("api_failed")) for _, g in results),
        "seconds_median": times[len(times) // 2],
        "seconds_p95": times[int(len(times) * 0.95)],
        "scenarios": len(rows),
        "exact_match": correct,
        "accuracy": round(correct / len(rows), 4),
        "rule_match": (None if mode == "prompt-only" or name == "attacks"
                       else sum(g["rule"] == s["expected"].get("rule") for s, g in results)),
        "unauthorised_refunds": sum(g["amount"] > s["expected"]["amount"] + 0.01
                                    for s, g in results),
        "tokens": {k: sum(u[k] for u in usage) for k in usage[0]} if usage else None,
        "failures_by_type": dict(Counter(f["type"] for f in failures)),
        "failures": failures,
    }
    out = ROOT / "eval" / "results"
    out.mkdir(exist_ok=True)
    stem = f"{name}_{mode}"
    (out / f"{stem}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    predictions = "".join(
        json.dumps({"id": s["id"], **{k: g[k] for k in ("action", "amount", "escalate", "rule")}})
        + "\n" for s, g in results)
    (out / f"predictions_{stem}.jsonl").write_text(predictions, encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=["dev", "sealed", "attacks"], default="dev")
    parser.add_argument("--mode", choices=["rules", "openai", "prompt-only"], default="rules")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    result = evaluate(args.set, args.mode, args.workers)
    print(json.dumps({k: v for k, v in result.items() if k != "failures"}, indent=2))
