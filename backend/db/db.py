"""CONTRACT — SQLite access helpers.

Owned by the orchestrator (Lane 0). Rules (docs/ARHITECTURE.md §5, RISKS R-20):
- WAL + `busy_timeout=5000`; the worker is the only writer of data tables.
- The API reads through `connect(read_only=True)`; it may write only the technical tables
  `collect_requests`, `llm_usage` and `ask_cache`.
- `raw_json` and `author_hash` never leave this database (not in views, API responses or snapshots).
- Error text stored in `collection_runs.error` and `collect_requests.error` passes through
  `settings.redact()`: those columns are served by the API and are part of snapshots.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from settings import settings

from .models import GOLD_FIELDS, MentionAnalysis

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
# How long a writer waits for another writer. Several processes write at once (collections, analysis, the
# worker), and the bind-mounted volume of Docker Desktop on Windows is slow, so 5 s was not enough.
BUSY_TIMEOUT_MS = 30000

# Romanian letters exist in two encodings (cedilla vs comma-below); fold both before comparing text.
_CEDILLA_TO_COMMA = str.maketrans({"ş": "ș", "Ş": "Ș", "ţ": "ț", "Ţ": "Ț"})
_WHITESPACE = re.compile(r"\s+")


# --- time, ids, hashes ------------------------------------------------------


def utc_now() -> str:
    return to_utc_iso(datetime.now(timezone.utc))


def to_utc_iso(value: datetime) -> str:
    """ISO 8601 in UTC with second precision. Naive datetimes are taken as UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mention_id(source: str, external_id: str) -> str:
    return hashlib.sha1(f"{source}:{external_id}".encode("utf-8")).hexdigest()


def author_hash(source: str, author_id: str | None, salt: str) -> str | None:
    if not author_id:
        return None
    return hashlib.sha256(f"{source}{author_id}{salt}".encode("utf-8")).hexdigest()


def fix_diacritics(text: str) -> str:
    """Cedilla ş/ţ -> comma-below ș/ț, NFC."""
    return unicodedata.normalize("NFC", text).translate(_CEDILLA_TO_COMMA)


def normalize_text(text: str) -> str:
    """Lowercase, diacritics stripped, whitespace collapsed. Used for brand regex, dedup and cache keys."""
    decomposed = unicodedata.normalize("NFKD", fix_diacritics(text))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _WHITESPACE.sub(" ", stripped).strip().lower()


def text_norm_hash(text: str) -> str:
    return hashlib.sha1(normalize_text(text).encode("utf-8")).hexdigest()


# --- connections ------------------------------------------------------------


def latest_snapshot_path() -> Path:
    """Path of the snapshot named in `data/snapshots/latest.json` (written by scripts/snapshot.py)."""
    meta_path = settings.snapshots_dir / "latest.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    return settings.snapshots_dir / meta["file"]


def read_path() -> Path:
    """Database the API reads: the latest snapshot in DEMO_MODE, the live database otherwise."""
    return latest_snapshot_path() if settings.demo_mode else settings.db_path


def connect(path: Path | str | None = None, *, read_only: bool = False) -> sqlite3.Connection:
    """Open a connection. `read_only=True` uses SQLite `mode=ro`, so any write raises OperationalError."""
    if read_only:
        db_file = Path(path) if path is not None else read_path()
        # as_uri() percent-encodes the path (the repo may live in a folder with spaces).
        uri = f"{db_file.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_MS / 1000)
    else:
        db_file = Path(path) if path is not None else settings.db_path
        db_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_file, timeout=BUSY_TIMEOUT_MS / 1000)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path: Path | str | None = None) -> None:
    """Create tables, indexes and views. Safe to run on every start."""
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


# --- raw mentions (Lane 1) --------------------------------------------------

RAW_COLUMNS = (
    "id", "source", "external_id", "url", "parent_url", "parent_title", "text", "text_norm_hash",
    "lang", "author_hash", "rating", "likes", "replies", "place_county", "place_city", "brand_hint",
    "query", "created_at", "collected_at", "created_at_estimated", "is_candidate", "analysis_status",
    "skip_reason", "duplicate_of", "raw_json",
)  # fmt: skip

# Re-collecting an existing mention refreshes only its counters; text and analysis state are kept.
_UPSERT_SQL = f"""
INSERT INTO raw_mentions ({", ".join(RAW_COLUMNS)})
VALUES ({", ".join(":" + c for c in RAW_COLUMNS)})
ON CONFLICT(id) DO UPDATE SET
  likes = excluded.likes,
  replies = excluded.replies,
  rating = excluded.rating,
  collected_at = excluded.collected_at
"""


