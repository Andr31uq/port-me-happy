"""The real `anthropic` SDK with a mock HTTP transport (no network): checks the exact request body we send
and that the SDK's Message object (usage, stop_reason, content) is read correctly."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from analysis import extract
from db import db
from settings import settings

from .conftest import make_raw


@pytest.fixture(autouse=True)
def fixed_prices(monkeypatch):
    for kind, value in {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.1}.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)


def test_request_body_and_usage_through_the_sdk(conn):
    db.upsert_raw_mention(conn, make_raw("a", text="Orange nu are semnal la mine in sat"))
    conn.commit()
    seen: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        analysis = {
            "id": "m1", "is_relevant": True, "language": "ro", "emotion": "anger", "urgency": 3,
            "churn_intent": "none", "migration": {"from": None, "to": None, "status": "none"},
            "segment": "unknown", "life_stage": "unknown", "location_mentioned": None, "sarcasm": False,
            "summary": "Fără semnal Orange.", "confidence": 0.8,
            "opinions": [{"brand": "orange", "service": "mobile", "category": "network_quality",
                          "sentiment": -0.7, "driver": "NONE", "evidence": "nu are semnal la mine"}],
        }  # fmt: skip
        message = {
            "id": "msg_test", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": json.dumps({"analyses": [analysis]}, ensure_ascii=False)}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 120, "output_tokens": 300, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 6500},
        }  # fmt: skip
        return httpx2.Response(200, json=message)

    client = anthropic.AsyncAnthropic(
        api_key="test-key", max_retries=0, http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
    )
    report = asyncio.run(extract.run_extraction(conn, client=client, model="claude-sonnet-5-5", budget_usd=70.0))

    assert report.done == 1 and report.invalid_responses == 0
    body = seen[0]["body"]
    assert seen[0]["url"].endswith("/v1/messages")
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert body["model"] == "claude-sonnet-5-5"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"][-1]["role"] == "user"

    row = conn.execute("SELECT * FROM llm_usage").fetchone()
    assert (row["input_tokens"], row["output_tokens"], row["cache_read_tokens"], row["cache_write_tokens"]) == (
        120, 300, 0, 6500,
    )  # fmt: skip
    assert row["est_cost_usd"] == pytest.approx((120 * 2 + 300 * 10 + 6500 * 2.5) / 1_000_000)
    assert conn.execute("SELECT evidence FROM opinions").fetchone()[0] == "nu are semnal la mine"
