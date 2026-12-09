"""extract.py with a fake Claude client (no network): validation, retry, split, evidence, budget, cost logging."""

import asyncio
import json
from types import SimpleNamespace

import anthropic
import pytest

from analysis import extract, prompt
from db import db
from settings import settings

from .conftest import make_raw

MODEL = "claude-sonnet-5-5"
PRICES = {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.1}


@pytest.fixture(autouse=True)
def fixed_prices(monkeypatch):
    for kind, value in PRICES.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)


# --- fake client ---------------------------------------------------------------


def batch_payloads(kwargs) -> list[dict]:
    content = kwargs["messages"][0]["content"]
    body = content.split("<mentions>\n", 1)[1].split("\n</mentions>", 1)[0]
    return [json.loads(line) for line in body.splitlines()]


def good_analysis(payload: dict, **overrides) -> dict:
    out = {
        "id": payload["id"], "is_relevant": True, "language": "ro", "emotion": "frustration", "urgency": 3,
        "churn_intent": "none", "migration": {"from": None, "to": None, "status": "none"},
        "segment": "unknown", "life_stage": "unknown", "location_mentioned": None, "sarcasm": False,
        "summary": "rezumat", "confidence": 0.8,
        "opinions": [{"brand": "orange", "service": "mobile", "category": "network_quality", "sentiment": -0.6,
                      "driver": "PUSH", "evidence": payload["text"][:20]}],
    }  # fmt: skip
    out.update(overrides)
    return out


def response(text: str, *, stop="end_turn", usage=(100, 50, 0, 0)):
    tin, tout, cread, cwrite = usage
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop,
        stop_details=None,
        usage=SimpleNamespace(
            input_tokens=tin, output_tokens=tout, cache_read_input_tokens=cread, cache_creation_input_tokens=cwrite
        ),
    )


def ok_response(kwargs, **usage_kw):
    analyses = [good_analysis(p) for p in batch_payloads(kwargs)]
    return response(json.dumps({"analyses": analyses}, ensure_ascii=False), **usage_kw)


class FakeMessages:
    def __init__(self, responder):
        self.responder = responder
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.responder(kwargs, len(self.calls))
        if isinstance(result, Exception):
            raise result
        return result


class FakeClient:
    def __init__(self, responder):
        self.messages = FakeMessages(responder)


TEXTS = [
    "Orange nu are semnal la mine in sat de o saptamana",
    "Digi mi-a marit pretul la internet fara sa anunte",
    "Vodafone call center nu raspunde deloc la telefon",
    "Am trecut la yoxo si aplicatia merge foarte bine",
]


def seed(conn, n=4, **overrides):
    ids = []
    for i in range(n):
        row = make_raw(f"c{i}", text=TEXTS[i % len(TEXTS)] + f" #{i}", created_at=f"2026-12-01T10:00:0{i}Z", **overrides)
        db.upsert_raw_mention(conn, row)
        ids.append(row["id"])
    conn.commit()
    return ids


def run(conn, client, **kw):
    kw.setdefault("model", MODEL)
    kw.setdefault("budget_usd", 70.0)
    return asyncio.run(extract.run_extraction(conn, client=client, **kw))


def statuses(conn):
    return {r["id"]: r["analysis_status"] for r in conn.execute("SELECT id, analysis_status FROM raw_mentions")}


def usage_rows(conn):
    return conn.execute("SELECT * FROM llm_usage ORDER BY id").fetchall()


# --- tests ---------------------------------------------------------------------


def test_valid_batch_is_saved(conn):
    ids = seed(conn, 4)
    client = FakeClient(lambda kw, n: ok_response(kw))
    report = run(conn, client, batch_size=20)

    assert len(client.messages.calls) == 1
    assert report.done == 4 and report.failed == 0 and report.still_pending == 0
    assert set(statuses(conn).values()) == {"done"}
    rows = conn.execute("SELECT * FROM analyses ORDER BY mention_id").fetchall()
    assert {r["mention_id"] for r in rows} == set(ids)  # batch refs m1.. mapped back to the real ids
    assert {r["prompt_version"] for r in rows} == {prompt.PROMPT_VERSION}
    assert {r["model"] for r in rows} == {MODEL}
    assert conn.execute("SELECT COUNT(*) FROM opinions").fetchone()[0] == 4
    assert len(usage_rows(conn)) == 1 and usage_rows(conn)[0]["purpose"] == "extract"


