"""Scheduled collection (worker/schedule.py): registration from yaml, gates, rotation, lock, errors.

No network, no keys: collectors are fakes, the database is the temporary one from conftest.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from functools import partial

import pytest
import yaml

from collectors import base, runner
from collectors.base import CollectorUnavailable
from db import db
from db.models import RawMention
from settings import MissingSettingError, settings
from worker import main as worker_main
from worker import requests as wr
from worker import schedule as ws

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
QUERIES = [f"q{i}" for i in range(12)]


class FakeScheduler:
    def __init__(self):
        self.jobs: list[tuple] = []

    def add_job(self, func, trigger, **kw):
        self.jobs.append((func, kw))


class FakeCollector:
    source = "youtube"
    est_cost_usd = 0.0

    def __init__(self, config, items=2, units=0, boom=False):
        self.config, self.items, self.units_used, self.boom = config, items, units, boom

    def collect(self, since, limit):
        self.since = since
        if self.boom:
            raise RuntimeError("source blew up")
        for i in range(self.items):
            yield RawMention(
                source="youtube",
                external_id=f"{self.config.get('queries')}-{i}",
                text="Orange are semnal slab si abonamentul este scump in Romania",
                created_at=NOW,
            )


def make_deps(db_path, cfg, built=None, **kw) -> ws.Deps:
    """Deps over a yaml-like dict; `built` collects the collectors the factory made."""
    defaults = cfg.get("defaults") or {}
    sources = cfg.get("sources") or {}

    def get_collector(source, config=None):
        if config is None:
            config = {**defaults, **sources[source]}
        if config.get("paused"):
            raise CollectorUnavailable(f"source '{source}' is paused")
        collector = FakeCollector(config, **kw)
        if built is not None:
            built.append(collector)
        return collector

    def source_config(source):
        if source not in sources:
            raise CollectorUnavailable(f"source '{source}' is not configured")
        return {**defaults, **sources[source]}

    return ws.Deps(
        load_config=lambda: cfg,
        get_collector=get_collector,
        source_config=source_config,
        enabled_sources=lambda: [n for n, b in sources.items() if b.get("enabled")],
        run_collector=partial(runner.run_collector, salt="test-salt"),
        connect=lambda: db.connect(db_path),
        missing_settings=lambda names: [],
    )


def yt_cfg(**over):
    block = {"enabled": True, "schedule_minutes": 60, "queries": QUERIES}
    block.update(over)
    return {"defaults": {}, "sources": {"youtube": block}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch, db_path):
    ws.reset_state()
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(settings, "db_path", db_path)
    yield
    ws.reset_state()


def runs(db_path):
    c = db.connect(db_path)
    try:
        return [dict(r) for r in c.execute("SELECT * FROM collection_runs")]
    finally:
        c.close()


# --- registration ------------------------------------------------------------


def test_registers_job_with_interval_and_guards(db_path):
    sched = FakeScheduler()
    assert ws.register_jobs(sched, make_deps(db_path, yt_cfg()), now=NOW) == ["youtube"]
    func, kw = sched.jobs[0]
    assert func is ws.run_source and kw["args"] == ["youtube"]
    assert kw["minutes"] == 60 and kw["max_instances"] == 1 and kw["coalesce"] is True
    delay = (kw["next_run_time"] - NOW).total_seconds()
    assert 60 <= delay <= 120  # no collection at second 0


def test_nothing_registered_by_default(db_path):
    cfg = yt_cfg()
    del cfg["sources"]["youtube"]["schedule_minutes"]
    sched = FakeScheduler()
    assert ws.register_jobs(sched, make_deps(db_path, cfg), now=NOW) == []
    assert sched.jobs == []
    cfg["defaults"]["schedule_minutes"] = None
    assert ws.register_jobs(sched, make_deps(db_path, cfg), now=NOW) == []


def test_defaults_schedule_applies_to_enabled_sources(db_path):
    cfg = yt_cfg()
    del cfg["sources"]["youtube"]["schedule_minutes"]
    cfg["defaults"]["schedule_minutes"] = 30
    assert ws.register_jobs(FakeScheduler(), make_deps(db_path, cfg), now=NOW) == ["youtube"]


@pytest.mark.parametrize("value", [14, 1, 0, -5, "60", 60.5, True])
def test_interval_below_minimum_or_invalid_is_rejected_with_log(db_path, caplog, value):
    sched = FakeScheduler()
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.register_jobs(sched, make_deps(db_path, yt_cfg(schedule_minutes=value)), now=NOW) == []
    assert sched.jobs == [] and "schedule_minutes" in caplog.text


def test_minimum_interval_is_accepted(db_path):
    assert ws.register_jobs(FakeScheduler(), make_deps(db_path, yt_cfg(schedule_minutes=15)), now=NOW) == ["youtube"]


def test_disabled_and_paused_sources_are_not_registered(db_path, caplog):
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.register_jobs(FakeScheduler(), make_deps(db_path, yt_cfg(enabled=False)), now=NOW) == []
        assert ws.register_jobs(FakeScheduler(), make_deps(db_path, yt_cfg(paused="R-43")), now=NOW) == []
    assert "disabled" in caplog.text and "paused" in caplog.text


def test_paid_source_needs_allow_paid_flag(db_path, caplog):
    cfg = {"sources": {"reddit": {"enabled": True, "schedule_minutes": 60}}}
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.register_jobs(FakeScheduler(), make_deps(db_path, cfg), now=NOW) == []
    assert "schedule_allow_paid" in caplog.text
    cfg["sources"]["reddit"]["schedule_allow_paid"] = "yes"  # only a real true counts
    assert ws.register_jobs(FakeScheduler(), make_deps(db_path, cfg), now=NOW) == []
    cfg["sources"]["reddit"]["schedule_allow_paid"] = True
    assert ws.register_jobs(FakeScheduler(), make_deps(db_path, cfg), now=NOW) == ["reddit"]


def test_demo_mode_registers_nothing(db_path, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    sched = FakeScheduler()
    assert ws.register_jobs(sched, make_deps(db_path, yt_cfg()), now=NOW) == []
    assert sched.jobs == []


def test_first_runs_are_staggered(db_path):
    cfg = yt_cfg()
    cfg["sources"]["trustpilot"] = {"enabled": True, "schedule_minutes": 60, "schedule_allow_paid": True}
    sched = FakeScheduler()
    ws.register_jobs(sched, make_deps(db_path, cfg), now=NOW)
    first, second = (kw["next_run_time"] for _, kw in sched.jobs)
    assert (second - first).total_seconds() > 0


def test_missing_key_skips_job_with_warning_naming_setting_only(db_path, caplog, monkeypatch):
    monkeypatch.setattr(settings, "youtube_api_key", None)
    monkeypatch.setattr(settings, "author_hash_salt", None)
    deps = make_deps(db_path, yt_cfg())
    deps.missing_settings = lambda names: settings.missing(*names)
    sched = FakeScheduler()
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.register_jobs(sched, deps, now=NOW) == []
    assert sched.jobs == []
    assert "YOUTUBE_API_KEY" in caplog.text and "not set" in caplog.text


def test_required_settings_per_source():
    assert "youtube_api_key" in ws.required_settings("youtube")
    assert "apify_token" in ws.required_settings("reddit")
    assert "apify_token" not in ws.required_settings("youtube")


def test_real_sources_yaml_schedules_only_youtube(monkeypatch, db_path):
    """The committed yaml: youtube hourly, nothing else (Apify never by default)."""
    deps = ws.Deps(missing_settings=lambda names: [])
    sched = FakeScheduler()
    assert ws.register_jobs(sched, deps, now=NOW) == ["youtube"]
    assert sched.jobs[0][1]["minutes"] == 60
    cfg = base.load_sources_config()
    scheduled = [n for n, b in cfg["sources"].items() if {**cfg["defaults"], **b}.get("schedule_minutes")]
    assert scheduled == ["youtube"]
    assert not any(b.get("schedule_allow_paid") for b in cfg["sources"].values())


# --- YouTube rotation and quota ----------------------------------------------


def test_query_rotation_covers_all_queries_and_wraps():
    cfg = {"queries": QUERIES, "schedule_queries_per_run": 2}
    seen = []
    for hour in range(6):
        t = datetime(2026, 12, 9, hour, 0, tzinfo=timezone.utc)
        picked = ws.select_queries(cfg, 60, t)
        assert len(picked) == 2
        seen += picked
    assert sorted(seen) == sorted(QUERIES) and len(set(seen)) == 12
    # period 6 hours: the same slot position repeats
    t0 = datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc)
    t6 = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    assert ws.select_queries(cfg, 60, t0) == ws.select_queries(cfg, 60, t6)


def test_rotation_wraps_when_queries_do_not_divide_evenly():
    cfg = {"queries": ["a", "b", "c"], "schedule_queries_per_run": 2}
    picks = [ws.select_queries(cfg, 60, datetime(2026, 12, 9, h, 0, tzinfo=timezone.utc)) for h in range(3)]
    assert sorted(q for p in picks for q in p) == ["a", "a", "b", "b", "c", "c"]


def test_rotation_off_without_knob_or_when_per_run_covers_all():
    assert ws.select_queries({"queries": QUERIES}, 60, NOW) == QUERIES
    assert ws.select_queries({"queries": QUERIES, "schedule_queries_per_run": 50}, 60, NOW) == QUERIES


def test_committed_youtube_config_stays_within_daily_quota():
    cfg = base.source_config("youtube")
    per_run = int(cfg["schedule_queries_per_run"]) * 100 + (int(cfg["schedule_max_videos"]) + 1) * int(
        cfg["max_comment_pages_per_video"]
    )
    worst_day = per_run * 24 * 60 // int(cfg["schedule_minutes"])
    budget = int(cfg["daily_quota_units"]) - int(cfg["quota_reserve_units"])
    assert worst_day <= cfg["schedule_daily_units"] <= budget
    assert budget - cfg["schedule_daily_units"] >= 2 * 1200  # room for two "Refresh live" presses


def test_scheduled_run_builds_collector_with_rotated_queries_and_video_cap(db_path):
    built = []
    cfg = yt_cfg(schedule_queries_per_run=2, schedule_max_videos=20, max_videos=120)
    assert ws.run_source("youtube", make_deps(db_path, cfg, built), now=NOW) == "ok"
    assert built[0].config["queries"] == ws.select_queries(cfg["sources"]["youtube"], 60, NOW)
    assert len(built[0].config["queries"]) == 2 and built[0].config["max_videos"] == 20


def test_daily_unit_cap_stops_scheduled_runs(db_path, caplog):
    cfg = yt_cfg(schedule_daily_units=500)
    deps = make_deps(db_path, cfg, units=300)
    assert ws.run_source("youtube", deps, now=NOW) == "ok"
    assert ws.run_source("youtube", deps, now=NOW) == "ok"  # 300 < 500 before the second run
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.run_source("youtube", deps, now=NOW) == "quota"  # 600 >= 500
    assert len(runs(db_path)) == 2
    next_day = datetime(2026, 12, 10, 0, 5, tzinfo=timezone.utc)
    assert ws.run_source("youtube", deps, now=next_day) == "ok"


# --- the run -----------------------------------------------------------------


def test_scheduled_run_writes_one_collection_run_and_no_analysis(db_path, monkeypatch, caplog):
    from analysis import extract

    def no_analysis(*a, **k):
        raise AssertionError("scheduled runs must not start analysis (R-53)")

    monkeypatch.setattr(extract, "run_pending", no_analysis)
    assert ws.ANALYZE_AFTER_SCHEDULED_RUN is False
    with caplog.at_level(logging.INFO, logger="worker.schedule"):
        assert ws.run_source("youtube", make_deps(db_path, yt_cfg()), now=NOW) == "ok"
    rows = runs(db_path)
    assert len(rows) == 1 and rows[0]["source"] == "youtube" and rows[0]["items_new"] == 2
    assert "pending analysis" in caplog.text
    c = db.connect(db_path)
    try:
        assert c.execute("SELECT COUNT(*) FROM raw_mentions WHERE analysis_status NOT IN ('pending', 'skipped')").fetchone()[0] == 0
    finally:
        c.close()


def test_scheduled_run_uses_limit_and_since_window(db_path):
    built = []
    cfg = yt_cfg(schedule_limit=1, schedule_since_days=2)
    deps = make_deps(db_path, cfg, built, items=5)
    ws.run_source("youtube", deps, now=NOW)
    assert runs(db_path)[0]["items_total"] == 1
    assert (NOW - built[0].since).days == 2


def test_collector_that_raises_does_not_kill_scheduler(db_path, caplog):
    deps = make_deps(db_path, yt_cfg(), boom=True)
    with caplog.at_level(logging.ERROR):
        assert ws.run_source("youtube", deps, now=NOW) == "failed"
    rows = runs(db_path)
    assert len(rows) == 1 and "source blew up" in rows[0]["error"]
    assert wr.COLLECTION_LOCK.acquire(blocking=False)  # lock released
    wr.COLLECTION_LOCK.release()
    deps.run_collector = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("runner crashed"))
    assert ws.run_source("youtube", deps, now=NOW) == "failed"


def test_factory_crash_is_caught(db_path):
    deps = make_deps(db_path, yt_cfg())

    def bad_source_config(source):
        raise ValueError("yaml broken")

    deps.source_config = bad_source_config
    assert ws.run_source("youtube", deps, now=NOW) == "crashed"
    assert wr.COLLECTION_LOCK.acquire(blocking=False)
    wr.COLLECTION_LOCK.release()


def test_missing_key_at_run_time_warns_and_does_not_raise(db_path, caplog):
    deps = make_deps(db_path, yt_cfg())

    def no_key(source, config=None):
        raise CollectorUnavailable("YOUTUBE_API_KEY is not set (see .env.example)")

    deps.get_collector = no_key
    with caplog.at_level(logging.WARNING, logger="worker.schedule"):
        assert ws.run_source("youtube", deps, now=NOW) == "unavailable"
    assert "YOUTUBE_API_KEY" in caplog.text and runs(db_path) == []


def test_missing_salt_at_run_time_is_caught(db_path):
    deps = make_deps(db_path, yt_cfg())

    def no_salt(*a, **k):
        raise MissingSettingError("AUTHOR_HASH_SALT is not set (see .env.example)")

    deps.run_collector = no_salt
    assert ws.run_source("youtube", deps, now=NOW) == "unavailable"


def test_run_time_gates_disabled_paused_off_and_demo(db_path, monkeypatch):
    assert ws.run_source("youtube", make_deps(db_path, yt_cfg(enabled=False)), now=NOW) == "unavailable"
    assert ws.run_source("youtube", make_deps(db_path, yt_cfg(paused="R-43")), now=NOW) == "refused"
    cfg = yt_cfg()
    del cfg["sources"]["youtube"]["schedule_minutes"]
    assert ws.run_source("youtube", make_deps(db_path, cfg), now=NOW) == "off"
    monkeypatch.setattr(settings, "demo_mode", True)
    assert ws.run_source("youtube", make_deps(db_path, yt_cfg()), now=NOW) == "demo"
    assert runs(db_path) == []


def test_paid_source_refused_at_run_time(db_path):
    cfg = {"sources": {"reddit": {"enabled": True, "schedule_minutes": 60}}}
    assert ws.run_source("reddit", make_deps(db_path, cfg), now=NOW) == "refused"
    assert runs(db_path) == []


# --- one writer --------------------------------------------------------------


def test_scheduled_run_is_skipped_while_queue_holds_the_lock(db_path):
    built = []
    deps = make_deps(db_path, yt_cfg(), built)
    with wr.COLLECTION_LOCK:
        assert ws.run_source("youtube", deps, now=NOW) == "busy"
    assert built == [] and runs(db_path) == []


def test_tick_is_skipped_while_scheduled_run_holds_the_lock(monkeypatch):
    calls = []
    monkeypatch.setattr(wr, "process_queue", lambda conn: calls.append(1) or 0)
    monkeypatch.setattr(wr.db, "connect", lambda *a, **k: pytest.fail("must not even open the database"))
    with wr.COLLECTION_LOCK:
        wr.tick()
    assert calls == []


def test_tick_releases_lock_and_works_when_free(monkeypatch, db_path):
    calls = []
    monkeypatch.setattr(wr, "process_queue", lambda conn: calls.append(1) or 0)
    wr.tick()
    assert calls == [1]
    assert wr.COLLECTION_LOCK.acquire(blocking=False)
    wr.COLLECTION_LOCK.release()


def test_tick_releases_lock_when_it_fails(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("locked")

    monkeypatch.setattr(wr.db, "connect", boom)
    wr.tick()
    assert wr.COLLECTION_LOCK.acquire(blocking=False)
    wr.COLLECTION_LOCK.release()


def test_two_scheduled_runs_never_overlap(db_path):
    inside, overlap, results = [], [], []
    gate = threading.Event()

    class SlowCollector(FakeCollector):
        def collect(self, since, limit):
            inside.append(1)
            if len(inside) > 1:
                overlap.append(1)
            gate.wait(2)
            yield from super().collect(since, limit)
            inside.pop()

    deps = make_deps(db_path, yt_cfg())
    deps.get_collector = lambda source, config=None: SlowCollector(config)
    first = threading.Thread(target=lambda: results.append(ws.run_source("youtube", deps, now=NOW)))
    first.start()
    while not inside:
        pass
    assert ws.run_source("youtube", deps, now=NOW) == "busy"
    gate.set()
    first.join(5)
    assert results == ["ok"] and overlap == [] and len(runs(db_path)) == 1


# --- worker.main wiring and the heartbeat ------------------------------------


class MainScheduler:
    instances: list = []

    def __init__(self, *a, **k):
        self.jobs = []
        MainScheduler.instances.append(self)

    def add_job(self, func, trigger, **kw):
        self.jobs.append((func, kw))

    def start(self):
        raise KeyboardInterrupt


def test_main_registers_scheduled_jobs_only_outside_demo_mode(monkeypatch, db_path):
    monkeypatch.setattr(worker_main, "BlockingScheduler", MainScheduler)
    monkeypatch.setattr(worker_main, "heartbeat", lambda: None)
    monkeypatch.setattr(ws, "register_jobs", lambda sched: sched.add_job(ws.run_source, "interval", id="scheduled_x"))
    MainScheduler.instances = []
    worker_main.main()
    assert "scheduled_x" in [kw["id"] for _, kw in MainScheduler.instances[0].jobs]
    monkeypatch.setattr(settings, "demo_mode", True)
    MainScheduler.instances = []
    worker_main.main()
    assert "scheduled_x" not in [kw["id"] for _, kw in MainScheduler.instances[0].jobs]


def test_main_survives_a_failing_registration(monkeypatch, db_path):
    monkeypatch.setattr(worker_main, "BlockingScheduler", MainScheduler)
    monkeypatch.setattr(worker_main, "heartbeat", lambda: None)

    def boom(sched):
        raise RuntimeError("bad yaml")

    monkeypatch.setattr(ws, "register_jobs", boom)
    MainScheduler.instances = []
    worker_main.main()
    assert any(kw["id"] == "collect_requests" for _, kw in MainScheduler.instances[0].jobs)


def test_heartbeat_without_snapshot_in_demo_mode_logs_one_short_warning(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "db_path", tmp_path / "data" / "voc.db")  # snapshots_dir has no latest.json
    with caplog.at_level(logging.INFO, logger="worker"):
        worker_main.heartbeat()  # must not raise
    records = [r for r in caplog.records if r.name == "worker"]
    assert len(records) == 1 and records[0].levelno == logging.WARNING
    assert records[0].exc_info is None and "Traceback" not in caplog.text


def test_yaml_keys_documented_in_defaults():
    cfg = yaml.safe_load(base.SOURCES_YAML.read_text(encoding="utf-8"))
    assert "schedule_minutes" in cfg["defaults"] and cfg["defaults"]["schedule_minutes"] is None
