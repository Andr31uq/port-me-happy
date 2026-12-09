"""The worker's anomaly job: fixed parameters, never raises, no key in the log."""

import logging
from types import SimpleNamespace

from pydantic import SecretStr

from settings import settings
from worker import alerts


def test_run_passes_the_backtested_parameters_and_logs_one_line(caplog):
    seen = {}

    def detect(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(window_start="2026-11-30", window_end="2026-12-07", alerts=[object()], written=1,
                               summaries=1, cost_usd=0.004, skipped=None, summary_off=None)

    with caplog.at_level(logging.INFO, logger="worker.alerts"):
        report = alerts.run(detect)
    assert report is not None and seen == alerts.DETECT_KWARGS
    assert seen["window_hours"] == 168 and seen["min_threads"] == 2 and seen["max_summaries"] <= 5
    assert "1 alert(s), 1 new, 1 summaries" in caplog.text


def test_run_never_raises_and_redacts_the_error(monkeypatch, caplog):
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-test-0123456789abcdef"))

    def detect(**kwargs):
        raise RuntimeError("401 for key sk-ant-test-0123456789abcdef")

    with caplog.at_level(logging.ERROR, logger="worker.alerts"):
        assert alerts.run(detect) is None
    assert "anomaly detection failed: RuntimeError" in caplog.text
    assert "sk-ant-test-0123456789abcdef" not in caplog.text


def test_a_report_with_a_skip_note_is_logged_with_it(caplog):
    def detect(**kwargs):
        return SimpleNamespace(window_start="a", window_end="b", alerts=[], written=0, summaries=0, cost_usd=0.0,
                               skipped="no_history", summary_off=None)

    with caplog.at_level(logging.INFO, logger="worker.alerts"):
        alerts.run(detect)
    assert "(no_history)" in caplog.text
