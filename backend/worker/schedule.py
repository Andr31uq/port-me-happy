"""Scheduled (periodic) collection, opt-in per source in `config/sources.yaml`.

A source is collected on a timer only when its block (or `defaults`) has `schedule_minutes: <int>` (>= 15).
Nothing is scheduled by default. The job goes through the same gates as the CLI and the "Refresh live"
queue: `enabled`, `paused` (R-43), `get_collector`, `DEMO_MODE`, missing keys. Rules:

* One writer (R-20, R-52): scheduled runs and `requests.tick` share `requests.COLLECTION_LOCK`; a run that
  finds the lock taken is skipped, never queued. APScheduler adds `max_instances=1` and `coalesce=True`.
* A scheduled run only COLLECTS (R-53): analysing every pending mention needs an explicit cost approval.
  Flip `ANALYZE_AFTER_SCHEDULED_RUN` to change that in one place.
* Paid (Apify) sources are refused unless `schedule_allow_paid: true` is set on the source.
* Optional YouTube-style knobs: `schedule_queries_per_run` rotates through `queries` (derived from the clock,
  so a restart loses nothing), `schedule_max_videos` caps videos per run, `schedule_daily_units` caps the
  quota units the scheduler itself spends per UTC day (counted from `collector.units_used`).
"""

from __future__ import annotations

import logging
import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from db import db
from settings import MissingSettingError, settings
from worker import requests as wr

logger = logging.getLogger("worker.schedule")

# R-53: "Refresh live" analyses all pending mentions; a scheduled run must not do that on its own because
# analysing the whole volume needs Andrei's approval of the cost. Set to True to analyse after each run.
ANALYZE_AFTER_SCHEDULED_RUN = False

MIN_SCHEDULE_MINUTES = 15
DEFAULT_SCHEDULE_LIMIT = 100
DEFAULT_SCHEDULE_SINCE_DAYS = 2.0
FIRST_RUN_DELAY_SECONDS = (60, 120)  # first run after start, so `compose up` + "Refresh live" do not collide
STAGGER_SECONDS = 90  # extra delay per additional source; larger than the jitter range, so the order is fixed

# Sources that cost money per run (Apify actors). They need `schedule_allow_paid: true`.
PAID_SOURCES = frozenset({"reddit", "trustpilot", "google_maps", "facebook", "instagram"})
# Settings a source needs; every scheduled run also writes author hashes.
REQUIRED_SETTINGS: dict[str, tuple[str, ...]] = {"youtube": ("youtube_api_key",)}
APIFY_SETTINGS = ("apify_token",)
COMMON_SETTINGS = ("author_hash_salt",)

# Quota units spent today by the scheduler: source -> (UTC day, units). Reset by tests via `reset_state()`.
_units_today: dict[str, tuple[date, int]] = {}


def reset_state() -> None:
    _units_today.clear()


@dataclass
class Deps:
    """Everything the scheduler needs from the outside; defaults are the real implementations."""

    load_config: Callable[[], dict[str, Any]] | None = None
    get_collector: Callable[..., Any] | None = None
    source_config: Callable[[str], dict[str, Any]] | None = None
    enabled_sources: Callable[[], list[str]] | None = None
    run_collector: Callable[..., Any] | None = None
    run_pending: Callable[..., Any] | None = None
    connect: Callable[[], sqlite3.Connection] | None = None
    missing_settings: Callable[[tuple[str, ...]], list[str]] | None = None
    unavailable_errors: tuple[type[Exception], ...] = field(default_factory=tuple)
    rng: random.Random | None = None

    def resolved(self) -> "Deps":
        from collectors import base, runner

        run_pending = self.run_pending
        if run_pending is None and ANALYZE_AFTER_SCHEDULED_RUN:
            from analysis import extract

            run_pending = extract.run_pending
        return Deps(
            load_config=self.load_config or base.load_sources_config,
            get_collector=self.get_collector or base.get_collector,
            source_config=self.source_config or base.source_config,
            enabled_sources=self.enabled_sources or base.enabled_sources,
            run_collector=self.run_collector or runner.run_collector,
            run_pending=run_pending,
            connect=self.connect or db.connect,
            missing_settings=self.missing_settings or (lambda names: settings.missing(*names)),
            unavailable_errors=self.unavailable_errors or (base.CollectorUnavailable, MissingSettingError),
            rng=self.rng or random.Random(),
        )