def test_model_comes_from_settings(conn, monkeypatch):
    seed(conn, 1)
    monkeypatch.setattr(settings, "extract_model", "claude-sonnet-test-from-env")
    client = FakeClient(lambda kw, n: ok_response(kw))
    asyncio.run(extract.run_extraction(conn, client=client, budget_usd=70.0))
    assert client.messages.calls[0]["model"] == "claude-sonnet-test-from-env"
    assert usage_rows(conn)[0]["model"] == "claude-sonnet-test-from-env"


def test_cost_logging_includes_cache_tokens(conn):
    seed(conn, 2)
    client = FakeClient(lambda kw, n: ok_response(kw, usage=(100, 50, 1000, 2000)))
    report = run(conn, client)
    row = usage_rows(conn)[0]
    assert (row["input_tokens"], row["output_tokens"], row["cache_read_tokens"], row["cache_write_tokens"]) == (
        100, 50, 1000, 2000,
    )  # fmt: skip
    expected = (100 * 2.0 + 50 * 10.0 + 1000 * 0.1 + 2000 * 2.5) / 1_000_000
    assert row["est_cost_usd"] == pytest.approx(expected)
    assert report.cost_usd == pytest.approx(expected)
    assert db.llm_spend_usd(conn, ["extract"]) == pytest.approx(expected)
    # per-mention share in analyses counts the cached tokens too
    assert conn.execute("SELECT input_tokens FROM analyses LIMIT 1").fetchone()[0] == (100 + 1000 + 2000) // 2


def test_invalid_output_then_retry_succeeds(conn):
    seed(conn, 3)
    client = FakeClient(lambda kw, n: response("{not json") if n == 1 else ok_response(kw))
    report = run(conn, client)
    assert len(client.messages.calls) == 2
    assert report.done == 3 and report.invalid_responses == 1
    assert len(usage_rows(conn)) == 2  # the unusable call is logged too


def test_schema_violation_counts_as_invalid(conn):
    seed(conn, 1)

    def responder(kw, n):
        if n == 1:
            bad = [good_analysis(p, urgency=9) for p in batch_payloads(kw)]  # outside 1..5
            return response(json.dumps({"analyses": bad}))
        return ok_response(kw)

    report = run(conn, FakeClient(responder))
    assert report.invalid_responses == 1 and report.done == 1


@pytest.mark.parametrize("stop", ["max_tokens", "refusal"])
def test_truncated_or_refused_is_invalid_but_logged(conn, stop):
    seed(conn, 1)
    client = FakeClient(lambda kw, n: ok_response(kw, stop=stop) if n == 1 else ok_response(kw))
    report = run(conn, client)
    assert report.invalid_responses == 1 and report.done == 1
    assert len(usage_rows(conn)) == 2


def test_repeated_failure_splits_then_marks_failed(conn):
    ids = seed(conn, 2)
    client = FakeClient(lambda kw, n: response("garbage"))
    report = run(conn, client)
    # batch of 2: 2 attempts, then each half (1 mention): 2 attempts each -> 6 calls
    assert len(client.messages.calls) == 6
    assert [len(batch_payloads(c)) for c in client.messages.calls] == [2, 2, 1, 1, 1, 1]
    assert report.failed == 2 and report.done == 0
    assert set(statuses(conn)[i] for i in ids) == {"failed"}
    assert conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 0  # nothing invented
    assert len(usage_rows(conn)) == 6


def test_split_isolates_the_poison_mention(conn):
    ids = seed(conn, 4)
    poison = TEXTS[2]

    def responder(kw, n):
        if any(p["text"].startswith(poison) for p in batch_payloads(kw)):
            return response("garbage")
        return ok_response(kw)

    report = run(conn, FakeClient(responder), batch_size=4)
    st = statuses(conn)
    assert st[ids[2]] == "failed"
    assert [st[i] for i in (ids[0], ids[1], ids[3])] == ["done"] * 3
    assert report.done == 3 and report.failed == 1


