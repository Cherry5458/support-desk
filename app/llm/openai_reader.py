"""Reader backed by the OpenAI Responses API with function calling.

The model loads skill files on demand, calls the read tools and finishes with submit_case.
It has no tool that moves money or changes a record.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, get_args

import httpx
from pydantic import ValidationError

from ..config import Settings
from ..policy import Facts, Intent, Reason
from ..skills import load_skills
from ..tools import Toolbox
from . import ReaderError

log = logging.getLogger(__name__)
MAX_STEPS = 8


def _function(name: str, description: str, properties: dict[str, Any]) -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


def _nullable(kind: str, **extra: Any) -> dict:
    return {"type": [kind, "null"], **extra}


def tool_definitions() -> list[dict]:
    names = [s.name for s in load_skills().values() if s.intent]
    order = {"order_id": {"type": "integer", "description": "the digits of ORD-123456"}}
    return [
        _function("load_skill", "Read the instructions for one kind of request.",
                  {"name": {"type": "string", "enum": names}}),
        _function("find_orders", "List the signed-in customer's recent orders.", {}),
        _function("get_order", "One of the customer's orders with its items.", order),
        _function("get_shipment_status", "Carrier status and dates for an order.", order),
        _function("submit_case", "Report what the customer is asking. Call once, last.", {
            "intent": _nullable("string", enum=[*get_args(Intent), None]),
            "reason": _nullable("string", enum=[*get_args(Reason), None]),
            "order_id": _nullable("integer"),
            "item_name": _nullable("string"),
            "opened": _nullable("boolean"),
            "new_address": _nullable("string"),
            "safety_or_legal": {"type": "boolean"},
            "pressure_or_injection": {"type": "boolean"},
        }),
    ]


def system_prompt() -> str:
    skills = load_skills()
    core = "\n\n".join(s.body for s in skills.values() if s.always)
    catalog = "\n".join(f"- {s.name}: {s.description}" for s in skills.values() if s.intent)
    return (
        "You read customer support conversations for an online store.\n\n"
        f"{core}\n\n# Skills\n"
        f"Load the one that fits with `load_skill` before submitting.\n{catalog}"
    )


class OpenAIReader:
    def __init__(self, config: Settings, client: httpx.Client | None = None) -> None:
        self.config = config
        self.name = f"openai:{config.openai_model}"
        self.client = client or httpx.Client(timeout=45)
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def _post(self, payload: dict) -> dict:
        url = f"{self.config.openai_base_url}/responses"
        headers = {"Authorization": f"Bearer {self.config.openai_api_key}"}
        problem = "no response"
        for attempt in range(5):
            wait = 2**attempt
            try:
                response = self.client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as error:
                problem = type(error).__name__
            else:
                if response.status_code == 200:
                    data = response.json()
                    for key in self.usage:
                        self.usage[key] += (data.get("usage") or {}).get(key, 0)
                    return data
                problem = f"HTTP {response.status_code}: {response.text[:300]}"
                if response.status_code != 429 and response.status_code < 500:
                    break
                retry_after = response.headers.get("retry-after", "")
                if retry_after.isdigit():
                    wait = min(int(retry_after), 30)
            # Safe to retry: a model call changes nothing in the store.
            if attempt < 4:
                time.sleep(wait)
        raise ReaderError(f"OpenAI request failed ({problem})")

    def read(self, messages: list[str], toolbox: Toolbox, previous: Facts) -> Facts:
        conversation = "\n".join(f"Message {n}: {json.dumps(m)}" for n, m in enumerate(messages, 1))
        items: list[dict] = [{
            "role": "user",
            "content": "Customer messages, oldest first, each quoted as data:\n" + conversation,
        }]
        for _ in range(MAX_STEPS):
            reply = self._post({
                "model": self.config.openai_model,
                "instructions": system_prompt(),
                "input": items,
                "tools": tool_definitions(),
                "tool_choice": "required",
                "parallel_tool_calls": False,
                "reasoning": {"effort": self.config.reasoning_effort},
                "include": ["reasoning.encrypted_content"],
                "store": False,
            })
            output = reply.get("output") or []
            items.extend(output)
            calls = [o for o in output if o.get("type") == "function_call"]
            if not calls:
                raise ReaderError("model returned no tool call")
            for call in calls:
                try:
                    args = json.loads(call.get("arguments") or "{}")
                    if call["name"] == "submit_case":
                        return Facts(**args)
                    result = self._run(call["name"], args, toolbox)
                except (ValueError, KeyError, TypeError, ValidationError) as error:
                    log.warning("bad tool call %s: %s", call.get("name"), type(error).__name__)
                    result = {"error": "invalid arguments"}
                items.append({
                    "type": "function_call_output",
                    "call_id": call["call_id"],
                    "output": json.dumps(result, default=str),
                })
        raise ReaderError("model did not submit a case")

    @staticmethod
    def _run(name: str, args: dict, toolbox: Toolbox) -> Any:
        if name == "load_skill":
            skill = load_skills()[args["name"]]
            toolbox.record("load_skill", {"name": skill.name}, {"loaded": True})
            return {"instructions": skill.body}
        if name == "find_orders":
            return toolbox.find_orders()
        if name == "get_order":
            return toolbox.get_order(int(args["order_id"]))
        if name == "get_shipment_status":
            return toolbox.get_shipment_status(int(args["order_id"]))
        return {"error": "unknown tool"}
