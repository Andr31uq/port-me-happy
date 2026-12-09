"""Worker executing collect_requests, with fake collector and analysis injected (no network, no keys)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from analysis.extract import ExtractionReport
from collectors.base import CollectorUnavailable
from db import db
from settings import MissingSettingError, settings
from worker import requests as wr

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


class Fakes:
    def __init__(self, *, new=3, run_error=None, report=None, analysis_exc=None, collector_exc=None,
                 run_exc=None, config=None, enabled=("youtube", "softpedia")):
        self.new, self.run_error = new, run_error
        self.report = report or ExtractionReport(model="m", done=2)
        self.analysis_exc, self.collector_exc, self.run_exc = analysis_exc, collector_exc, run_exc
        self.config = config if config is not None else {"refresh_limit": 40, "refresh_since_days": 3}
        self.enabled = list(enabled)
        self.calls = []
        self.analysis_calls = []

    def deps(self) -> wr.Deps:
        def get_collector(source, config):
            if self.collector_exc:
                raise self.collector_exc
            return SimpleNamespace(source=source)

        def run_collector(conn, collector, since, limit):
            self.calls.append((collector.source, since, limit))
            if self.run_exc:
                raise self.run_exc
            return SimpleNamespace(new=self.new, error=self.run_error)

        def run_pending(**kw):
            self.analysis_calls.append(kw)
            if self.analysis_exc:
                raise self.analysis_exc
            return self.report

        return wr.Deps(
            get_collector=get_collector,
            source_config=lambda s: dict(self.config),
            enabled_sources=lambda: self.enabled,
            run_collector=run_collector,
            run_pending=run_pending,
            unavailable_errors=(CollectorUnavailable, MissingSettingError),
        )


def _run(conn, fakes, source="youtube"):
    rid = db.enqueue_collect_request(conn, source)
    assert wr.process_queue(conn, fakes.deps(), demo_mode=False, now=NOW) == 1
    return conn.execute("SELECT * FROM collect_requests WHERE id = ?", (rid,)).fetchone()


def test_successful_request(conn):
    f = Fakes()
    row = _run(conn, f)
    assert (row["status"], row["items_new"], row["items_analyzed"], row["error"]) == ("done", 3, 2, None)
    assert row["started_at"] and row["finished_at"]
    assert f.analysis_calls == [{"batch_size": 20, "concurrency": 5}]
    source, since, limit = f.calls[0]
    assert (source, limit) == ("youtube", 40)
    assert since == NOW - timedelta(days=3)


def test_defaults_when_config_has_no_refresh_keys(conn):
    f = Fakes(config={})
    _run(conn, f)
    _, since, limit = f.calls[0]
    assert limit == 100 and since == NOW - timedelta(days=7)


@pytest.mark.parametrize(
    "source, fakes, message",
    [
        ("nonsense", Fakes(), "unknown source"),
        ("softpedia", Fakes(enabled=["youtube"]), "disabled"),
        ("softpedia", Fakes(config={"paused": True}), "paused"),
        ("youtube", Fakes(collector_exc=CollectorUnavailable("source 'youtube' needs YOUTUBE_API_KEY")), "YOUTUBE_API_KEY"),
        ("youtube", Fakes(collector_exc=MissingSettingError("YOUTUBE_API_KEY is not set (see .env.example)")), "YOUTUBE_API_KEY"),
    ],
)
def test_collection_not_possible_fails_with_message(conn, source, fakes, message):
    fakes.enabled = fakes.enabled + ["nonsense"] if source == "nonsense" else fakes.enabled
    row = _run(conn, fakes, source)
    assert row["status"] == "failed" and message in row["error"]
    assert fakes.analysis_calls == [] and fakes.calls == []


def test_collection_error_without_new_items_skips_analysis(conn):
    f = Fakes(new=0, run_error="HttpError: quota")
    row = _run(conn, f)
    assert row["status"] == "failed" and "quota" in row["error"]
    assert f.analysis_calls == []


def test_collection_error_with_saved_mentions_still_analyses(conn):
    f = Fakes(new=4, run_error="ConnectionError: dropped")
    row = _run(conn, f)
    assert row["status"] == "failed" and row["items_new"] == 4 and row["items_analyzed"] == 2
    assert "dropped" in row["error"]
    assert len(f.analysis_calls) == 1


def test_budget_stop_is_done_with_note(conn):
    f = Fakes(report=ExtractionReport(model="m", done=1, stopped="budget"))
    row = _run(conn, f)
    assert row["status"] == "done" and row["items_analyzed"] == 1
    assert row["error"] == "analysis stopped: budget"


def test_missing_anthropic_key_is_done_with_note(conn):
    f = Fakes(analysis_exc=MissingSettingError("ANTHROPIC_API_KEY is not set (see .env.example)"))
    row = _run(conn, f)
    assert row["status"] == "done" and row["items_new"] == 3 and row["items_analyzed"] is None
    assert "ANTHROPIC_API_KEY" in row["error"]


def test_analysis_crash_is_done_with_note(conn):
    f = Fakes(analysis_exc=RuntimeError("secret-looking-value"))
    row = _run(conn, f)
    assert row["status"] == "done" and row["error"] == "analysis failed: RuntimeError"


def test_unexpected_collector_exception_fails_not_running(conn):
    row = _run(conn, Fakes(run_exc=ValueError("boom")))
    assert row["status"] == "failed" and "ValueError" in row["error"]
    assert conn.execute("SELECT COUNT(*) FROM collect_requests WHERE status = 'running'").fetchone()[0] == 0


def test_several_requests_run_in_order(conn):
    f = Fakes()
    ids = [db.enqueue_collect_request(conn, s) for s in ("youtube", "softpedia", "youtube")]
    assert wr.process_queue(conn, f.deps(), demo_mode=False, now=NOW) == 3
    assert [c[0] for c in f.calls] == ["youtube", "softpedia", "youtube"]
    rows = conn.execute("SELECT id, status FROM collect_requests ORDER BY id").fetchall()
    assert [r["id"] for r in rows] == ids and {r["status"] for r in rows} == {"done"}
    assert wr.process_queue(conn, f.deps(), demo_mode=False) == 0  # queue empty


def test_demo_mode_leaves_queue_untouched(conn):
    f = Fakes()
    db.enqueue_collect_request(conn, "youtube")
    assert wr.process_queue(conn, f.deps(), demo_mode=True) == 0
    assert f.calls == [] and f.analysis_calls == []
    assert conn.execute("SELECT status FROM collect_requests").fetchone()[0] == "queued"


def test_demo_mode_from_settings(conn, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    f = Fakes()
    db.enqueue_collect_request(conn, "youtube")
    assert wr.process_queue(conn, f.deps()) == 0 and f.calls == []


def test_interrupted_requests_are_closed_at_start(conn):
    a = db.enqueue_collect_request(conn, "youtube")
    b = db.enqueue_collect_request(conn, "youtube")
    db.claim_collect_request(conn)  # a -> running
    assert wr.close_interrupted(conn) == 1
    ra = conn.execute("SELECT status, error FROM collect_requests WHERE id = ?", (a,)).fetchone()
    rb = conn.execute("SELECT status FROM collect_requests WHERE id = ?", (b,)).fetchone()
    assert (ra["status"], ra["error"]) == ("failed", "worker restarted") and rb["status"] == "queued"


def test_tick_never_raises_and_uses_real_db(db_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "demo_mode", False)
    c = db.connect(db_path)
    rid = db.enqueue_collect_request(c, "nonsense")
    c.close()
    wr.tick()  # real deps: unknown source fails before any collector is built
    c = db.connect(db_path)
    try:
        row = c.execute("SELECT status, error FROM collect_requests WHERE id = ?", (rid,)).fetchone()
    finally:
        c.close()
    assert row["status"] == "failed" and "unknown source" in row["error"]
