"""Worker entry point: `python -m worker.main` (run from /backend).

Creates the database, closes requests interrupted by a restart and polls `collect_requests`
(the "Refresh live" button) every few seconds. Sources that opted in with `schedule_minutes` in
`config/sources.yaml` are also collected on a timer (`worker/schedule.py`), and anomaly detection runs
every hour (`worker/alerts.py`). With DEMO_MODE=true nothing is collected, analysed or detected.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.blocking import BlockingScheduler

from db import db
from settings import install_log_redaction, settings
from worker import alerts
from worker import requests as collect_requests
from worker import schedule

logger = logging.getLogger("worker")

REQUEST_POLL_SECONDS = 10


def heartbeat() -> None:
    try:
        conn = db.connect(read_only=True)
        try:
            pending = conn.execute(
                "SELECT COUNT(*) FROM raw_mentions WHERE is_candidate = 1 AND analysis_status = 'pending'"
            ).fetchone()[0]
            queued = conn.execute("SELECT COUNT(*) FROM collect_requests WHERE status = 'queued'").fetchone()[0]
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - e.g. DEMO_MODE without a snapshot: one short line, no traceback
        logger.warning("heartbeat: database not readable (%s: %s)", type(exc).__name__, settings.redact(exc))
        return
    logger.info("heartbeat: %s mentions pending analysis, %s collect requests queued", pending, queued)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    install_log_redaction()  # keys never reach the logs, not even inside a client's traceback
    db.init_db()
    logger.info("worker started, database at %s", settings.db_path)
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(heartbeat, "interval", minutes=5, id="heartbeat")
    if settings.demo_mode:
        logger.warning("DEMO_MODE=true: the worker does not collect or analyse; collect requests stay queued")
    else:
        conn = db.connect()
        try:
            collect_requests.close_interrupted(conn)
        except Exception:  # noqa: BLE001 - a locked database must not stop the worker
            logger.exception("could not close interrupted collect requests")
        finally:
            conn.close()
        scheduler.add_job(
            collect_requests.tick,
            "interval",
            seconds=REQUEST_POLL_SECONDS,
            id="collect_requests",
            max_instances=1,
            coalesce=True,
        )
        try:
            schedule.register_jobs(scheduler)
        except Exception:  # noqa: BLE001 - a bad schedule config must not stop the queue
            logger.exception("could not register scheduled collection jobs")
        scheduler.add_job(
            alerts.run,
            "interval",
            minutes=alerts.DETECT_EVERY_MINUTES,
            id="anomalies",
            max_instances=1,
            coalesce=True,
            next_run_time=datetime.now(timezone.utc) + timedelta(minutes=3),
        )
    try:
        heartbeat()
    except Exception:  # noqa: BLE001 - e.g. DEMO_MODE without a snapshot yet; the worker must still start
        logger.exception("first heartbeat failed")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("worker stopped")


if __name__ == "__main__":
    main()
