"""ask() through the real `anthropic` SDK with a mock HTTP transport (no network): checks the exact request
bodies of both calls (no temperature / tool_choice / thinking budget / prefill, structured output, cached
system prompt, explicit base URL) and that the SDK's Message objects are read correctly."""

import json

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from analysis import ask as ask_mod
from settings import settings

from .test_analysis_ask_sql import add_mention

MODEL = "claude-sonnet-5-5"


@pytest.fixture(autouse=True)
def chat_settings(monkeypatch):
    for kind, value in {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.1}.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)
    monkeypatch.setattr(settings, "chat_model", MODEL)
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(settings, "chat_budget_usd", 10.0)


def message(body: dict, payload: dict, usage: dict) -> dict:
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": body["model"],
        "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "stop_reason": "end_turn", "stop_sequence": None, "usage": usage,
    }  # fmt: skip


def test_request_bodies_and_usage_through_the_sdk(conn, db_path, monkeypatch):
    mid = add_mention(conn, "d1", text="digi mi-a marit pretul", brand="digi", category="pricing", sentiment=-0.7)
    seen: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        headers = {k.lower(): v for k, v in request.headers.items()}
        seen.append({"url": str(request.url), "headers": headers, "body": body})
        schema = body["output_config"]["format"]["schema"]
        if "sql" in schema["properties"]:
            payload = {"answerable": True, "sql": "SELECT mention_id, sentiment FROM v_opinions WHERE brand = 'digi'"}
            usage = {"input_tokens": 50, "output_tokens": 400, "cache_read_input_tokens": 0,
                     "cache_creation_input_tokens": 3000}  # fmt: skip
        else:
            payload = {"answer": "O opinie negativă despre Digi.", "chart": "table", "quote_ids": [mid]}
            usage = {"input_tokens": 700, "output_tokens": 120, "cache_read_input_tokens": 0,
                     "cache_creation_input_tokens": 0}  # fmt: skip
        return httpx2.Response(200, json=message(body, payload, usage))

    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-test-0123456789"))
    monkeypatch.setattr(settings, "claude_api_base_url", "https://claude.example.test")
    real_make = ask_mod.make_client

    def make_client_with_mock_transport():
        client = real_make()  # the production constructor: key and base URL from settings
        return client.with_options(
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)), max_retries=0
        )

    monkeypatch.setattr(ask_mod, "make_client", make_client_with_mock_transport)
    result = ask_mod.ask("Ce cred oamenii despre prețurile Digi?", db_path=db_path)

    assert result.rows == [[mid, -0.7]] and [q.mention_id for q in result.quotes] == [mid]
    assert len(seen) == 2
    for call in seen:
        body = call["body"]
        assert call["url"] == "https://claude.example.test/v1/messages"
        # the key from settings (SDK 2.x sends an explicit api_key as a Bearer token)
        assert "sk-ant-test-0123456789" in (call["headers"].get("x-api-key"), call["headers"].get("authorization", "")[7:])
        assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"}
        assert body["model"] == MODEL
        assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert [m["role"] for m in body["messages"]] == ["user"]  # no assistant prefill
        assert body["output_config"]["format"]["type"] == "json_schema"
        assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert seen[0]["body"]["output_config"]["effort"] == ask_mod.SQL_EFFORT
    assert seen[1]["body"]["output_config"]["effort"] == ask_mod.ANSWER_EFFORT
    assert seen[0]["body"]["system"][0]["text"] == ask_mod.sql_system_prompt()

    rows = conn.execute("SELECT * FROM llm_usage ORDER BY id").fetchall()
    assert [(r["input_tokens"], r["output_tokens"], r["cache_write_tokens"]) for r in rows] == [
        (50, 400, 3000), (700, 120, 0),
    ]  # fmt: skip
    assert rows[0]["est_cost_usd"] == pytest.approx((50 * 2 + 400 * 10 + 3000 * 2.5) / 1_000_000)
    assert {r["purpose"] for r in rows} == {"chat"}
