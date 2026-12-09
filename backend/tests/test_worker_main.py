"""worker.main wiring (scheduler is faked) and error redaction in collect request notes."""

import logging

from settings import settings
from worker import main as worker_main
from worker import requests as wr


class FakeScheduler:
    instances: list = []

    def __init__(self, *a, **k):
        self.jobs = []
        FakeScheduler.instances.append(self)

    def add_job(self, func, trigger, **kw):
        self.jobs.append((func, kw))

    def start(self):
        raise KeyboardInterrupt


def _run(monkeypatch, db_path, demo, close=None):
    FakeScheduler.instances = []
    monkeypatch.setattr(worker_main, "BlockingScheduler", FakeScheduler)
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "demo_mode", demo)
    monkeypatch.setattr(worker_main, "heartbeat", lambda: None)  # demo mode would read a snapshot
    if close:
        monkeypatch.setattr(wr, "close_interrupted", close)
    worker_main.main()
    return FakeScheduler.instances[0]


def test_main_schedules_queue_job_with_single_instance(monkeypatch, db_path):
    sched = _run(monkeypatch, db_path, demo=False)
    jobs = {kw["id"]: kw for _, kw in sched.jobs}
    assert jobs["collect_requests"]["max_instances"] == 1
    assert jobs["collect_requests"]["coalesce"] is True
    assert "heartbeat" in jobs


def test_main_demo_mode_does_not_schedule_queue(monkeypatch, db_path):
    sched = _run(monkeypatch, db_path, demo=True)
    assert [kw["id"] for _, kw in sched.jobs] == ["heartbeat"]


def test_main_survives_close_interrupted_failure(monkeypatch, db_path):
    def boom(conn):
        raise RuntimeError("database is locked")

    sched = _run(monkeypatch, db_path, demo=False, close=boom)
    assert any(kw["id"] == "collect_requests" for _, kw in sched.jobs)


def test_tick_does_nothing_in_demo_mode(monkeypatch, db_path):
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "demo_mode", True)
    opened = []
    monkeypatch.setattr(wr.db, "connect", lambda *a, **k: opened.append(1))
    wr.tick()
    assert opened == []


def test_main_installs_log_redaction(monkeypatch, db_path):
    from settings import RedactSecretsFilter

    root = logging.getLogger()
    handler = logging.StreamHandler()
    monkeypatch.setattr(root, "handlers", [handler])
    monkeypatch.setattr(logging, "basicConfig", lambda **k: None)
    _run(monkeypatch, db_path, demo=False)
    assert any(isinstance(f, RedactSecretsFilter) for f in handler.filters)


def test_main_starts_when_first_heartbeat_fails(monkeypatch, db_path):
    FakeScheduler.instances = []
    monkeypatch.setattr(worker_main, "BlockingScheduler", FakeScheduler)
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "demo_mode", True)

    def boom():
        raise FileNotFoundError("latest.json")

    monkeypatch.setattr(worker_main, "heartbeat", boom)
    worker_main.main()
    assert FakeScheduler.instances


def test_secrets_in_error_text_are_redacted():
    text = wr._describe(RuntimeError("HttpError 403 when requesting https://x/y?part=snippet&key=AIzaSECRET123&q=a"))
    assert "AIzaSECRET123" not in text and "key=***" in text
