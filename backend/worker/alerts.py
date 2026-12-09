"""Scheduled anomaly detection: the worker asks `analysis.anomalies.detect` for the last complete window.

Parameters come from the backtest on the first real snapshot (09.12.2026): with the volume we collect,
hourly windows are empty; weekly windows against an 8-week reference period are the ones that produce
alerts, and an alert must come from at least two threads so that the comment section of a single video
does not count as a wave (docs/RISKS.md R-34). `detect` is idempotent, so running it every hour only
writes an alert once; its summaries count against CHAT_BUDGET_USD.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from settings import settings

logger = logging.getLogger("worker.alerts")

DETECT_EVERY_MINUTES = 60
DETECT_KWARGS: dict[str, Any] = {
    "window_hours": 168,
    "baseline_days": 56,
    "min_threads": 2,
    "max_summaries": 5,
}


def run(detect: Callable[..., Any] | None = None) -> Any | None:
    """One detection pass. Never raises: a failure is logged (redacted) and the worker goes on."""
    try:
        if detect is None:
            from analysis import anomalies  # heavy import kept out of worker start-up

            detect = anomalies.detect
        report = detect(**DETECT_KWARGS)
    except Exception as exc:  # noqa: BLE001 - detection must never stop collection or the queue
        logger.error("anomaly detection failed: %s: %s", type(exc).__name__, settings.redact(exc))
        return None
    logger.info(
        "anomalies %s..%s: %d alert(s), %d new, %d summaries, $%.4f%s",
        getattr(report, "window_start", "?"),
        getattr(report, "window_end", "?"),
        len(getattr(report, "alerts", []) or []),
        int(getattr(report, "written", 0) or 0),
        int(getattr(report, "summaries", 0) or 0),
        float(getattr(report, "cost_usd", 0.0) or 0.0),
        f" ({note})" if (note := getattr(report, "skipped", None) or getattr(report, "summary_off", None)) else "",
    )
    return report