# --- configuration -----------------------------------------------------------


def schedule_minutes(config: dict[str, Any]) -> int | None:
    """Interval from the merged config; None when scheduling is off or the value is rejected (logged)."""
    value = config.get("schedule_minutes")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        logger.warning("schedule_minutes=%r is not an integer: scheduled collection skipped", value)
        return None
    if value < MIN_SCHEDULE_MINUTES:
        logger.warning(
            "schedule_minutes=%s is below the minimum of %s minutes: scheduled collection skipped",
            value, MIN_SCHEDULE_MINUTES,
        )
        return None
    return value


def schedule_problem(source: str, config: dict[str, Any]) -> str | None:
    """Why `source` must not be collected on a timer (paused, paid without the flag), or None."""
    if config.get("paused"):
        return "source is paused"
    if source in PAID_SOURCES and config.get("schedule_allow_paid") is not True:
        return "paid (Apify) source: set schedule_allow_paid: true on the source to allow it"
    return None


def required_settings(source: str) -> tuple[str, ...]:
    own = REQUIRED_SETTINGS.get(source) or (APIFY_SETTINGS if source in PAID_SOURCES else ())
    return own + COMMON_SETTINGS


def select_queries(config: dict[str, Any], minutes: int, now: datetime) -> list[str]:
    """The slice of `queries` for this run: `schedule_queries_per_run` of them, rotating with the clock."""
    queries = list(config.get("queries") or [])
    per_run = config.get("schedule_queries_per_run")
    if not queries or not per_run or int(per_run) >= len(queries):
        return queries
    per_run = int(per_run)
    slot = int(now.timestamp() // (minutes * 60))
    start = (slot * per_run) % len(queries)
    return [queries[(start + i) % len(queries)] for i in range(per_run)]


def run_config(config: dict[str, Any], minutes: int, now: datetime) -> dict[str, Any]:
    """The source config for one scheduled run (query rotation and video cap applied)."""
    out = dict(config)
    if "queries" in config:
        out["queries"] = select_queries(config, minutes, now)
    if config.get("schedule_max_videos"):
        out["max_videos"] = int(config["schedule_max_videos"])
    return out


# --- the job -----------------------------------------------------------------


def _pending(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM raw_mentions WHERE is_candidate = 1 AND analysis_status = 'pending'"
    ).fetchone()[0]


def _units_left(source: str, config: dict[str, Any], today: date) -> int | None:
    cap = config.get("schedule_daily_units")
    if not cap:
        return None
    day, used = _units_today.get(source, (today, 0))
    return int(cap) - (used if day == today else 0)


def _add_units(source: str, units: int, today: date) -> None:
    day, used = _units_today.get(source, (today, 0))
    _units_today[source] = (today, (used if day == today else 0) + units)


def run_source(source: str, deps: Deps | None = None, *, now: datetime | None = None) -> str:
    """One scheduled collection of `source`. Never raises; returns a short outcome word for tests and logs."""
    if settings.demo_mode:
        return "demo"
    deps = (deps or Deps()).resolved()
    now = now or datetime.now(timezone.utc)
    if not wr.COLLECTION_LOCK.acquire(blocking=False):
        logger.info("scheduled collection of %s skipped: another collection is running", source)
        return "busy"
    try:
        return _run_locked(source, deps, now)
    except Exception:  # noqa: BLE001 - nothing may stop the scheduler
        logger.exception("scheduled collection of %s crashed", source)
        return "crashed"
    finally:
        wr.COLLECTION_LOCK.release()


def _run_locked(source: str, deps: Deps, now: datetime) -> str:
    try:
        config = deps.source_config(source)
    except deps.unavailable_errors as exc:
        logger.warning("scheduled collection of %s skipped: %s", source, wr._short(str(exc)))
        return "unavailable"
    minutes = schedule_minutes(config)
    if minutes is None:
        return "off"
    problem = schedule_problem(source, config)
    if problem:
        logger.warning("scheduled collection of %s skipped: %s", source, problem)
        return "refused"
    left = _units_left(source, config, now.date())
    if left is not None and left <= 0:
        logger.warning("scheduled collection of %s skipped: daily quota budget for scheduled runs used up", source)
        return "quota"
    cfg = run_config(config, minutes, now)
    req_deps = wr.Deps(
        get_collector=deps.get_collector,
        source_config=lambda _s: cfg,
        enabled_sources=deps.enabled_sources,
        unavailable_errors=deps.unavailable_errors,
    )
    try:
        collector, _ = wr._build_collector(source, req_deps)
    except wr.CollectionNotPossible as exc:
        logger.warning("scheduled collection of %s skipped: %s", source, exc)
        return "unavailable"
    limit = int(config.get("schedule_limit") or DEFAULT_SCHEDULE_LIMIT)
    days = float(config.get("schedule_since_days") or DEFAULT_SCHEDULE_SINCE_DAYS)
    since = now - timedelta(days=days)
    try:
        conn = deps.connect()
    except Exception:  # noqa: BLE001
        logger.exception("scheduled collection of %s: cannot open the database", source)
        return "failed"
    try:
        try:
            summary = deps.run_collector(conn, collector, since, limit)
        except deps.unavailable_errors as exc:
            logger.warning("scheduled collection of %s skipped: %s", source, wr._short(str(exc)))
            return "unavailable"
        except Exception as exc:  # noqa: BLE001
            logger.error("scheduled collection of %s failed: %s", source, wr._describe(exc))
            return "failed"
        units = getattr(collector, "units_used", None)
        if isinstance(units, int) and units:
            _add_units(source, units, now.date())
        status = "failed" if summary.error else "ok"
        logger.info(
            "scheduled collection of %s: %s new=%s collected=%s queries=%s%s; %s mention(s) pending analysis",
            source, status, summary.new, summary.collected,
            len(cfg.get("queries") or []) or "-",
            f" units={units}" if isinstance(units, int) else "",
            _pending(conn),
        )
        if ANALYZE_AFTER_SCHEDULED_RUN and deps.run_pending is not None:
            wr._analyze(wr.Deps(run_pending=deps.run_pending))
        return status
    finally:
        conn.close()


# --- registration ------------------------------------------------------------


def register_jobs(
    scheduler: Any, deps: Deps | None = None, *, now: datetime | None = None, demo_mode: bool | None = None
) -> list[str]:
    """Add one interval job per source that opted in. Returns the sources registered. Never raises."""
    if settings.demo_mode if demo_mode is None else demo_mode:
        return []  # DEMO_MODE: nothing is collected
    deps = (deps or Deps()).resolved()
    now = now or datetime.now(timezone.utc)
    try:
        cfg = deps.load_config()
    except Exception:  # noqa: BLE001
        logger.exception("cannot read config/sources.yaml: no scheduled collection")
        return []
    defaults = cfg.get("defaults") or {}
    registered: list[str] = []
    for source, block in (cfg.get("sources") or {}).items():
        config = {**defaults, **(block or {})}
        minutes = schedule_minutes(config)
        if minutes is None:
            continue
        if not config.get("enabled"):
            logger.warning("scheduled collection of %s skipped: source is disabled", source)
            continue
        problem = schedule_problem(source, config)
        if problem:
            logger.warning("scheduled collection of %s skipped: %s", source, problem)
            continue
        missing = deps.missing_settings(required_settings(source))
        if missing:
            logger.warning(
                "scheduled collection of %s skipped: %s not set (see .env.example)", source, ", ".join(missing)
            )
            continue
        delay = deps.rng.uniform(*FIRST_RUN_DELAY_SECONDS) + STAGGER_SECONDS * len(registered)
        scheduler.add_job(
            run_source,
            "interval",
            args=[source],
            minutes=minutes,
            id=f"scheduled_{source}",
            max_instances=1,
            coalesce=True,
            next_run_time=now + timedelta(seconds=delay),
        )
        registered.append(source)
        logger.info("scheduled collection of %s every %s min, first run in %.0f s", source, minutes, delay)
    if not registered:
        logger.info("no source has scheduled collection enabled (schedule_minutes in config/sources.yaml)")
    return registered
