"""Executes the "Refresh live" queue: `collect_requests` rows inserted by the API (RISKS D-05).

For every queued request: collect the source (`collectors.runner.run_collector`), then analyse all
pending mentions (`analysis.extract.run_pending`). The final state goes through
`db.finish_collect_request`. Nothing here raises: a request never stays 'running' and the worker keeps
going. Dependencies are injectable so the logic is testable without network or keys.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from db import db
from db.models import SOURCES
from settings import MissingSettingError, settings

logger = logging.getLogger("worker.requests")

DEFAULT_REFRESH_LIMIT = 100
DEFAULT_REFRESH_SINCE_DAYS = 7
ANALYSIS_KWARGS = {"batch_size": 20, "concurrency": 5}
MAX_ERROR_CHARS = 300


_first_tick_logged = False

# One writer (R-20, R-52): the queue (`tick`) and the scheduled jobs (`worker.schedule`) never collect at the
# same time. Both take this lock without waiting; whoever finds it taken skips this round.
COLLECTION_LOCK = threading.Lock()


class CollectionNotPossible(Exception):
    """The source could not be collected at all (unknown, disabled, paused, missing key)."""


@dataclass
class Deps:
    """Everything the executor needs from the outside; defaults are the real implementations."""

    get_collector: Callable[..., Any] | None = None
    source_config: Callable[[str], dict[str, Any]] | None = None
    enabled_sources: Callable[[], list[str]] | None = None
    run_collector: Callable[..., Any] | None = None
    run_pending: Callable[..., Any] | None = None
    unavailable_errors: tuple[type[Exception], ...] = field(default_factory=tuple)

    def resolved(self) -> "Deps":
        from analysis import extract
        from collectors import base, runner

        return Deps(
            get_collector=self.get_collector or base.get_collector,
            source_config=self.source_config or base.source_config,
            enabled_sources=self.enabled_sources or base.enabled_sources,
            run_collector=self.run_collector or runner.run_collector,
            run_pending=self.run_pending or extract.run_pending,
            unavailable_errors=self.unavailable_errors or (base.CollectorUnavailable, MissingSettingError),
        )


_SECRET = re.compile(r"(?i)\b(key|api_?key|token|secret|password|authorization)=[^&\s'\"]+")


def _short(text: str) -> str:
    # configured key values first (settings.redact), then anything that merely looks like a credential
    text = _SECRET.sub(r"\1=***", settings.redact(" ".join(str(text).split())))
    return text if len(text) <= MAX_ERROR_CHARS else text[: MAX_ERROR_CHARS - 1] + "…"


def _describe(exc: BaseException) -> str:
    return _short(f"{type(exc).__name__}: {exc}")


def _build_collector(source: str, deps: Deps) -> tuple[Any, dict[str, Any]]:
    if source not in SOURCES:
        raise CollectionNotPossible(f"unknown source '{source}'")
    if source not in deps.enabled_sources():
        raise CollectionNotPossible(f"source '{source}' is disabled in config/sources.yaml")
    try:
        config = deps.source_config(source)
        if config.get("paused"):
            raise CollectionNotPossible(f"source '{source}' is paused")
        return deps.get_collector(source, config), config
    except CollectionNotPossible:
        raise
    except deps.unavailable_errors as exc:
        raise CollectionNotPossible(_short(str(exc))) from exc


def _analyze(deps: Deps) -> tuple[int | None, str | None]:
    """Run the analysis; returns (items_analyzed, note). Never raises."""
    try:
        report = deps.run_pending(**ANALYSIS_KWARGS)
    except MissingSettingError as exc:
        return None, _short(f"analysis skipped: {exc}")
    except Exception as exc:  # noqa: BLE001 - nothing may leave the request in 'running'
        logger.exception("analysis crashed")
        return None, _short(f"analysis failed: {type(exc).__name__}")
    note = f"analysis stopped: {report.stopped}" if getattr(report, "stopped", None) else None
    return int(getattr(report, "done", 0) or 0), (_short(note) if note else None)


def execute_request(conn: sqlite3.Connection, request: sqlite3.Row, deps: Deps, *, now: datetime | None = None) -> str:
    """Run one claimed request to completion; returns its final status ('done' or 'failed')."""
    request_id, source = request["id"], request["source"]
    status: str = "failed"
    items_new: int | None = None
    items_analyzed: int | None = None
    error: str | None = None
    try:
        try:
            collector, config = _build_collector(source, deps)
            limit = int(config.get("refresh_limit") or DEFAULT_REFRESH_LIMIT)
            days = float(config.get("refresh_since_days") or DEFAULT_REFRESH_SINCE_DAYS)
            since = (now or datetime.now(timezone.utc)) - timedelta(days=days)
            summary = deps.run_collector(conn, collector, since, limit)
        except CollectionNotPossible as exc:
            error = str(exc)
            logger.warning("request %s (%s): %s", request_id, source, error)
        except Exception as exc:  # noqa: BLE001
            error = _describe(exc)
            logger.exception("request %s (%s): collection crashed", request_id, source)
        else:
            items_new = int(summary.new)
            if summary.error:
                error = _short(summary.error)
            else:
                status = "done"
            if status == "done" or items_new > 0:
                items_analyzed, note = _analyze(deps)
                if note:
                    error = _short(f"{error}; {note}") if error else note
    except Exception as exc:  # noqa: BLE001 - last line of defence
        status, error = "failed", _describe(exc)
        logger.exception("request %s (%s) crashed", request_id, source)
    try:
        db.finish_collect_request(
            conn, request_id, status=status, items_new=items_new, items_analyzed=items_analyzed, error=error
        )
    except Exception:  # noqa: BLE001
        logger.exception("request %s: could not write the final state", request_id)
    logger.info(
        "request %s (%s) -> %s new=%s analyzed=%s%s",
        request_id, source, status, items_new, items_analyzed, f" ({error})" if error else "",
    )
    return status


def process_queue(
    conn: sqlite3.Connection,
    deps: Deps | None = None,
    *,
    demo_mode: bool | None = None,
    now: datetime | None = None,
) -> int:
    """Take queued requests one by one until the queue is empty; returns how many were executed."""
    if settings.demo_mode if demo_mode is None else demo_mode:
        return 0  # DEMO_MODE: no collection, no analysis, the queue is left untouched
    deps = (deps or Deps()).resolved()
    executed = 0
    while True:
        try:
            request = db.claim_collect_request(conn)
        except sqlite3.Error:
            logger.exception("could not read the collect_requests queue")
            break
        if request is None:
            break
        execute_request(conn, request, deps, now=now)
        executed += 1
    return executed


def close_interrupted(conn: sqlite3.Connection) -> int:
    """At worker start: close requests left 'running' by a worker that stopped."""
    n = db.fail_interrupted_collect_requests(conn, "worker restarted")
    if n:
        logger.warning("%s collect request(s) were interrupted by a restart and were marked failed", n)
    return n


def tick() -> None:
    """Scheduler job: open the database, drain the queue, close. Never raises."""
    if settings.demo_mode:
        return
    if not COLLECTION_LOCK.acquire(blocking=False):
        logger.debug("collect request tick: a scheduled collection is running, the queue waits")
        return
    try:
        try:
            conn = db.connect()
        except Exception:  # noqa: BLE001
            logger.exception("collect request tick: cannot open the database")
            return
        try:
            executed = process_queue(conn)
            global _first_tick_logged
            level = logging.INFO if executed or not _first_tick_logged else logging.DEBUG
            _first_tick_logged = True
            logger.log(level, "collect request tick: %s request(s) executed", executed)
        except Exception:  # noqa: BLE001
            logger.exception("collect request tick failed")
        finally:
            conn.close()
    finally:
        COLLECTION_LOCK.release()
