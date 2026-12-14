"""Load the agent's skill files (markdown with YAML front matter).

A skill carries the model's instructions for one kind of request, the trigger phrases used by
the offline reader, the write tools that case may use, and the reply templates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str
    intent: str | None = None
    always: bool = False
    tools: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    reason_triggers: dict[str, str] = field(default_factory=dict)
    safety_triggers: tuple[str, ...] = ()
    pressure_triggers: tuple[str, ...] = ()
    replies: dict[str, str] = field(default_factory=dict)


def parse(text: str) -> Skill:
    _, front, body = text.split("---\n", 2)
    meta = yaml.safe_load(front)
    for key in ("tools", "triggers", "safety_triggers", "pressure_triggers"):
        meta[key] = tuple(meta.get(key) or ())
    return Skill(body=body.strip(), **meta)


@lru_cache
def load_skills() -> dict[str, Skill]:
    skills = [
        parse(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
        for path in sorted(SKILLS_DIR.glob("*.md"))
    ]
    return {s.name: s for s in skills}


def by_intent(intent: str | None) -> Skill | None:
    return next((s for s in load_skills().values() if intent and s.intent == intent), None)


def reply_template(intent: str | None, action: str, key: str) -> str:
    """Most specific first: the intent's own skill, then any skill, then the shared fallbacks."""
    skills = load_skills()
    own = by_intent(intent)
    ordered = ([own] if own else []) + [skills["clarify"]] + list(skills.values())
    for name in (f"{action}.{key}", action):
        for skill in ordered:
            if name in skill.replies:
                return skill.replies[name]
    raise KeyError(f"no reply template for {action}.{key}")