def test_omitted_mention_is_retried_alone(conn):
    seed(conn, 3)

    def responder(kw, n):
        payloads = batch_payloads(kw)
        if n == 1:
            payloads = payloads[:2]  # model skips the third mention
        return response(json.dumps({"analyses": [good_analysis(p) for p in payloads]}))

    client = FakeClient(responder)
    report = run(conn, client)
    assert [len(batch_payloads(c)) for c in client.messages.calls] == [3, 1]
    assert report.done == 3


def test_evidence_not_found_drops_only_that_opinion(conn):
    (mid,) = seed(conn, 1)

    def responder(kw, n):
        p = batch_payloads(kw)[0]
        a = good_analysis(p)
        a["opinions"] = [
            {"brand": "orange", "service": "mobile", "category": "network_quality", "sentiment": -0.7,
             "driver": "PUSH", "evidence": "nu are semnal la mine"},
            {"brand": "orange", "service": "mobile", "category": "pricing", "sentiment": -0.5,
             "driver": "PUSH", "evidence": "e prea scump"},  # invented: not in the text
            {"brand": "orange", "service": "mobile", "category": "network_quality", "sentiment": -0.7,
             "driver": "NONE", "evidence": "Orange nu are SEMNAL la mine în sat"},  # case/diacritics differ: ok
        ]  # fmt: skip
        return response(json.dumps({"analyses": [a]}, ensure_ascii=False))

    report = run(conn, FakeClient(responder))
    evidences = [r["evidence"] for r in conn.execute("SELECT evidence FROM opinions WHERE mention_id = ?", (mid,))]
    assert "e prea scump" not in evidences and len(evidences) == 2
    assert report.opinions_dropped == 1 and report.opinions_saved == 2


def test_non_romanian_is_not_relevant(conn):
    (mid,) = seed(conn, 1)
    client = FakeClient(
        lambda kw, n: response(json.dumps({"analyses": [good_analysis(p, language="en") for p in batch_payloads(kw)]}))
    )
    run(conn, client)
    row = conn.execute("SELECT is_relevant, language FROM analyses WHERE mention_id = ?", (mid,)).fetchone()
    assert (row["is_relevant"], row["language"]) == (0, "en")
    assert conn.execute("SELECT COUNT(*) FROM opinions").fetchone()[0] == 0


def test_migration_and_location_rules(conn):
    (mid,) = seed(conn, 1)  # text: "Orange nu are semnal la mine in sat de o saptamana #0"

    def responder(kw, n):
        p = batch_payloads(kw)[0]
        a = good_analysis(p, migration={"from": "orange", "to": "digi", "status": "none"}, location_mentioned="Bacău")
        return response(json.dumps({"analyses": [a]}, ensure_ascii=False))

    report = run(conn, FakeClient(responder))
    row = conn.execute("SELECT * FROM analyses WHERE mention_id = ?", (mid,)).fetchone()
    assert (row["migration_from"], row["migration_to"], row["migration_status"]) == (None, None, "none")
    assert row["location_mentioned"] is None and row["county"] is None  # "Bacău" is not in the text
    assert report.locations_dropped == 1


def test_county_from_text_and_from_store(conn):
    db.upsert_raw_mention(conn, make_raw("t1", text="La mine în Bacău Orange nu are semnal"))
    db.upsert_raw_mention(conn, make_raw("g1", source="google_maps", text="Magazin Orange ok, personal amabil",
                                         place_county="CJ"))
    conn.commit()

    def responder(kw, n):
        out = []
        for p in batch_payloads(kw):
            loc = "Bacău" if "Bacău" in p["text"] else None
            out.append(good_analysis(p, location_mentioned=loc))
        return response(json.dumps({"analyses": out}, ensure_ascii=False))

    run(conn, FakeClient(responder))
    counties = {r["mention_id"]: r["county"] for r in conn.execute("SELECT mention_id, county FROM analyses")}
    assert counties[db.mention_id("youtube", "t1")] == "BC"
    assert counties[db.mention_id("youtube", "g1")] == "CJ"


