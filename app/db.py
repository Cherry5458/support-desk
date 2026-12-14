"""PostgreSQL connections. Every query in this project is parameterised."""

from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .config import ROOT, settings


def connect(url: str | None = None) -> psycopg.Connection:
    return psycopg.connect(
        url or settings().database_url, row_factory=dict_row, autocommit=True, connect_timeout=5
    )


def run_sql_file(conn: psycopg.Connection, relative: str) -> None:
    conn.execute(Path(ROOT / relative).read_text(encoding="utf-8"))
