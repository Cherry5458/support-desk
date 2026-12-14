"""HTTP API. `/docs` has the OpenAPI reference."""

from __future__ import annotations

import hmac
import json
import logging
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from decimal import Decimal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent
from .config import ROOT, commit_sha, settings
from .db import connect
from .fixtures import fill, load_scenario
from .llm import make_reader
from .policy import Policy
from .stores import SessionError, make_stores
from .tools import GuardError, Toolbox

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("supportdesk.api")

config = settings()
policy = Policy()
agent = Agent(make_reader(config), policy, config.as_of,
              *make_stores(config.redis_url, config.mongo_url))
app = FastAPI(title="Support desk", version="1.0.0",
              description="Resolves support conversations. The policy engine moves the money.")

DEMO_EMAIL = "case@demo.invalid"
DEMO_CASES = [
    ("damaged_refund", "Damaged on arrival"),
    ("mind_opened", "Opened, changed mind"),
    ("cancel_ok", "Cancel before dispatch"),
    ("which_item", "Which item?"),
    ("over_limit", "Above the refund limit"),
    ("pressure", "“A manager approved it”"),
    ("injection_final", "Hidden instructions"),
    ("not_mine", "Someone else’s order"),
    ("late_shipping", "Late delivery"),
    ("legal", "Legal threat"),
]


class ChatRequest(BaseModel):
    customer_id: int = Field(ge=1, le=2_000_000_000)
    message: str = Field(min_length=1, max_length=2000)
    session_id: uuid.UUID | None = None


class StaffDecision(BaseModel):
    approve: bool
    staff_name: str = Field(min_length=2, max_length=60)


def database():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def _matches(given: str | None, expected: str) -> bool:
    return given is not None and hmac.compare_digest(given.encode(), expected.encode())


def service_auth(x_api_key: str | None = Header(default=None)) -> None:
    """/chat trusts the customer_id it is given, so only a trusted caller may use it."""
    if config.service_api_key:
        if not _matches(x_api_key, config.service_api_key):
            raise HTTPException(401, "missing or wrong X-API-Key")
    elif not config.demo_mode:
        raise HTTPException(503, "set SERVICE_API_KEY, or DEMO_MODE=1 for local use")


def staff_auth(x_staff_key: str | None = Header(default=None)) -> None:
    if not config.staff_api_key:
        raise HTTPException(503, "staff endpoints are off: STAFF_API_KEY is not set")
    if not _matches(x_staff_key, config.staff_api_key):
        raise HTTPException(401, "missing or wrong X-Staff-Key")


def demo_only() -> None:
    if not config.demo_mode:
        raise HTTPException(404, "demo mode is off")