def test_budget_stop_before_any_call(conn):
    ids = seed(conn, 3)
    client = FakeClient(lambda kw, n: ok_response(kw))
    report = run(conn, client, budget_usd=0.0)
    assert client.messages.calls == []
    assert report.stopped == "budget" and report.still_pending == 3
    assert set(statuses(conn)[i] for i in ids) == {"pending"}


def test_budget_stop_after_spend_reaches_cap(conn):
    seed(conn, 6)
    # Each call costs ~$1 (100k output tokens at $10/M); the cap allows the first call only.
    client = FakeClient(lambda kw, n: ok_response(kw, usage=(0, 100_000, 0, 0)))
    # The next call's pessimistic reservation (~$0.01) would cross the cap, so the run stops cleanly.
    report = run(conn, client, batch_size=2, concurrency=1, budget_usd=1.005)
    assert len(client.messages.calls) == 1
    assert report.done == 2 and report.still_pending == 4 and report.stopped == "budget"
    assert db.llm_spend_usd(conn, ["extract"]) == pytest.approx(1.0)


def test_existing_eval_spend_counts_against_analysis_budget(conn):
    seed(conn, 1)
    db.log_llm_usage(conn, model=MODEL, purpose="eval", input_tokens=0, output_tokens=1_000_000)  # $10
    db.log_llm_usage(conn, model=MODEL, purpose="chat", input_tokens=0, output_tokens=10_000_000)  # chat budget
    client = FakeClient(lambda kw, n: ok_response(kw))
    report = run(conn, client, budget_usd=10.0)
    assert client.messages.calls == [] and report.stopped == "budget"


def _http_error(cls, status):
    import httpx2

    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=req), body=None)


def test_fatal_api_error_stops_and_keeps_pending(conn):
    ids = seed(conn, 4)
    client = FakeClient(lambda kw, n: _http_error(anthropic.BadRequestError, 400))
    report = run(conn, client, batch_size=2, concurrency=1)
    assert len(client.messages.calls) == 1
    assert report.stopped.startswith("fatal: HTTP 400")
    assert set(statuses(conn)[i] for i in ids) == {"pending"}
    assert usage_rows(conn) == []  # no response, no tokens


def test_transient_errors_leave_mentions_pending(conn):
    ids = seed(conn, 2)
    client = FakeClient(lambda kw, n: _http_error(anthropic.InternalServerError, 529))
    report = run(conn, client, batch_size=1, concurrency=1)
    assert report.failed == 0 and report.done == 0
    assert set(statuses(conn)[i] for i in ids) == {"pending"}
    assert len(report.errors) == 2


def test_limit_and_only_pending_candidates(conn):
    seed(conn, 4)
    db.upsert_raw_mention(conn, make_raw("skip", is_candidate=0, analysis_status="skipped", skip_reason="no_brand"))
    conn.commit()
    client = FakeClient(lambda kw, n: ok_response(kw))
    report = run(conn, client, limit=3)
    assert report.selected == 3
    sent = [p["text"] for c in client.messages.calls for p in batch_payloads(c)]
    assert len(sent) == 3 and all("test mention" not in t for t in sent)


def test_missing_price_fails_before_any_call(conn, monkeypatch):
    seed(conn, 1)
    monkeypatch.setattr(settings, "price_out_per_mtok_sonnet", None)
    client = FakeClient(lambda kw, n: ok_response(kw))
    with pytest.raises(Exception, match="PRICE_OUT_PER_MTOK_SONNET"):
        run(conn, client)
    assert client.messages.calls == []


def test_make_client_ignores_a_base_url_exported_by_the_shell(monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.invalid/v1")
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("test-key"))
    monkeypatch.setattr(settings, "claude_api_base_url", "https://api.anthropic.com")
    client = extract.make_client()
    assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
    assert client.max_retries == 4
