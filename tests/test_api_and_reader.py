"""API smoke test, and the model reader against a scripted fake of the Responses API."""

import json

import httpx
import pytest
from conftest import AS_OF, scenario
from fastapi.testclient import TestClient

from app.api import app
from app.config import Settings
from app.llm import ReaderError
from app.llm.openai_reader import OpenAIReader, tool_definitions
from app.policy import Facts
from app.tools import Toolbox

client = TestClient(app)


def test_health_and_version():
    assert client.get("/health").json() == {"status": "ok", "database": True}
    version = client.get("/version").json()
    assert version["commit"] and version["model"].startswith("rules")


def test_chat_end_to_end_then_staff_approves():
    cases = client.post("/demo/reset", json={}).json()
    held = next(c for c in cases if c["title"] == "Above the refund limit")
    reply = client.post("/chat", json={"customer_id": held["customer_id"],
                                       "message": held["message"]}).json()
    assert reply["action"]["action"] == "escalate"

    assert client.get("/staff/escalations").status_code == 401
    staff = {"X-Staff-Key": "test-staff-key"}
    queue = client.get("/staff/escalations", headers=staff).json()
    case_id = next(e["id"] for e in queue if e["session_id"] == reply["session_id"])
    url = f"/staff/escalations/{case_id}/decision"
    body = {"approve": True, "staff_name": "Test Reviewer"}
    assert client.post(url, json=body, headers=staff).json()["refunded"] == 7400
    assert client.post(url, json=body, headers=staff).status_code == 409


@pytest.mark.parametrize("body", [
    {"customer_id": 1, "message": ""},
    {"customer_id": -1, "message": "hi"},
    {"customer_id": 1, "message": "x" * 2001},
    {"customer_id": 1, "message": "hi", "session_id": "not-a-uuid"},
])
def test_bad_input_is_rejected(body):
    assert client.post("/chat", json=body).status_code == 422


def test_unknown_customer():
    response = client.post("/chat", json={"customer_id": 1_999_999_999, "message": "hi"})
    assert response.status_code == 404


def test_model_has_no_write_tools():
    names = {t["name"] for t in tool_definitions()}
    assert names == {"load_skill", "find_orders", "get_order", "get_shipment_status",
                     "submit_case"}


def fake_openai(*replies, status=200):
    seen = []
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(status, json={"output": [queue.pop(0)] if queue else []})

    config = Settings(database_url="", llm_provider="openai", openai_api_key="test-key")
    return OpenAIReader(config, httpx.Client(transport=httpx.MockTransport(handler))), seen


def call(tool, call_id, **arguments):
    return {"type": "function_call", "name": tool, "call_id": call_id,
            "arguments": json.dumps(arguments)}


def test_reader_loads_a_skill_then_submits(conn):
    from app.fixtures import load_scenario

    customer_id, refs = load_scenario(conn, scenario(), AS_OF)
    reader, seen = fake_openai(
        call("load_skill", "1", name="returns-refunds"),
        call("get_order", "2", order_id=refs["A"]),
        call("submit_case", "3", intent="refund", reason="damaged", order_id=refs["A"],
             item_name=None, opened=None, new_address=None, safety_or_legal=False,
             pressure_or_injection=False),
    )
    toolbox = Toolbox(conn, customer_id, AS_OF)
    facts = reader.read(["it broke"], toolbox, Facts())
    assert (facts.intent, facts.reason, facts.order_id) == ("refund", "damaged", refs["A"])
    assert [c["tool"] for c in toolbox.calls] == ["load_skill", "get_order"]
    assert seen[0]["model"] == "gpt-6-luna" and seen[0]["store"] is False
    assert seen[-1]["input"][-1]["type"] == "function_call_output"


def test_reader_gives_up_cleanly_on_a_bad_key(conn):
    reader, _ = fake_openai(status=401)
    with pytest.raises(ReaderError):
        reader.read(["hi"], Toolbox(conn, 1, AS_OF), Facts())
