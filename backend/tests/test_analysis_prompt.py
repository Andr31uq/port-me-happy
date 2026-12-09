"""Prompt v1 and request shape (no network)."""

import json

from analysis import extract, prompt
from db import db
from db.models import CATEGORIES, MentionAnalysis


def test_few_shot_outputs_are_valid_and_evidence_is_exact():
    assert 10 <= len(prompt.FEW_SHOT) <= 12
    for ex in prompt.FEW_SHOT:
        analysis = MentionAnalysis.model_validate(ex["output"])
        assert analysis.id == ex["input"]["id"]
        text = ex["input"]["text"]
        for op in analysis.opinions:
            assert op.evidence in text, (ex["input"]["id"], op.evidence)
        if analysis.location_mentioned:
            assert analysis.location_mentioned in text
        if not analysis.is_relevant:
            assert analysis.opinions == []


def test_system_prompt_is_stable_and_complete():
    first = prompt.system_prompt()
    prompt.system_prompt.cache_clear()
    second = prompt.system_prompt()
    assert first == second  # byte-identical: the cached prefix must not change between runs
    for key in CATEGORIES:
        assert key in first
    for brand in ("orange", "yoxo", "digi", "vodafone", "telekom"):
        assert f"- {brand}:" in first
    for driver in ("PUSH", "PULL", "STAY", "BARRIER", "NONE"):
        assert f"- {driver}:" in first
    assert "Never extract or estimate the author's age" in first


def test_user_message_carries_only_the_batch():
    payloads = [prompt.mention_payload("m1", {"id": "x", "source": "youtube", "text": "Orange e ok", "brand_hint": None})]
    msg = prompt.user_message(payloads)
    assert "<mentions>" in msg and '"id":"m1"' in msg and "Orange e ok" in msg
    assert "x" not in json.loads(msg.split("\n")[2])["id"]


def test_build_request_shape(monkeypatch):
    payloads = [prompt.mention_payload(f"m{i}", {"source": "youtube", "text": f"text {i}"}) for i in range(20)]
    req = extract.build_request("claude-sonnet-5-5", payloads)
    forbidden = {"temperature", "tool_choice", "thinking", "top_p", "top_k", "tools"}
    assert forbidden.isdisjoint(req)
    assert req["model"] == "claude-sonnet-5-5"
    assert req["max_tokens"] == 16_000
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert req["system"][0]["text"] == prompt.system_prompt()
    assert [m["role"] for m in req["messages"]] == ["user"]  # no assistant prefill
    assert req["output_config"]["effort"] == "low"
    assert req["output_config"]["format"]["type"] == "json_schema"


def test_output_schema_requires_every_field_and_has_no_default_hints():
    schema = extract.output_schema()
    mention = schema["$defs"]["MentionAnalysis"]
    assert set(mention["required"]) == set(mention["properties"])
    assert set(schema["$defs"]["Migration"]["required"]) == {"from", "to", "status"}
    assert "default" not in json.dumps(schema)
    assert "maximum: 5" in mention["properties"]["urgency"]["description"]


def test_max_tokens_cap():
    assert extract.max_tokens_for(1) == 2_700
    assert extract.max_tokens_for(100) == extract.MAX_TOKENS_CAP


def test_evidence_matching_ignores_diacritics_case_and_spacing():
    text_norm = db.normalize_text("La mine în Bacău nu prind  4G deloc")
    assert extract._evidence_ok("in Bacau nu prind 4g", text_norm)
    assert extract._evidence_ok("„nu prind 4G deloc”", text_norm)
    assert not extract._evidence_ok("nu am semnal", text_norm)
    assert not extract._evidence_ok("4g", text_norm)  # too short to prove anything
