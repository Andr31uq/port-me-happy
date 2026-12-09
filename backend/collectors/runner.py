"""Runner: turns collector output into `raw_mentions` rows (docs/ARHITECTURE.md §4-§5).

For every `RawMention` it computes id, author hash, normalised-text hash, language, the pre-filter
verdict and the duplicate link, then upserts through `db.upsert_raw_mention`. A bad mention or a
failing source is logged and counted; it never stops the rest.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from collectors import prefilter
from collectors.base import Collector
from db import db
from db.models import RawMention
from settings import settings

logger = logging.getLogger("collectors.runner")

# Commit after every mention. A collector waits on the network between two mentions; with a larger batch the
# write transaction stayed open during that wait and other writers (a second collection, the analysis, a
# maintenance script) failed with "database is locked" (first seen on 2026-12-09 with two processes writing).
COMMIT_EVERY = 1


@dataclass
class RunSummary:
    source: str
    run_id: int | None = None
    collected: int = 0  # mentions yielded by the collector and stored (new or already known)
    new: int = 0
    candidates: int = 0  # new mentions that passed the pre-filter
    skipped: Counter = field(default_factory=Counter)  # new mentions by skip_reason
    errors: int = 0
    error: str | None = None  # fatal error of the source, if any
    oldest: str | None = None
    newest: str | None = None
    est_cost_usd: float = 0.0

    def line(self) -> str:
        skipped = ", ".join(f"{k}={v}" for k, v in sorted(self.skipped.items())) or "-"
        window = f"{self.oldest} .. {self.newest}" if self.oldest else "-"
        status = f"FAILED: {self.error}" if self.error else "ok"
        return (
            f"[{self.source}] {status} | collected={self.collected} new={self.new} "
            f"candidates={self.candidates} skipped({skipped}) errors={self.errors} | created_at {window}"
        )


def build_row(
    mention: RawMention, conn: sqlite3.Connection, salt: str, collected_at: str | None = None
) -> dict:
    """The `raw_mentions` row for one mention, including the pre-filter verdict."""
    text = db.fix_diacritics(mention.text).strip()
    mid = db.mention_id(mention.source, mention.external_id)
    norm_hash = db.text_norm_hash(text)
    verdict = prefilter.evaluate(text, mention.brand_hint)

    skip_reason = verdict.skip_reason
    duplicate_of = None
    if skip_reason is None:
        # Same normalised text as an older mention (any source) -> not analysed twice.
        older = conn.execute(
            "SELECT id FROM raw_mentions WHERE text_norm_hash = ? AND id != ? "
            "ORDER BY created_at, collected_at LIMIT 1",
            (norm_hash, mid),
        ).fetchone()
        if older is not None:
            skip_reason, duplicate_of = "duplicate", older["id"]

    is_candidate = skip_reason is None
    return {
        "id": mid,
        "source": mention.source,
        "external_id": mention.external_id,
        "url": mention.url,
        "parent_url": mention.parent_url,
        "parent_title": mention.parent_title,
        "text": text,
        "text_norm_hash": norm_hash,
        "lang": verdict.lang,
        "author_hash": db.author_hash(mention.source, mention.author_id, salt),
        "rating": mention.rating,
        "likes": mention.likes,
        "replies": mention.replies,
        "place_county": mention.place_county,
        "place_city": mention.place_city,
        "brand_hint": mention.brand_hint,
        "query": mention.query,
        "created_at": db.to_utc_iso(mention.created_at),
        "collected_at": collected_at or db.utc_now(),
        "created_at_estimated": mention.created_at_estimated,
        "is_candidate": is_candidate,
        "analysis_status": "pending" if is_candidate else "skipped",
        "skip_reason": skip_reason,
        "duplicate_of": duplicate_of,
        "raw_json": json.dumps(mention.raw, ensure_ascii=False, default=str) if mention.raw else None,
    }


def run_collector(
    conn: sqlite3.Connection,
    collector: Collector,
    since: datetime,
    limit: int,
    salt: str | None = None,
) -> RunSummary:
    """Run one collector into the database. Never raises for source or mention errors."""
    if salt is None:
        salt = settings.require("author_hash_salt")

    summary = RunSummary(source=collector.source)
    summary.run_id = db.start_collection_run(conn, collector.source)
    pending_commit = 0
    try:
        iterator = iter(collector.collect(since, limit))
        while summary.collected + summary.errors < limit:
            try:
                mention = next(iterator)
            except StopIteration:
                break
            try:
                row = build_row(mention, conn, salt)
                is_new = db.upsert_raw_mention(conn, row)
            except Exception as exc:  # one bad mention must not stop the source
                summary.errors += 1
                logger.warning(
                    "[%s] skipped one mention: %s: %s", collector.source, type(exc).__name__, settings.redact(exc)
                )
                continue
            summary.collected += 1
            summary.oldest = min(filter(None, [summary.oldest, row["created_at"]]))
            summary.newest = max(filter(None, [summary.newest, row["created_at"]]))
            if is_new:
                summary.new += 1
                if row["is_candidate"]:
                    summary.candidates += 1
                else:
                    summary.skipped[row["skip_reason"]] += 1
            pending_commit += 1
            if pending_commit >= COMMIT_EVERY:
                conn.commit()
                pending_commit = 0
        close = getattr(iterator, "close", None)
        if close:
            close()
    except Exception as exc:  # the source itself failed; keep what was stored so far
        # a client error can quote the request URL with its key; the text is printed, logged and stored
        summary.error = settings.redact(f"{type(exc).__name__}: {exc}")
        logger.error("[%s] source failed: %s", collector.source, summary.error)
    finally:
        conn.commit()
        summary.est_cost_usd = float(getattr(collector, "est_cost_usd", 0.0) or 0.0)
        db.finish_collection_run(
            conn,
            summary.run_id,
            items_new=summary.new,
            items_total=summary.collected,
            est_cost_usd=summary.est_cost_usd,
            error=summary.error,
        )
    return summary
