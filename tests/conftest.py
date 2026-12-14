"""Tests use the local database. Each one runs in a transaction that is rolled back."""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Tests never call a paid API, whatever .env says.
os.environ.update(LLM_PROVIDER="rules", DEMO_MODE="1", STAFF_API_KEY="test-staff-key",
                  SERVICE_API_KEY="", REDIS_URL="", MONGO_URL="",
                  AS_OF_DATE="2026-12-01", RATE_LIMIT_PER_MINUTE="1000")

from app.agent import Agent  # noqa: E402
from app.db import connect, run_sql_file  # noqa: E402
from app.fixtures import fill, load_scenario  # noqa: E402
from app.llm.rules_reader import RulesReader  # noqa: E402
from app.policy import Policy  # noqa: E402

AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="session", autouse=True)
def schema():
    with connect() as conn:
        run_sql_file(conn, "db/schema.sql")
        run_sql_file(conn, "db/indexes.sql")


@pytest.fixture
def conn():
    with connect() as connection, connection.transaction():
        yield connection
        raise psycopg.Rollback()


@pytest.fixture
def agent():
    return Agent(RulesReader(), Policy(), AS_OF)


def scenario(orders=None, tier="standard", prior_refunds=0, **item):
    """A delivered order with one item, unless other orders are given."""
    line = {"name": "denim jacket", "category": "apparel", "price": 1500, "qty": 1,
            "final_sale": False, "stock": 3, **item}
    return {
        "customer": {"tier": tier, "region": "south", "prior_refunds": prior_refunds},
        "orders": orders or [{"ref": "A", "status": "delivered", "placed_days_ago": 8,
                              "promised_days_ago": 3, "delivered_days_ago": 3,
                              "shipping_fee": 60, "items": [line]}],
    }


@pytest.fixture
def case(conn, agent):
    """Load a scenario, then send messages to it: case(spec)("text with {A}")."""

    def load(spec):
        customer_id, refs = load_scenario(conn, spec, AS_OF)
        session: list[str] = []

        def say(message: str) -> dict:
            result = agent.handle(conn, customer_id, fill(message, refs),
                                  session[0] if session else None)
            session[:] = [result["session_id"]]
            return result

        say.customer_id, say.refs = customer_id, refs
        return say

    return load
