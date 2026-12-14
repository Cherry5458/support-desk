"""Redis sessions, Mongo transcripts (in-memory stand-ins) and the partitioned audit log."""

import fakeredis
import mongomock
import pytest
from conftest import AS_OF, scenario

from app.agent import Agent
from app.fixtures import fill, load_scenario
from app.llm.rules_reader import RulesReader
from app.policy import Policy
from app.stores import SESSION_SECONDS, MongoTranscripts, RedisSessions, SessionError


def test_redis_sessions_expire_and_stay_with_their_customer(conn):
    client = fakeredis.FakeRedis()
    agent = Agent(RulesReader(), Policy(), AS_OF, sessions=RedisSessions(client))
    customer_id, refs = load_scenario(conn, scenario(), AS_OF)
    session = agent.handle(conn, customer_id, fill("Where is order {A}?", refs))["session_id"]
    assert 0 < client.ttl(f"session:{session}") <= SESSION_SECONDS
    second = agent.handle(conn, customer_id, "It arrived damaged, refund it.", session)
    assert second["action"]["action"] == "refund"
    with pytest.raises(SessionError):
        agent.handle(conn, customer_id + 1, "hello", session)


def test_transcript_is_stored_with_its_tool_calls(conn):
    collection = mongomock.MongoClient().db.transcripts
    agent = Agent(RulesReader(), Policy(), AS_OF, transcripts=MongoTranscripts(collection))
    customer_id, refs = load_scenario(conn, scenario(), AS_OF)
    session = agent.handle(conn, customer_id, fill("Where is order {A}?", refs))["session_id"]
    stored = collection.find_one({"session_id": session})
    assert stored["action"]["action"] == "inform" and stored["tool_calls"]


def test_transcript_store_failure_does_not_fail_the_turn(conn):
    class Down:
        def create_index(self, *args, **kwargs):
            pass

        def insert_one(self, document):
            raise ConnectionError("mongo is down")

    agent = Agent(RulesReader(), Policy(), AS_OF, transcripts=MongoTranscripts(Down()))
    customer_id, refs = load_scenario(conn, scenario(), AS_OF)
    assert agent.handle(conn, customer_id, fill("Where is order {A}?", refs))["reply"]


def test_audit_log_is_partitioned_by_month(conn):
    kind = conn.execute(
        "SELECT relkind FROM pg_class WHERE oid = 'agent_actions'::regclass").fetchone()
    assert kind["relkind"] == "p"
    plan = conn.execute(
        "EXPLAIN SELECT * FROM agent_actions "
        "WHERE created_at >= '2026-12-01' AND created_at < '2027-01-01'").fetchall()
    text = " ".join(r["QUERY PLAN"] for r in plan)
    assert "agent_actions_2026_12" in text and "agent_actions_2026_11" not in text
