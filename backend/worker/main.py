"""Worker entry point: `python -m worker.main` (run from /backend).

Skeleton from Phase 0: creates the database and keeps a scheduler alive.
Lane 1 adds the jobs (hourly collection + analysis, polling `collect_requests`).
"""

from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from db import db
from settings import settings

logger = logging.getLogger("worker")


def heartbeat() -> None:
    conn = db.connect(read_only=True)
    try:
        pending = conn.execute(
            "SELECT COUNT(*) FROM raw_mentions WHERE is_candidate = 1 AND analysis_status = 'pending'"
        ).fetchone()[0]
        queued = conn.execute("SELECT COUNT(*) FROM collect_requests WHERE status = 'queued'").fetchone()[0]
    finally:
        conn.close()
    logger.info("heartbeat: %s mentions pending analysis, %s collect requests queued", pending, queued)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    db.init_db()
    logger.info("worker started, database at %s", settings.db_path)
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(heartbeat, "interval", minutes=5, id="heartbeat")
    heartbeat()
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("worker stopped")


if __name__ == "__main__":
    main()
