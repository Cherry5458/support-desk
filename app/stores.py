"""Where session state and transcripts live.

Sessions: PostgreSQL by default, or Redis (key-value with expiry) when REDIS_URL is set.
Transcripts: MongoDB when MONGO_URL is set. They are a copy for reading; the audit record of
actions and tool calls stays in PostgreSQL, committed with the action itself.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Protocol

import psycopg
from psycopg.types.json import Jsonb

log = logging.getLogger("supportdesk.stores")
SESSION_SECONDS = 24 * 3600
TRANSCRIPT_DAYS = 90


class SessionError(ValueError):
    pass


State = tuple[str, list[str], dict]  # session id, messages, facts
NOT_FOUND = "session not found or expired"


class Sessions(Protocol):
    def load(self, conn: psycopg.Connection, customer_id: int, session_id: str | None) -> State: ...

    def save(self, conn: psycopg.Connection, session_id: str, customer_id: int,
             messages: list[str], facts: dict) -> None: ...


def _new_session(conn: psycopg.Connection, customer_id: int) -> str:
    if not conn.execute("SELECT 1 FROM customers WHERE id = %s", (customer_id,)).fetchone():
        raise SessionError("unknown customer")
    return str(uuid.uuid4())


class PostgresSessions:
    def load(self, conn, customer_id, session_id) -> State:
        if session_id is None:
            return _new_session(conn, customer_id), [], {}
        row = conn.execute(
            "SELECT messages, facts FROM sessions WHERE id = %s AND customer_id = %s "
            "AND expires_at > now()",
            (session_id, customer_id),
        ).fetchone()
        if row is None:
            raise SessionError(NOT_FOUND)
        return session_id, row["messages"], row["facts"]

    def save(self, conn, session_id, customer_id, messages, facts) -> None:
        conn.execute(
            """INSERT INTO sessions (id, customer_id, messages, facts, expires_at)
               VALUES (%s, %s, %s, %s, now() + make_interval(secs => %s))
               ON CONFLICT (id) DO UPDATE SET messages = EXCLUDED.messages,
                   facts = EXCLUDED.facts, expires_at = EXCLUDED.expires_at""",
            (session_id, customer_id, Jsonb(messages), Jsonb(facts), SESSION_SECONDS),
        )


class RedisSessions:
    def __init__(self, client) -> None:
        self.client = client

    def load(self, conn, customer_id, session_id) -> State:
        if session_id is None:
            return _new_session(conn, customer_id), [], {}
        raw = self.client.get(f"session:{session_id}")
        data = json.loads(raw) if raw else None
        if data is None or data["customer_id"] != customer_id:
            raise SessionError(NOT_FOUND)
        return session_id, data["messages"], data["facts"]

    def save(self, conn, session_id, customer_id, messages, facts) -> None:
        payload = {"customer_id": customer_id, "messages": messages, "facts": facts}
        self.client.set(f"session:{session_id}", json.dumps(payload), ex=SESSION_SECONDS)


class MongoTranscripts:
    def __init__(self, collection) -> None:
        self.collection = collection
        collection.create_index("session_id")
        collection.create_index("created_at", expireAfterSeconds=TRANSCRIPT_DAYS * 86400)

    def append(self, document: dict) -> None:
        try:
            self.collection.insert_one({**document, "created_at": datetime.now(UTC)})
        except Exception:  # the action is already committed; losing the copy must not fail it
            log.exception("could not store transcript for %s", document.get("session_id"))


def make_stores(redis_url: str, mongo_url: str) -> tuple[Sessions, MongoTranscripts | None]:
    sessions: Sessions = PostgresSessions()
    transcripts = None
    if redis_url:
        import redis

        sessions = RedisSessions(redis.Redis.from_url(redis_url, socket_timeout=3))
    if mongo_url:
        import pymongo

        client = pymongo.MongoClient(mongo_url, serverSelectionTimeoutMS=3000)
        transcripts = MongoTranscripts(client["supportdesk"]["transcripts"])
    return sessions, transcripts
