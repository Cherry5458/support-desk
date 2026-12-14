"""Settings, read from the environment (and a local .env file if present)."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DATABASE_URL = "postgresql://postgres@127.0.0.1:5440/supportdesk"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader. Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    database_url: str
    llm_provider: str
    openai_api_key: str = field(repr=False)
    openai_model: str = "gpt-6-luna"
    openai_base_url: str = "https://api.openai.com/v1"
    reasoning_effort: str = "low"
    as_of: date = date(2026, 12, 1)
    demo_mode: bool = False
    service_api_key: str = field(default="", repr=False)
    staff_api_key: str = field(default="", repr=False)
    rate_limit_per_minute: int = 30
    redis_url: str = field(default="", repr=False)
    mongo_url: str = field(default="", repr=False)


@lru_cache
def settings() -> Settings:
    load_dotenv()
    env = os.environ
    key = env.get("OPENAI_API_KEY", "")
    provider = env.get("LLM_PROVIDER") or ("openai" if key else "rules")
    if provider not in ("openai", "rules"):
        raise ValueError("LLM_PROVIDER must be 'openai' or 'rules'")
    if provider == "openai" and not key:
        raise ValueError("LLM_PROVIDER=openai needs OPENAI_API_KEY")
    return Settings(
        database_url=env.get("DATABASE_URL") or LOCAL_DATABASE_URL,
        llm_provider=provider,
        openai_api_key=key,
        openai_model=env.get("OPENAI_MODEL") or "gpt-6-luna",
        openai_base_url=(env.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        reasoning_effort=env.get("OPENAI_REASONING_EFFORT") or "low",
        # The synthetic data is dated around this day, so windows are computed against it.
        as_of=date.fromisoformat(env.get("AS_OF_DATE") or "2026-12-01"),
        demo_mode=env.get("DEMO_MODE") == "1",
        service_api_key=env.get("SERVICE_API_KEY", ""),
        staff_api_key=env.get("STAFF_API_KEY", ""),
        rate_limit_per_minute=int(env.get("RATE_LIMIT_PER_MINUTE") or 30),
        redis_url=env.get("REDIS_URL", ""),
        mongo_url=env.get("MONGO_URL", ""),
    )


@lru_cache
def commit_sha() -> str:
    for name in ("GIT_SHA", "RENDER_GIT_COMMIT"):
        if os.environ.get(name):
            return os.environ[name]
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