def upsert_raw_mention(conn: sqlite3.Connection, row: dict) -> bool:
    """Insert a `raw_mentions` row keyed by `id`; returns True when the mention is new.

    Missing optional columns default to NULL (`analysis_status` to 'pending', flags to 0).
    The caller commits.
    """
    params = {c: row.get(c) for c in RAW_COLUMNS}
    params["created_at_estimated"] = int(bool(params["created_at_estimated"]))
    params["is_candidate"] = int(bool(params["is_candidate"]))
    params["analysis_status"] = params["analysis_status"] or "pending"
    is_new = conn.execute("SELECT 1 FROM raw_mentions WHERE id = ?", (params["id"],)).fetchone() is None
    conn.execute(_UPSERT_SQL, params)
    return is_new


def start_collection_run(conn: sqlite3.Connection, source: str) -> int:
    cur = conn.execute(
        "INSERT INTO collection_runs (source, started_at, status) VALUES (?, ?, 'running')",
        (source, utc_now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def _safe_error(error: str | None) -> str | None:
    """Error text as it may be stored: secrets removed (an HTTP client's message can quote the URL, key included)."""
    return None if error is None else settings.redact(error)


def finish_collection_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    items_new: int,
    items_total: int,
    est_cost_usd: float = 0.0,
    error: str | None = None,
) -> None:
    conn.execute(
        """UPDATE collection_runs
           SET finished_at = ?, items_new = ?, items_total = ?, est_cost_usd = ?, status = ?, error = ?
           WHERE id = ?""",
        (utc_now(), items_new, items_total, est_cost_usd, "failed" if error else "done", _safe_error(error), run_id),
    )
    conn.commit()


def collection_spend_usd(conn: sqlite3.Connection, sources: Iterable[str] | None = None) -> float:
    """Total estimated collection cost logged in `collection_runs`, optionally limited to some sources.

    Used for the Apify cap (`APIFY_BUDGET_USD`). Runs that are still 'running' have no cost logged yet.
    """
    sql = "SELECT COALESCE(SUM(est_cost_usd), 0) FROM collection_runs"
    params: list[str] = []
    if sources is not None:
        params = list(sources)
        if not params:
            return 0.0
        sql += f" WHERE source IN ({', '.join('?' for _ in params)})"
    return float(conn.execute(sql, params).fetchone()[0])


# --- "Refresh live" queue (API inserts, worker executes) ---------------------


def enqueue_collect_request(conn: sqlite3.Connection, source: str) -> int:
    """Queue a collection for `source` and return the request id. Commits."""
    cur = conn.execute(
        "INSERT INTO collect_requests (source, status, requested_at) VALUES (?, 'queued', ?)",
        (source, utc_now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def claim_collect_request(conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Mark the oldest queued request as running and return it; None when the queue is empty. Commits.

    One UPDATE statement, so two workers can never claim the same request.
    """
    row = conn.execute(
        """UPDATE collect_requests SET status = 'running', started_at = ?
           WHERE status = 'queued'
             AND id = (SELECT id FROM collect_requests WHERE status = 'queued' ORDER BY requested_at, id LIMIT 1)
           RETURNING id, source, status, requested_at, started_at""",
        (utc_now(),),
    ).fetchone()
    conn.commit()
    return row


def finish_collect_request(
    conn: sqlite3.Connection,
    request_id: int,
    *,
    status: str,
    items_new: int | None = None,
    items_analyzed: int | None = None,
    error: str | None = None,
) -> None:
    """Close a request as 'done' or 'failed'. Commits.

    'failed' means the collection itself did not run or broke. A request whose collection worked is
    'done' even when the analysis did not finish; `error` then holds a short note (e.g. the budget stop).
    """
    if status not in ("done", "failed"):
        raise ValueError(f"a collect request finishes as 'done' or 'failed', not {status!r}")
    conn.execute(
        """UPDATE collect_requests
           SET status = ?, finished_at = ?, items_new = ?, items_analyzed = ?, error = ?
           WHERE id = ?""",
        (status, utc_now(), items_new, items_analyzed, _safe_error(error), request_id),
    )
    conn.commit()


def fail_interrupted_collect_requests(conn: sqlite3.Connection, error: str) -> int:
    """Close requests left 'running' by a worker that stopped; returns how many. Call at worker start. Commits."""
    cur = conn.execute(
        "UPDATE collect_requests SET status = 'failed', finished_at = ?, error = ? WHERE status = 'running'",
        (utc_now(), _safe_error(error)),
    )
    conn.commit()
    return int(cur.rowcount)


# --- analysis (Lane 2) ------------------------------------------------------


def save_analysis(
    conn: sqlite3.Connection,
    analysis: MentionAnalysis,
    *,
    model: str,
    prompt_version: str,
    county: str | None,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """Write one mention's analysis and its opinions, replacing any previous result. The caller commits."""
    conn.execute("DELETE FROM opinions WHERE mention_id = ?", (analysis.id,))
    conn.execute(
        """INSERT OR REPLACE INTO analyses (
             mention_id, model, prompt_version, is_relevant, language, emotion, urgency, churn_intent,
             migration_from, migration_to, migration_status, segment, life_stage, location_mentioned,
             county, sarcasm, summary, confidence, input_tokens, output_tokens, analyzed_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            analysis.id, model, prompt_version, int(analysis.is_relevant), analysis.language,
            analysis.emotion, analysis.urgency, analysis.churn_intent,
            analysis.migration.from_brand, analysis.migration.to_brand, analysis.migration.status,
            analysis.segment, analysis.life_stage, analysis.location_mentioned,
            county, int(analysis.sarcasm), analysis.summary, analysis.confidence,
            input_tokens, output_tokens, utc_now(),
        ),  # fmt: skip
    )
    conn.executemany(
        """INSERT INTO opinions (mention_id, brand, service, category, sentiment, driver, evidence)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        [
            (analysis.id, o.brand, o.service, o.category, o.sentiment, o.driver, o.evidence)
            for o in analysis.opinions
        ],
    )
    conn.execute("UPDATE raw_mentions SET analysis_status = 'done' WHERE id = ?", (analysis.id,))


def mark_analysis_failed(conn: sqlite3.Connection, mention_ids: Iterable[str]) -> None:
    conn.executemany(
        "UPDATE raw_mentions SET analysis_status = 'failed' WHERE id = ?", [(i,) for i in mention_ids]
    )


# --- gold set (Lane 2, scripts/gold_eval.py) ---------------------------------


def _check_gold_fields(values: dict[str, str]) -> None:
    unknown = sorted(set(values) - set(GOLD_FIELDS))
    if unknown:
        raise ValueError(f"not a gold field: {', '.join(unknown)} (allowed: {', '.join(GOLD_FIELDS)})")


def save_gold_labels(
    conn: sqlite3.Connection, mention_id: str, labels: dict[str, str], *, labeler: str | None = None
) -> None:
    """Replace the gold labels of one mention: one row per field of GOLD_FIELDS. The caller commits."""
    _check_gold_fields(labels)
    conn.execute("DELETE FROM gold_labels WHERE mention_id = ?", (mention_id,))
    conn.executemany(
        "INSERT INTO gold_labels (mention_id, field, value, labeler) VALUES (?, ?, ?, ?)",
        [(mention_id, field, value, labeler) for field, value in labels.items()],
    )


def save_eval_predictions(
    conn: sqlite3.Connection, mention_id: str, *, model: str, prompt_version: str, values: dict[str, str]
) -> None:
    """Replace one model's predictions for one gold mention (same fields as the labels). The caller commits."""
    _check_gold_fields(values)
    conn.execute(
        "DELETE FROM eval_predictions WHERE mention_id = ? AND model = ? AND prompt_version = ?",
        (mention_id, model, prompt_version),
    )
    now = utc_now()
    conn.executemany(
        """INSERT INTO eval_predictions (mention_id, model, prompt_version, field, value, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [(mention_id, model, prompt_version, field, value, now) for field, value in values.items()],
    )


# --- LLM budget -------------------------------------------------------------


def log_llm_usage(
    conn: sqlite3.Connection,
    *,
    model: str,
    purpose: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """Record one Claude call and return its estimated cost. Commits immediately so the budget is never lost."""
    cost = settings.cost_usd(model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens)
    conn.execute(
        """INSERT INTO llm_usage (model, purpose, input_tokens, output_tokens,
                                  cache_read_tokens, cache_write_tokens, est_cost_usd, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (model, purpose, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost, utc_now()),
    )
    conn.commit()
    return cost


def llm_spend_usd(conn: sqlite3.Connection, purposes: Iterable[str] | None = None) -> float:
    """Total estimated Claude spend, optionally limited to some purposes (e.g. ['extract', 'eval'])."""
    sql = "SELECT COALESCE(SUM(est_cost_usd), 0) FROM llm_usage"
    params: list[str] = []
    if purposes is not None:
        params = list(purposes)
        sql += f" WHERE purpose IN ({', '.join('?' for _ in params)})"
    return float(conn.execute(sql, params).fetchone()[0])