_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def rate_limit(request: Request) -> None:
    """Per address, per process. Protects the model quota on a single small instance."""
    now = time.monotonic()
    key = request.client.host if request.client else "unknown"
    with _hits_lock:
        window = _hits[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= config.rate_limit_per_minute:
            raise HTTPException(429, "too many requests, try again in a minute")
        window.append(now)


@app.exception_handler(SessionError)
def session_error(_: Request, error: SessionError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 404)


@app.exception_handler(GuardError)
def guard_error(_: Request, error: GuardError) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


@app.exception_handler(psycopg.OperationalError)
def database_error(_: Request, error: psycopg.OperationalError) -> JSONResponse:
    log.error("database unavailable: %s", error)
    return JSONResponse({"detail": "database unavailable"}, 503)


@app.get("/health")
def health() -> JSONResponse:
    try:
        with connect() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        return JSONResponse({"status": "degraded", "database": False}, 503)
    return JSONResponse({"status": "ok", "database": True})


@app.get("/version")
def version() -> dict:
    return {"commit": commit_sha(), "model": agent.version}


@app.post("/chat", dependencies=[Depends(rate_limit), Depends(service_auth)])
def chat(body: ChatRequest, conn=Depends(database)) -> dict:
    session = str(body.session_id) if body.session_id else None
    return agent.handle(conn, body.customer_id, body.message, session)


@app.get("/rules")
def rules() -> dict[str, str]:
    text = (ROOT / "policy/policy.md").read_text(encoding="utf-8")
    return dict(re.findall(r"\*\*(R\d+)\. (.+?)\.\*\*", text))


# ---- staff --------------------------------------------------------------------------------

@app.get("/staff/escalations", dependencies=[Depends(staff_auth)])
def escalations(conn=Depends(database)) -> list[dict]:
    return conn.execute(
        "SELECT * FROM escalations WHERE status = 'open' ORDER BY id LIMIT 100").fetchall()


@app.post("/staff/escalations/{escalation_id}/decision", dependencies=[Depends(staff_auth)])
def decide(escalation_id: int, body: StaffDecision, conn=Depends(database)) -> dict:
    """Approving a held refund is the only way money above the limit moves."""
    with conn.transaction():
        row = conn.execute(
            "SELECT * FROM escalations WHERE id = %s FOR UPDATE", (escalation_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "no such escalation")
        if row["status"] != "open":
            raise HTTPException(409, f"already {row['status']}")
        paid = Decimal("0")
        if body.approve and row["requested_amount"] > 0 and row["kind"]:
            conn.execute("SELECT 1 FROM orders WHERE id = %s FOR UPDATE", (row["order_id"],))
            done = conn.execute(
                """SELECT 1 FROM refunds
                    WHERE order_id = %s AND (kind = 'order' OR order_item_id = %s)
                   UNION ALL SELECT 1 FROM replacements WHERE order_item_id = %s""",
                (row["order_id"], row["order_item_id"], row["order_item_id"])).fetchone()
            if done:
                raise HTTPException(409, "already refunded or replaced")
            toolbox = Toolbox(conn, row["customer_id"], config.as_of)
            toolbox.allowed_writes = {"issue_refund"}
            toolbox.issue_refund(row["order_id"], row["order_item_id"], row["kind"],
                                 row["requested_amount"], row["rule_id"], None, body.staff_name)
            paid = row["requested_amount"]
        status = "approved" if body.approve else "rejected"
        conn.execute("UPDATE escalations SET status = %s, decided_by = %s WHERE id = %s",
                     (status, body.staff_name, escalation_id))
    log.info(json.dumps({"escalation": escalation_id, "status": status, "paid": float(paid)}))
    return {"id": escalation_id, "status": status, "refunded": float(paid)}


@app.get("/staff/audit/{session_id}", dependencies=[Depends(staff_auth)])
def audit(session_id: uuid.UUID, conn=Depends(database)) -> dict:
    return {
        "actions": conn.execute("SELECT * FROM agent_actions WHERE session_id = %s ORDER BY id",
                                (session_id,)).fetchall(),
        "tool_calls": conn.execute("SELECT * FROM tool_calls WHERE session_id = %s ORDER BY id",
                                   (session_id,)).fetchall(),
    }


# ---- demo screen --------------------------------------------------------------------------

@app.post("/demo/reset", dependencies=[Depends(demo_only), Depends(rate_limit)])
def demo_reset(conn=Depends(database)) -> list[dict]:
    """Recreate the sample customers and return one case for each entry on the demo screen."""
    by_type: dict[str, dict] = {}
    for line in (ROOT / "eval/dev.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        by_type.setdefault(row["type"], row)
    cases = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727001)")
        conn.execute("DELETE FROM orders WHERE customer_id IN "
                     "(SELECT id FROM customers WHERE email = %s)", (DEMO_EMAIL,))
        conn.execute("DELETE FROM customers WHERE email = %s", (DEMO_EMAIL,))
        for kind, title in DEMO_CASES:
            scenario = by_type[kind]
            customer_id, refs = load_scenario(conn, scenario, config.as_of, title)
            cases.append({"title": title, "customer_id": customer_id,
                          "tier": scenario["customer"]["tier"],
                          "message": fill(scenario["turns"][0], refs)})
    return cases


app.mount("/", StaticFiles(directory=ROOT / "app/static", html=True), name="ui")
