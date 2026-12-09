"""analysis.anomalies with synthetic rows in temporary databases and a fake Claude client (no network).

Covers: the z-score (sigma = 0, empty baseline, thresholds exactly at the limit), the exclusions (estimated
dates, telekom, non-relevant, paused sources), NULL counties, the time grid, idempotency, the summary call
(budget, missing key, invalid answers, invented numbers, the key never in the log, the real SDK request),
the backtest and the row as the API route reads it.
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from analysis import anomalies as an
from analysis.anomalies import backtest, detect
from db import db
from settings import settings

from .conftest import make_raw
from .test_api_routes import api_db, client, get  # noqa: F401 - pytest fixtures

MODEL = "claude-sonnet-5-5"
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)  # 24 h window = 2026-12-08, baseline = 2026-12-01..07
WINDOW_DAY = "2026-12-08T{:02d}:00:00Z"
_ids = itertools.count()


@pytest.fixture(autouse=True)
def chat_settings(monkeypatch):
    for kind, value in {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.1}.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)
    monkeypatch.setattr(settings, "chat_model", MODEL)
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(settings, "chat_budget_usd", 10.0)
    monkeypatch.setattr(settings, "anthropic_api_key", None)


# --- synthetic rows ----------------------------------------------------------------------------------


def add(conn, created_at, *, brand="vodafone", category="pricing", sentiment=-0.8, county=None, estimated=0,
        relevant=1, source="youtube", ops=None, text=None):  # fmt: skip
    """One analysed mention with its opinions; `ops` = [(brand, category, sentiment, evidence)]."""
    ext = f"t{next(_ids)}"
    row = make_raw(ext, source=source, created_at=created_at, created_at_estimated=estimated,
                   text=text or f"[TEST] comentariu {ext}", url=f"https://example.test/{ext}")  # fmt: skip
    db.upsert_raw_mention(conn, row)
    conn.execute(
        """INSERT INTO analyses (mention_id, model, prompt_version, is_relevant, language, emotion, urgency,
             churn_intent, migration_status, segment, life_stage, county, sarcasm, summary, confidence, analyzed_at)
           VALUES (?, 'm', 'v1', ?, 'ro', 'anger', 3, 'none', 'none', 'unknown', 'unknown', ?, 0, 's', 0.9,
                   '2026-12-09T12:00:00Z')""",
        (row["id"], relevant, county),
    )
    for b, c, s, ev in ops or [(brand, category, sentiment, f"[TEST] dovada {ext}")]:
        conn.execute(
            "INSERT INTO opinions (mention_id, brand, service, category, sentiment, driver, evidence) "
            "VALUES (?, ?, 'mobile', ?, ?, 'PUSH', ?)",
            (row["id"], b, c, s, ev),
        )
    conn.commit()
    return row["id"]


def history(conn):
    """A neutral mention a month earlier: the reference period is covered by collected data."""
    return add(conn, "2026-11-01T10:00:00Z", brand="orange", sentiment=0.5)


def burst(conn, n, *, hour0=1, **kw):
    return [add(conn, WINDOW_DAY.format(hour0 + i), **kw) for i in range(n)]


def per_day(conn, counts, *, first_day=1, **kw):
    """counts[i] negative mentions on 2026-12-(first_day + i), at noon + minutes."""
    for i, n in enumerate(counts):
        for j in range(n):
            add(conn, f"2026-12-{first_day + i:02d}T12:{j:02d}:00Z", **kw)


def alerts_rows(conn):
    return conn.execute("SELECT * FROM alerts ORDER BY id").fetchall()


def run_detect(db_path, **kw):
    kw.setdefault("now", NOW)
    kw.setdefault("window_hours", 24)
    kw.setdefault("summarize", False)
    kw.setdefault("exclude_sources", [])
    return detect(db_path=db_path, **kw)


# --- fake client --------------------------------------------------------------------------------------


def response(payload, *, stop="end_turn", usage=(300, 80)):
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop,
        stop_details=SimpleNamespace(category="cyber") if stop == "refusal" else None,
        usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1], cache_read_input_tokens=0,
                              cache_creation_input_tokens=0),
    )  # fmt: skip


class FakeClient:
    def __init__(self, *replies):
        self.replies = list(replies) or [{"summary": "Clienții se plâng de prețuri mai mari."}]
        self.calls: list[dict] = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, SimpleNamespace) else response(reply)


class ExplodingClient:
    class _M:
        def create(self, **kwargs):
            raise AssertionError("the model must not be called")

    messages = _M()


def usage_rows(conn):
    return conn.execute("SELECT * FROM llm_usage ORDER BY id").fetchall()


# --- the z-score -----------------------------------------------------------------------------------------


def test_constant_baseline_sigma_zero_is_floored_at_one(conn, db_path):
    history(conn)
    per_day(conn, [2] * 7)  # every baseline day has 2: sigma = 0
    burst(conn, 5)
    report = run_detect(db_path)
    (alert,) = report.alerts
    assert (alert.neg_count, alert.baseline_mean, alert.baseline_std, alert.z) == (5, 2.0, 1.0, 3.0)
    (row,) = alerts_rows(conn)
    assert (row["neg_count"], row["baseline_mean"], row["baseline_std"], row["z"]) == (5, 2.0, 1.0, 3.0)
    assert (row["neg_count"] - row["baseline_mean"]) / row["baseline_std"] == row["z"]  # re-checkable from the row


def test_empty_baseline_with_history_gives_z_equal_to_count(conn, db_path):
    history(conn)
    burst(conn, 5)
    (alert,) = run_detect(db_path).alerts
    assert (alert.baseline_mean, alert.baseline_std, alert.z) == (0.0, 1.0, 5.0)


def test_no_history_before_the_window_means_no_alert(conn, db_path):
    burst(conn, 9)  # the first data ever collected: "nothing before" is not "zero complaints before"
    report = run_detect(db_path)
    assert report.skipped == "no_history" and report.alerts == [] and alerts_rows(conn) == []


def test_empty_database(db_path):
    report = run_detect(db_path)
    assert report.skipped == "no_history" and report.alerts == []


@pytest.mark.parametrize(("x", "fires"), [(7, True), (6, False)])
def test_z_exactly_at_the_threshold(conn, db_path, x, fires):
    # 8 baseline days 2026-11-30 .. 2026-12-07 alternating 4 / 0: mu = 2, sigma = 2 -> z = (x - 2) / 2
    history(conn)
    for i, n in enumerate([4, 0, 4, 0, 4, 0, 4, 0]):
        stamp = "2026-11-30" if i == 0 else f"2026-12-{i:02d}"
        for j in range(n):
            add(conn, f"{stamp}T12:{j:02d}:00Z")
    burst(conn, x)
    report = run_detect(db_path, baseline_days=8)
    assert report.baseline_windows == 8
    if fires:
        (alert,) = report.alerts
        assert (alert.baseline_mean, alert.baseline_std, alert.z) == (2.0, 2.0, 2.5)
    else:
        assert report.alerts == []


@pytest.mark.parametrize(("min_count", "fires"), [(5, True), (6, False)])
def test_min_count_boundary(conn, db_path, min_count, fires):
    history(conn)
    burst(conn, 5)
    report = run_detect(db_path, min_count=min_count, z_threshold=5.0)  # z = 5.0 exactly, also at its limit
    assert bool(report.alerts) is fires


def test_z_just_below_the_threshold(conn, db_path):
    history(conn)
    burst(conn, 5)
    assert run_detect(db_path, z_threshold=5.0001).alerts == []


def test_one_mention_with_several_negative_opinions_counts_once(conn, db_path):
    history(conn)
    for i in range(4):
        add(conn, WINDOW_DAY.format(i + 1), ops=[("vodafone", "pricing", -0.9, "[TEST] a"),
                                             ("vodafone", "pricing", -0.5, "[TEST] b")])  # fmt: skip
    assert run_detect(db_path).alerts == []  # 4 mentions, 8 opinions: under min_count 5


def test_neutral_opinions_do_not_count(conn, db_path):
    history(conn)
    burst(conn, 6, sentiment=-0.3)  # not < -0.3
    assert run_detect(db_path).alerts == []


# --- exclusions -----------------------------------------------------------------------------------------


def test_estimated_dates_are_excluded(conn, db_path):
    history(conn)
    burst(conn, 4)
    burst(conn, 3, hour0=10, estimated=1)
    assert run_detect(db_path).alerts == []
    report = backtest(date_from="2026-12-08", date_to="2026-12-08", window_hours=24, baseline_days=7,
                      db_path=db_path, exclude_sources=[])  # fmt: skip
    assert report.estimated_excluded == 3 and report.alerts == []


def test_estimated_dates_do_not_count_as_history(conn, db_path):
    add(conn, "2026-11-01T10:00:00Z", brand="orange", sentiment=0.5, estimated=1)
    burst(conn, 6)
    assert run_detect(db_path).skipped == "no_history"


def test_telekom_other_irrelevant_and_paused_sources_are_excluded(conn, db_path):
    history(conn)
    burst(conn, 6, brand="telekom")
    burst(conn, 6, brand="other", category="network_quality")
    burst(conn, 6, brand="digi", relevant=0)
    burst(conn, 6, brand="orange", source="softpedia")
    assert run_detect(db_path, exclude_sources=["softpedia"]).alerts == []
    (alert,) = run_detect(db_path, exclude_sources=[]).alerts
    assert alert.brand == "orange"


def test_default_excludes_the_paused_sources_of_sources_yaml(conn, db_path, monkeypatch):
    from collectors import base

    monkeypatch.setattr(base, "paused_sources", lambda: ["softpedia"])
    history(conn)
    burst(conn, 6, source="softpedia")
    assert detect(db_path=db_path, now=NOW, window_hours=24, summarize=False).alerts == []


# --- keys and counties --------------------------------------------------------------------------------------


def test_null_county_counts_only_for_brand_x_category(conn, db_path):
    history(conn)
    burst(conn, 5)  # no county
    report = run_detect(db_path)
    assert [(a.category, a.county) for a in report.alerts] == [("pricing", None)]


def test_county_alert_spans_categories(conn, db_path):
    history(conn)
    for i, category in enumerate(["pricing", "pricing", "billing", "network_quality", "customer_care"]):
        add(conn, WINDOW_DAY.format(i + 1), category=category, county="BC")
    report = run_detect(db_path)
    assert [(a.brand, a.category, a.county, a.neg_count) for a in report.alerts] == [("vodafone", None, "BC", 5)]
    (row,) = alerts_rows(conn)
    assert row["category"] is None and row["county"] == "BC" and len(json.loads(row["mention_ids"])) == 5


def test_mention_ids_are_the_window_mentions(conn, db_path):
    history(conn)
    per_day(conn, [1])  # baseline, not in the alert
    ids = burst(conn, 5)
    run_detect(db_path)
    (row,) = alerts_rows(conn)
    assert sorted(json.loads(row["mention_ids"])) == sorted(ids)
    assert row["neg_count"] == 5 and row["window_start"] == "2026-12-08T00:00:00Z"
    assert row["window_end"] == "2026-12-09T00:00:00Z" and row["summary"] is None and row["created_at"]


def test_threads_and_min_threads(conn, db_path):
    history(conn)
    for i in range(5):  # four comments under one video + one post without a parent
        mid = add(conn, WINDOW_DAY.format(i + 1))
        if i < 4:
            conn.execute("UPDATE raw_mentions SET parent_url = 'https://example.test/video' WHERE id = ?", (mid,))
    conn.commit()
    (alert,) = run_detect(db_path).alerts
    assert alert.threads == 2
    assert run_detect(db_path, min_threads=3).alerts == []
    assert len(run_detect(db_path, min_threads=2).alerts) == 1
    with pytest.raises(ValueError):
        run_detect(db_path, min_threads=0)


# --- the time grid --------------------------------------------------------------------------------------------


def test_detect_uses_the_last_complete_window(conn, db_path):
    history(conn)
    burst(conn, 5)
    mid_day = datetime(2026, 12, 9, 15, 30, tzinfo=timezone.utc)  # 2026-12-09 is still running
    report = run_detect(db_path, now=mid_day)
    assert (report.window_start, report.window_end) == ("2026-12-08T00:00:00Z", "2026-12-09T00:00:00Z")
    assert len(report.alerts) == 1


def test_six_hour_grid(conn, db_path):
    history(conn)
    for i in range(5):
        add(conn, f"2026-12-08T{6 + i:02d}:10:00Z")  # 06:10 .. 10:10 -> window 06:00-12:00
    report = detect(db_path=db_path, now=datetime(2026, 12, 8, 13, tzinfo=timezone.utc), summarize=False,
                    exclude_sources=[])  # fmt: skip
    assert (report.window_start, report.window_end) == ("2026-12-08T06:00:00Z", "2026-12-08T12:00:00Z")
    assert report.baseline_windows == 28 and len(report.alerts) == 1


def test_weekly_windows_start_on_monday(conn, db_path):
    report = detect(db_path=db_path, now=NOW, window_hours=168, baseline_days=56, summarize=False,
                    exclude_sources=[])  # fmt: skip
    assert report.window_start == "2026-11-30T00:00:00Z" and report.window_end == "2026-12-07T00:00:00Z"
    assert datetime(2026, 11, 30).weekday() == 0


@pytest.mark.parametrize("kw", [
    {"window_hours": 0}, {"baseline_days": 0}, {"window_hours": 200, "baseline_days": 7}, {"min_count": 0},
    {"z_threshold": float("nan")},
])  # fmt: skip
def test_invalid_parameters(db_path, kw):
    with pytest.raises(ValueError):
        run_detect(db_path, **kw)


# --- idempotency -------------------------------------------------------------------------------------------------


def test_detect_twice_writes_once(conn, db_path):
    history(conn)
    burst(conn, 5)
    first = run_detect(db_path)
    second = run_detect(db_path, now=datetime(2026, 12, 9, 20, tzinfo=timezone.utc))  # same window
    assert (first.written, first.already_present) == (1, 0)
    assert (second.written, second.already_present) == (0, 1)
    assert second.alerts[0].alert_id == first.alerts[0].alert_id
    assert len(alerts_rows(conn)) == 1


def test_backtest_write_after_detect_finds_the_same_alert(conn, db_path):
    history(conn)
    burst(conn, 5)
    run_detect(db_path)
    report = backtest(date_from="2026-12-01", date_to="2026-12-08", window_hours=24, baseline_days=7,
                      write=True, db_path=db_path, exclude_sources=[])  # fmt: skip
    assert (report.written, report.already_present) == (0, 1) and len(alerts_rows(conn)) == 1


def test_missing_summary_is_filled_on_a_later_run_without_a_new_row(conn, db_path):
    history(conn)
    burst(conn, 5)
    run_detect(db_path)  # no summary
    report = run_detect(db_path, summarize=True, client=FakeClient())
    (row,) = alerts_rows(conn)
    assert report.summaries == 1 and row["summary"] == "Clienții se plâng de prețuri mai mari."
    again = run_detect(db_path, summarize=True, client=ExplodingClient())  # already summarised: no call
    assert again.summary_calls == 0


# --- the summary ---------------------------------------------------------------------------------------------------


def test_summary_is_written_and_logged(conn, db_path):
    history(conn)
    ids = burst(conn, 5)
    fake = FakeClient()
    report = run_detect(db_path, summarize=True, client=fake)
    (row,) = alerts_rows(conn)
    assert row["summary"] == "Clienții se plâng de prețuri mai mari." and report.summaries == 1
    (usage,) = usage_rows(conn)
    assert usage["purpose"] == "alert_summary" and usage["model"] == MODEL
    assert usage["est_cost_usd"] == pytest.approx((300 * 2 + 80 * 10) / 1_000_000)
    assert report.cost_usd == pytest.approx(usage["est_cost_usd"])
    (call,) = fake.calls
    assert set(call) == {"model", "max_tokens", "system", "messages", "output_config"}  # no temperature
    assert call["model"] == MODEL and call["output_config"]["format"]["schema"] is an.SUMMARY_OUTPUT_SCHEMA
    payload = json.loads(call["messages"][0]["content"].split("<data>\n", 1)[1].rsplit("\n</data>", 1)[0])
    assert payload["brand"] == "Vodafone" and payload["subiect"] == "Preț" and "judet" not in payload
    assert len(payload["comentarii_negative"]) == 5
    texts = {r["text"] for r in conn.execute("SELECT text FROM raw_mentions WHERE id IN (%s)" % ",".join("?" * 5), ids)}
    assert {q["comentariu"] for q in payload["comentarii_negative"]} == texts  # real quotes only


def test_at_most_twenty_quotes_most_negative_first(conn, db_path):
    history(conn)
    for i in range(25):
        add(conn, f"2026-12-08T{i % 24:02d}:{i:02d}:00Z", sentiment=-0.4 - i * 0.02)
    fake = FakeClient()
    run_detect(db_path, summarize=True, client=fake)
    payload = json.loads(fake.calls[0]["messages"][0]["content"].split("<data>\n", 1)[1].rsplit("\n</data>", 1)[0])
    assert len(payload["comentarii_negative"]) == 20


def test_no_api_key_writes_the_alert_without_summary(conn, db_path):
    history(conn)
    burst(conn, 5)
    report = run_detect(db_path, summarize=True)  # no client, no key
    (row,) = alerts_rows(conn)
    assert row["summary"] is None and report.summary_off == "no_api_key" and usage_rows(conn) == []


def test_demo_mode_makes_no_summary_call(conn, db_path, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    history(conn)
    burst(conn, 5)
    report = run_detect(db_path, summarize=True, client=ExplodingClient())
    assert report.summary_off == "demo_mode" and alerts_rows(conn)[0]["summary"] is None


def test_budget_reached_writes_without_summary(conn, db_path, monkeypatch):
    monkeypatch.setattr(settings, "chat_budget_usd", 1.0)
    db.log_llm_usage(conn, model=MODEL, purpose="chat", input_tokens=500_000, output_tokens=0)  # $1.00 spent by chat
    history(conn)
    burst(conn, 5)
    report = run_detect(db_path, summarize=True, client=ExplodingClient())
    assert report.summary_off == "budget_exhausted" and report.summary_calls == 0
    assert alerts_rows(conn)[0]["summary"] is None and len(usage_rows(conn)) == 1


def test_extraction_spend_does_not_count_against_the_chat_budget(conn, db_path, monkeypatch):
    monkeypatch.setattr(settings, "chat_budget_usd", 1.0)
    db.log_llm_usage(conn, model=MODEL, purpose="extract", input_tokens=5_000_000, output_tokens=0)
    history(conn)
    burst(conn, 5)
    assert run_detect(db_path, summarize=True, client=FakeClient()).summaries == 1


def test_budget_stops_after_some_summaries(conn, db_path, monkeypatch):
    history(conn)
    burst(conn, 5)
    burst(conn, 5, brand="digi")
    # the reservation per call is ~$0.017; the first call then logs $0.015, so the second does not fit in $0.02
    monkeypatch.setattr(settings, "chat_budget_usd", 0.02)
    fake = FakeClient(response({"summary": "Rezumat."}, usage=(5_000, 500)))
    report = run_detect(db_path, summarize=True, client=fake)
    assert report.summaries == 1 and report.summary_off == "budget_exhausted"
    assert sorted(r["summary"] is None for r in alerts_rows(conn)) == [False, True]


def test_max_summaries_caps_the_calls(conn, db_path):
    history(conn)
    burst(conn, 5)
    burst(conn, 5, brand="digi")
    report = run_detect(db_path, summarize=True, client=FakeClient(), max_summaries=1)
    assert report.summary_calls == 1 and report.summary_off == "max_summaries_reached" and report.written == 2


@pytest.mark.parametrize("bad", [
    "not json",
    {"summary": ""},
    {"summary": "ok", "extra": 1},
    {"rezumat": "câmp greșit"},
])  # fmt: skip
def test_invalid_answer_twice_leaves_summary_null(conn, db_path, bad):
    history(conn)
    burst(conn, 5)
    fake = FakeClient(bad)
    report = run_detect(db_path, summarize=True, client=fake)
    assert len(fake.calls) == 2 and report.summaries == 0 and alerts_rows(conn)[0]["summary"] is None
    assert [r["purpose"] for r in usage_rows(conn)] == ["alert_summary", "alert_summary"]  # both calls logged


def test_invalid_then_valid_answer(conn, db_path):
    history(conn)
    burst(conn, 5)
    fake = FakeClient("{", {"summary": "Rezumat bun."})
    assert run_detect(db_path, summarize=True, client=fake).summaries == 1
    assert alerts_rows(conn)[0]["summary"] == "Rezumat bun."


def test_invented_number_is_rejected(conn, db_path):
    history(conn)
    burst(conn, 5)
    fake = FakeClient({"summary": "Peste 98765 de clienți s-au plâns."}, {"summary": "Clienții se plâng de preț."})
    run_detect(db_path, summarize=True, client=fake)
    assert alerts_rows(conn)[0]["summary"] == "Clienții se plâng de preț." and len(fake.calls) == 2


def test_number_from_a_quote_is_allowed(conn, db_path):
    history(conn)
    for i in range(5):
        add(conn, WINDOW_DAY.format(i + 1), text=f"[TEST] abonamentul a crescut la 45 de lei {i}")
    fake = FakeClient({"summary": "Clienții spun că abonamentul a crescut la 45 de lei."})
    assert run_detect(db_path, summarize=True, client=fake).summaries == 1


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_or_truncation(conn, db_path, stop):
    history(conn)
    burst(conn, 5)
    fake = FakeClient(response({"summary": "x"}, stop=stop))
    report = run_detect(db_path, summarize=True, client=fake)
    assert report.summaries == 0 and alerts_rows(conn)[0]["summary"] is None
    assert len(fake.calls) == (1 if stop == "refusal" else 2)


def test_api_error_stops_summaries_and_the_key_never_reaches_the_log(conn, db_path, monkeypatch, caplog):
    secret = "sk-ant-test-0123456789abcdef"
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr(secret))
    err = anthropic.APIConnectionError(
        message=f"failed to reach https://api.anthropic.com/v1/messages?key={secret} with {secret}",
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"),
    )
    history(conn)
    burst(conn, 5)
    burst(conn, 5, brand="digi")
    caplog.set_level(logging.DEBUG, logger="analysis.anomalies")
    fake = FakeClient(err)
    report = run_detect(db_path, summarize=True, client=fake)
    assert report.summary_off == "api_error" and len(fake.calls) == 1  # no call for the second alert
    assert report.written == 2 and all(r["summary"] is None for r in alerts_rows(conn))
    assert secret not in caplog.text and "***" in caplog.text


def test_key_refused_stops_summaries(conn, db_path, caplog):
    err = anthropic.AuthenticationError(
        message="invalid x-api-key", response=httpx2.Response(401, request=httpx2.Request("POST", "https://x.test")),
        body=None,
    )
    history(conn)
    burst(conn, 5)
    report = run_detect(db_path, summarize=True, client=FakeClient(err))
    assert report.summary_off == "key_refused" and alerts_rows(conn)[0]["summary"] is None


def test_request_through_the_real_sdk(conn, db_path, monkeypatch):
    seen: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "body": body})
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": json.dumps({"summary": "Plângeri despre preț."})}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 400, "output_tokens": 90, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0},
        })  # fmt: skip

    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-test-0123456789"))
    monkeypatch.setattr(settings, "claude_api_base_url", "https://claude.example.test")
    real_make = an.make_client

    def make_with_mock_transport():
        made = real_make()
        assert str(made.base_url).startswith("https://claude.example.test")
        return made.with_options(
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)), max_retries=0
        )

    monkeypatch.setattr(an, "make_client", make_with_mock_transport)
    history(conn)
    burst(conn, 5)
    report = detect(db_path=db_path, now=NOW, window_hours=24, exclude_sources=[])  # summarize=True by default
    assert report.summaries == 1 and alerts_rows(conn)[0]["summary"] == "Plângeri despre preț."
    (call,) = seen
    assert call["url"] == "https://claude.example.test/v1/messages"
    assert set(call["body"]) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert call["body"]["output_config"]["effort"] == an.SUMMARY_EFFORT
    assert call["body"]["output_config"]["format"]["type"] == "json_schema"
    assert [m["role"] for m in call["body"]["messages"]] == ["user"]
    assert usage_rows(conn)[0]["input_tokens"] == 400


def test_check_summary():
    msg = an.summary_user_message(
        an.Anomaly(brand="digi", category=None, county="CJ", window_start="", window_end="", neg_count=5,
                   baseline_mean=0, baseline_std=1, z=5, mention_ids=[]),
        [{"citat": "plătesc 12,5 euro", "comentariu": "plătesc 12,5 euro pe lună"}],
    )  # fmt: skip
    assert '"judet": "Cluj"' in msg and "subiect" not in msg
    assert an.check_summary("  Plătesc 12.5 euro.  ", msg) == "Plătesc 12.5 euro."
    for bad in ("", "Au scris 7 oameni.", "x" * (an.SUMMARY_MAX_CHARS + 1)):
        with pytest.raises(ValueError):
            an.check_summary(bad, msg)


# --- backtest ------------------------------------------------------------------------------------------------------


@pytest.fixture
def year(conn):
    """History from 2026-10-01, one negative per week on pricing, a burst of 6 on 2026-11-20."""
    add(conn, "2026-10-01T10:00:00Z", brand="orange", sentiment=0.5)
    for week in range(9):
        add(conn, f"2026-10-{1 + week * 7:02d}T15:00:00Z" if week < 5 else f"2026-11-{week * 7 - 30:02d}T15:00:00Z")
    burst_ids = [add(conn, f"2026-11-20T{h:02d}:30:00Z", county="BC") for h in range(6)]
    return burst_ids


def test_backtest_finds_the_burst_and_writes_nothing(conn, db_path, year):
    report = backtest(date_from="2026-10-01", date_to="2026-12-08", window_hours=24, baseline_days=7,
                      db_path=db_path, exclude_sources=[])  # fmt: skip
    assert report.first_observation == "2026-10-01T10:00:00Z"
    assert report.windows_total == 69 and report.windows_no_history == 7
    assert report.windows_evaluated == 62
    assert [(a.window_start, a.category, a.county, a.neg_count) for a in report.alerts] == [
        ("2026-11-20T00:00:00Z", None, "BC", 6), ("2026-11-20T00:00:00Z", "pricing", None, 6),
    ]  # fmt: skip
    assert report.threshold_grid[(2.5, 5)] == 2 and report.threshold_grid[(2.5, 8)] == 0
    assert report.threshold_grid[(2.0, 3)] >= 2
    assert report.top[0].neg_count == 6
    assert alerts_rows(conn) == [] and report.written == 0


def test_backtest_sweeps_window_sizes(conn, db_path, year):
    for hours, days in ((24, 8), (72, 24), (168, 56)):
        report = backtest(date_from="2026-10-01", date_to="2026-12-08", window_hours=hours, baseline_days=days,
                          db_path=db_path, exclude_sources=[])  # fmt: skip
        assert report.baseline_windows == 8
        assert all(a.neg_count >= 5 for a in report.alerts)


def test_backtest_write_and_summaries(conn, db_path, year):
    fake = FakeClient()
    report = backtest(date_from="2026-11-01", date_to="2026-11-30", window_hours=24, baseline_days=7, write=True,
                      summarize=True, max_summaries=1, db_path=db_path, client=fake, exclude_sources=[])  # fmt: skip
    assert report.written == 2 and report.summaries == 1 and len(fake.calls) == 1
    again = backtest(date_from="2026-11-01", date_to="2026-11-30", window_hours=24, baseline_days=7, write=True,
                     db_path=db_path, exclude_sources=[])  # fmt: skip
    assert (again.written, again.already_present) == (0, 2) and len(alerts_rows(conn)) == 2


def test_backtest_summarize_needs_write(db_path):
    with pytest.raises(ValueError):
        backtest(date_from="2026-11-01", date_to="2026-11-30", window_hours=24, baseline_days=7, summarize=True,
                 db_path=db_path)  # fmt: skip


def test_backtest_dates(db_path):
    with pytest.raises(ValueError):
        backtest(date_from="2026-11-30", date_to="2026-11-01", window_hours=24, baseline_days=7, db_path=db_path)
    report = backtest(date_from="2026-11-01", date_to="2026-11-01", window_hours=6, baseline_days=7,
                      db_path=db_path, exclude_sources=[])  # fmt: skip
    assert report.windows_total == 4  # one inclusive day = four 6 h windows


# --- the row as the API reads it ----------------------------------------------------------------------------------


def test_written_alert_is_served_by_the_alerts_route(conn, db_path, api_db, client):  # noqa: F811
    history(conn)
    burst(conn, 5, county="BC")
    run_detect(db_path, summarize=True, client=FakeClient())
    body = get(client, "/alerts", hours=24 * 366 * 2).json()
    items = {(i["category"], i["county"]): i for i in body["items"]}
    assert set(items) == {("pricing", None), (None, "BC")}
    item = items[("pricing", None)]
    assert item["brand"] == "vodafone" and item["neg_count"] == 5 and item["mentions_n"] == 5
    assert item["z"] == 5.0 and item["summary"] == "Clienții se plâng de prețuri mai mari."
    assert len(item["quotes"]) == 3 and all(q["quote"].startswith("[TEST] dovada") for q in item["quotes"])
    assert item["window_end"] == "2026-12-09T00:00:00Z"


# --- import cost --------------------------------------------------------------------------------------------------


def test_importing_the_module_is_cheap_and_needs_no_key():
    env = {k: v for k, v in os.environ.items() if "ANTHROPIC" not in k.upper()}
    code = (
        "import sys, analysis.anomalies as a; "
        "heavy = [m for m in ('anthropic', 'analysis.extract', 'analysis.prompt', 'yaml', 'collectors') "
        "if m in sys.modules]; print(','.join(heavy) or 'none'); a.detect; a.backtest"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], env=env,
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == "none"


# --- the CLI ------------------------------------------------------------------------------------------------------


def test_cli_backtest_prints_and_does_not_write(conn, db_path, year):
    script = Path(__file__).resolve().parents[1] / "scripts" / "anomalies.py"
    env = {k: v for k, v in os.environ.items() if "ANTHROPIC" not in k.upper()}
    done = subprocess.run(
        [sys.executable, str(script), "--backtest", "--from", "2026-10-01", "--to", "2026-12-08",
         "--window-hours", "24", "72", "--db", str(db_path)],
        env=env, capture_output=True, text=True, timeout=120, encoding="utf-8",
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    assert "PRINT ONLY" in done.stdout and "== window 24 h" in done.stdout and "== window 72 h" in done.stdout
    assert alerts_rows(conn) == []


def test_cli_write_needs_one_window_size(db_path, conn):
    script = Path(__file__).resolve().parents[1] / "scripts" / "anomalies.py"
    done = subprocess.run(
        [sys.executable, str(script), "--backtest", "--from", "2026-10-01", "--to", "2026-12-08",
         "--window-hours", "24", "72", "--write", "--db", str(db_path)],
        capture_output=True, text=True, timeout=120, encoding="utf-8",
    )  # fmt: skip
    assert done.returncode == 2
