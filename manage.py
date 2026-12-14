"""One entry point for set up, run, test and evaluate.

    python manage.py up        set up the database if needed, then serve on :8000
    python manage.py setup     start PostgreSQL, create schema, seed, index
    python manage.py serve | test | eval | explain | partitions | db-start | db-stop
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

PORT = 5440
# Kept outside the project so file sync tools never touch live database files.
DATA = Path(os.environ.get("PGDATA_DIR")
            or Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share"))
            / "supportdesk-pg")


def pg_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for path in sorted(Path("C:/Program Files").glob(f"PostgreSQL/*/bin/{name}.exe"), reverse=True):
        return str(path)
    raise SystemExit(f"{name} not found. Install PostgreSQL 15+ or use docker compose.")


def is_local() -> bool:
    from app.config import settings

    url = urlsplit(settings().database_url)
    return url.hostname == "127.0.0.1" and url.port == PORT


def db_start() -> None:
    if not is_local():
        return
    if not (DATA / "PG_VERSION").exists():
        DATA.mkdir(parents=True, exist_ok=True)
        # Trust auth is acceptable only because the server listens on 127.0.0.1.
        subprocess.run([pg_bin("initdb"), "-D", str(DATA), "-U", "postgres", "--auth=trust",
                        "-E", "UTF8"], check=True, stdout=subprocess.DEVNULL)
    status = subprocess.run([pg_bin("pg_ctl"), "-D", str(DATA), "status"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if status.returncode != 0:
        # The server keeps any pipe it inherits open, so send pg_ctl's output nowhere.
        subprocess.run([pg_bin("pg_ctl"), "-D", str(DATA), "-l", str(DATA / "server.log"),
                        "-o", f"-p {PORT} -h 127.0.0.1", "-w", "start"], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)

    import psycopg

    from app.config import settings

    admin = settings().database_url.rsplit("/", 1)[0] + "/postgres"
    with psycopg.connect(admin, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'supportdesk'").fetchone():
            conn.execute("CREATE DATABASE supportdesk")


def db_stop() -> None:
    subprocess.run([pg_bin("pg_ctl"), "-D", str(DATA), "stop", "-m", "fast"], check=False)


def seeded() -> bool:
    from app.db import connect

    with connect() as conn:
        if conn.execute("SELECT to_regclass('orders') AS t").fetchone()["t"] is None:
            return False
        return conn.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] > 0


def run(*args: str) -> None:
    sys.exit(subprocess.call([sys.executable, *args], cwd=ROOT))


def serve() -> None:
    os.environ.setdefault("DEMO_MODE", "1")
    run("-m", "uvicorn", "app.api:app", "--host", "127.0.0.1",
        "--port", os.environ.get("PORT", "8000"))


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "help"
    rest = sys.argv[2:]
    if command == "db-stop":
        db_stop()
        return
    if command not in ("up", "setup", "serve", "test", "eval", "explain", "partitions", "db-start"):
        print(__doc__)
        return
    db_start()
    if command == "setup":
        run("scripts/seed.py", *rest)
    if command == "up":
        if not seeded():
            subprocess.run([sys.executable, "scripts/seed.py"], cwd=ROOT, check=True)
        serve()
    if command == "serve":
        serve()
    if command == "test":
        run("-m", "pytest", "-q", *rest)
    if command == "eval":
        run("scripts/evaluate.py", *rest)
    if command == "explain":
        run("scripts/explain.py")
    if command == "partitions":
        run("scripts/partition_demo.py")


if __name__ == "__main__":
    main()
