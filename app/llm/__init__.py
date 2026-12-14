"""Readers turn a conversation into Facts. They can look things up, never change anything."""

from __future__ import annotations

from typing import Protocol

from ..config import Settings
from ..policy import Facts
from ..tools import Toolbox


class ReaderError(RuntimeError):
    pass


class Reader(Protocol):
    name: str

    def read(self, messages: list[str], toolbox: Toolbox, previous: Facts) -> Facts: ...


def make_reader(config: Settings) -> Reader:
    if config.llm_provider == "openai":
        from .openai_reader import OpenAIReader

        return OpenAIReader(config)
    from .rules_reader import RulesReader

    return RulesReader()
