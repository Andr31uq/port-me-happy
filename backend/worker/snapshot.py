"""Snapshot export / import (docs/ARHITECTURE.md §12, RISKS R-37).

`export_snapshot` builds a committable copy of the live database with `raw_json` and `author_hash`
emptied and without the rows of paused sources (docs/RISKS.md R-43), verifies it, and only then moves
it into `snapshots_dir` (atomically). A process that dies half way leaves at most a temporary file
outside the folder that is committed.

All functions take their paths as parameters so they can be tested on temporary databases.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from collectors import base as collectors_base
from db import db

logger = logging.getLogger("worker.snapshot")

LATEST_NAME = "latest.json"
SNAPSHOT_GLOB = "voc_*.db"
_SNAPSHOT_NAME = re.compile(r"^voc_[A-Za-z0-9_.\-]+\.db$")


_STAMPED = re.compile(r"^voc_(\d{8}T\d{6}Z)(?:-(\d+))?\.db$")


class SnapshotError(RuntimeError):
    """A snapshot operation failed; the message is shown to the user as is."""


@dataclass
class ExportResult:
    path: Path
    counts: dict[str, int]
    removed: list[Path]
    excluded: dict[str, int] = field(default_factory=dict)  # paused source -> mentions left out


# --- helpers ----------------------------------------------------------------


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _open_ro(path: Path) -> sqlite3.Connection:
    return db.connect(path, read_only=True)


def _table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {n: int(conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]) for n in names}


def _remove_db_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def _write_json_atomic(path: Path, payload: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_latest(snapshots_dir: Path) -> dict:
    """Parse `latest.json`; raises SnapshotError when it is missing or invalid."""
    meta_path = snapshots_dir / LATEST_NAME
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SnapshotError(f"{meta_path} does not exist: no snapshot has been exported yet") from None
    except (OSError, ValueError) as exc:
        raise SnapshotError(f"{meta_path} is not valid JSON ({type(exc).__name__})") from None
    name = meta.get("file") if isinstance(meta, dict) else None
    if not isinstance(name, str) or not _SNAPSHOT_NAME.match(name):
        raise SnapshotError(f"{meta_path} has no valid 'file' entry")
    return meta


# --- export -----------------------------------------------------------------

_MENTION_TABLES = ("opinions", "analyses", "gold_labels", "eval_predictions", "mention_embeddings")
_SOURCE_TABLES = ("collection_runs", "collect_requests")
_NEEDLE_SAMPLE = 50
_QUOTE_HEAD_CHARS = 60  # a quote in a cached answer is recognised by the first characters of the mention text
_QUOTE_MIN_CHARS = 25
_BUSY_TIMEOUT_S = 5.0  # how long the import waits for another process before it gives up


def _drop_sources(conn: sqlite3.Connection, sources: Sequence[str]) -> dict[str, int]:
    """Delete from the copy everything that belongs to `sources`; returns mentions removed per source."""
    marks = ",".join("?" * len(sources))
    in_sources = f"SELECT id FROM raw_mentions WHERE source IN ({marks})"
    removed = {
        r[0]: int(r[1])
        for r in conn.execute(f"SELECT source, COUNT(*) FROM raw_mentions WHERE source IN ({marks}) GROUP BY 1", sources)
    }
    gone = conn.execute(f"SELECT id, url, text FROM raw_mentions WHERE source IN ({marks})", sources).fetchall()
    ids = {r[0] for r in gone}
    tables = set(_table_counts(conn))
    if "ask_cache" in tables and gone:  # a cached chat answer that quotes a removed mention goes as well
        marks_of = [m for row in gone for m in _quote_marks(*row)]
        for key, question, response in conn.execute("SELECT question_norm, question, response_json FROM ask_cache").fetchall():
            haystack = f"{question}\n{response}"
            if any(m in haystack for m in marks_of) or _reads_free_text(response):
                conn.execute("DELETE FROM ask_cache WHERE question_norm = ?", (key,))
    for table in _MENTION_TABLES:
        if table in tables:
            conn.execute(f"DELETE FROM {table} WHERE mention_id IN ({in_sources})", sources)
    if "alerts" in tables:  # an alert that cites a removed mention goes as well
        for alert_id, raw in conn.execute("SELECT id, mention_ids FROM alerts").fetchall():
            try:
                linked = set(json.loads(raw or "[]"))
            except (ValueError, TypeError):
                linked = set()
            if linked & ids:
                conn.execute("DELETE FROM alerts WHERE id = ?", (alert_id,))
    for table in _SOURCE_TABLES:
        if table in tables:
            conn.execute(f"DELETE FROM {table} WHERE source IN ({marks})", sources)
    # a kept mention can be the duplicate of a removed one: the pointer would name a row that is gone
    conn.execute(f"UPDATE raw_mentions SET duplicate_of = NULL WHERE duplicate_of IN ({in_sources})", sources)
    conn.execute(f"DELETE FROM raw_mentions WHERE source IN ({marks})", sources)
    return removed


_FREE_TEXT_COLUMNS = re.compile(
    r"\b(text|parent_title|summary|evidence|location_mentioned)\b"
    r"|(?:\bselect\s+(?:distinct\s+)?|\.|,\s*)\*",  # SELECT *, m.*  (a product such as `100.0 * x` is not one)
    re.IGNORECASE,
)


def _reads_free_text(response_json: str) -> bool:
    """True when the cached answer's query touches a free-text column (or cannot be read).

    `substr(text, 61)`, `upper(text)` or an `evidence` taken from the middle of a mention carry the
    words of a removed mention without any of the marks below, so once a source is left out such an
    answer cannot be shown to be clean. Answers built only from counts and labels are kept.
    """
    try:
        sql = json.loads(response_json).get("sql")
    except (ValueError, TypeError, AttributeError):
        return True
    if not isinstance(sql, str) or not sql.strip():
        return True
    return bool(_FREE_TEXT_COLUMNS.search(sql))


def _quote_marks(mention_id: str, url: str | None, text: str | None) -> list[str]:
    """How a mention can show up inside a cached answer: its id, its URL, the start of its text
    (plain and as JSON escapes it)."""
    marks = [mention_id]
    if url:
        marks.append(url)
    head = (text or "")[:_QUOTE_HEAD_CHARS]
    if len(head) >= _QUOTE_MIN_CHARS:
        marks += [head, json.dumps(head)[1:-1], json.dumps(head, ensure_ascii=False)[1:-1]]
    return marks


def _needles(conn: sqlite3.Connection, sources: Sequence[str]) -> list[bytes]:
    """Values that must not appear anywhere in the published file, not even in a freed page."""
    found = [r[0] for r in conn.execute(
        "SELECT DISTINCT author_hash FROM raw_mentions WHERE length(author_hash) >= 16 LIMIT ?", (_NEEDLE_SAMPLE,)
    )]  # fmt: skip
    if sources:
        marks = ",".join("?" * len(sources))
        found += [r[0] for r in conn.execute(
            f"SELECT id FROM raw_mentions WHERE source IN ({marks}) AND length(id) >= 16 LIMIT ?",
            (*sources, _NEEDLE_SAMPLE),
        )]  # fmt: skip
    return [str(v).encode("utf-8") for v in found]


def _assert_absent(path: Path, needles: Sequence[bytes], sources: Sequence[str]) -> None:
    data = path.read_bytes()
    hits = sum(1 for n in needles if n in data)
    if hits:
        raise SnapshotError(f"verification failed: {hits} removed value(s) are still readable in the snapshot file")
    if sources:
        check = _open_ro(path)
        try:
            marks = ",".join("?" * len(sources))
            left = check.execute(f"SELECT COUNT(*) FROM raw_mentions WHERE source IN ({marks})", list(sources)).fetchone()[0]
        finally:
            check.close()
        if left:
            raise SnapshotError(f"verification failed: {left} mentions of a paused source are still in the snapshot")


def _scrub_and_verify(tmp: Path, expected: dict[str, int]) -> None:
    conn = sqlite3.connect(tmp)
    try:
        # freed pages must be removed by VACUUM, not zeroed by a SQLite build default (secure_delete)
        conn.execute("PRAGMA secure_delete=OFF")
        conn.execute("UPDATE raw_mentions SET raw_json = NULL, author_hash = NULL")
        conn.commit()
        conn.execute("VACUUM")
        mode = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if str(mode).lower() != "delete":
            raise SnapshotError(f"could not switch the snapshot to journal_mode=DELETE (got {mode})")
    finally:
        conn.close()

    check = _open_ro(tmp)
    try:
        free = check.execute("PRAGMA freelist_count").fetchone()[0]
        if free:
            raise SnapshotError(f"verification failed: {free} free pages left in the snapshot (VACUUM did not run)")
        leaked = check.execute(
            "SELECT COUNT(*) FROM raw_mentions WHERE raw_json IS NOT NULL OR author_hash IS NOT NULL"
        ).fetchone()[0]
        if leaked:
            raise SnapshotError(f"verification failed: {leaked} rows still have raw_json or author_hash")
        integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SnapshotError(f"verification failed: integrity_check says {integrity!r}")
        counts = _table_counts(check)
        if counts != expected:
            raise SnapshotError(f"verification failed: row counts differ ({counts} vs {expected})")
    finally:
        check.close()


def prune_snapshots(snapshots_dir: Path, keep: int, protect: str | None = None) -> list[Path]:
    """Delete all but the newest `keep` voc_*.db files; the one named `protect` is never deleted."""
    def order(p: Path) -> tuple[str, int]:
        m = _STAMPED.match(p.name)
        return (m.group(1), int(m.group(2) or 0)) if m else ("", 0)  # hand-made names count as oldest

    files = sorted(snapshots_dir.glob(SNAPSHOT_GLOB), key=order, reverse=True)
    removed: list[Path] = []
    for old in files[max(keep, 1) :]:
        if old.name == protect:
            continue
        old.unlink(missing_ok=True)
        removed.append(old)
    return removed


def export_snapshot(
    db_path: Path,
    snapshots_dir: Path,
    *,
    keep: int = 2,
    tmp_dir: Path | None = None,
    exclude_sources: Sequence[str] | None = None,
) -> ExportResult:
    """Write a verified snapshot of `db_path` into `snapshots_dir`.

    `exclude_sources`: sources whose rows stay in the local database only. The default (None) is the
    sources marked `paused` in sources.yaml, so no caller can publish them by forgetting the argument."""
    excluded = list(collectors_base.paused_sources() if exclude_sources is None else exclude_sources)
    db_path = Path(db_path)
    snapshots_dir = Path(snapshots_dir)
    tmp_dir = Path(tmp_dir) if tmp_dir is not None else snapshots_dir.parent
    if not db_path.is_file():
        raise SnapshotError(f"database {db_path} does not exist; nothing to export")

    try:
        src = _open_ro(db_path)
        try:
            has_table = src.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='raw_mentions'"
            ).fetchone()
            mentions = src.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] if has_table else 0
        finally:
            src.close()
    except sqlite3.Error as exc:
        raise SnapshotError(f"cannot read {db_path}: {exc}") from exc
    if not mentions:
        raise SnapshotError(f"{db_path} has no mentions; nothing to export")

    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f".snapshot-{_stamp()}-{os.getpid()}.tmp.db"
    try:
        # 1. consistent copy through the SQLite backup API (works while the worker writes in WAL)
        src = _open_ro(db_path)
        dest = sqlite3.connect(tmp)
        try:
            src.backup(dest)
            dest.commit()
            needles = _needles(dest, excluded)
            left_out = _drop_sources(dest, excluded) if excluded else {}
            dest.commit()
            expected = _table_counts(dest)
        finally:
            dest.close()
            src.close()
        if not expected.get("raw_mentions"):
            raise SnapshotError(
                f"nothing to export: every mention in {db_path} belongs to a paused source ({', '.join(excluded)})"
            )
        # 2-3. scrub, vacuum, journal_mode=DELETE, verify
        _scrub_and_verify(tmp, expected)
        _assert_absent(tmp, needles, excluded)
        # 4. publish
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        stamp = _stamp()
        final = snapshots_dir / f"voc_{stamp}.db"
        n = 1
        while final.exists():
            final = snapshots_dir / f"voc_{stamp}-{n}.db"
            n += 1
        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(tmp) + suffix).exists():
                raise SnapshotError(f"unexpected leftover {tmp.name}{suffix}")
        os.replace(tmp, final)
    except sqlite3.Error as exc:
        raise SnapshotError(f"export failed: {type(exc).__name__}: {exc}") from exc
    finally:
        _remove_db_files(tmp)

    _write_json_atomic(
        snapshots_dir / LATEST_NAME,
        {"file": final.name, "created_at": db.utc_now(), "counts": expected, "excluded_sources": excluded},
    )
    removed = prune_snapshots(snapshots_dir, keep, protect=final.name)
    logger.info("snapshot written: %s (%s mentions)", final.name, expected.get("raw_mentions"))
    return ExportResult(path=final, counts=expected, removed=removed, excluded=left_out)


# --- import -----------------------------------------------------------------


def _mention_count(path: Path) -> int:
    try:
        conn = _open_ro(path)
    except sqlite3.Error:
        return 0
    try:
        return int(conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0])
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


def import_snapshot(
    db_path: Path, snapshots_dir: Path, *, file: str | None = None, force: bool = False
) -> Path:
    """Install a snapshot as the live database. Returns the path of the backup of the old one, if any."""
    db_path = Path(db_path)
    snapshots_dir = Path(snapshots_dir)
    name = file if file else read_latest(snapshots_dir)["file"]
    if Path(name).name != name or not _SNAPSHOT_NAME.match(name):
        raise SnapshotError(f"'{name}' is not a snapshot file name (expected voc_*.db, no folders)")
    source = snapshots_dir / name
    if not source.is_file():
        raise SnapshotError(f"snapshot {source} does not exist")
    try:
        check = _open_ro(source)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0]
            has_table = check.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='raw_mentions'"
            ).fetchone()
        finally:
            check.close()
    except sqlite3.Error as exc:
        raise SnapshotError(f"{source} is not a readable database: {exc}") from exc
    if ok != "ok" or not has_table:
        raise SnapshotError(f"{source} is not a valid snapshot (integrity check or raw_mentions missing)")

    backup: Path | None = None
    if db_path.exists():
        if _mention_count(db_path) > 0 and not force:
            raise SnapshotError(
                f"{db_path} already has mentions (it is the only place with raw_json); use --force to replace it "
                "(the old database is kept as a backup)"
            )
        backup = db_path.with_name(f"{db_path.stem}.bak-{_stamp()}{db_path.suffix}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    staging = db_path.with_name(f".import-{os.getpid()}.tmp.db")
    try:
        shutil.copyfile(source, staging)
        if backup is not None:
            # Fold the WAL into the main file first, so a failed move cannot strand data in an orphan WAL.
            # A checkpoint that cannot finish means another process still uses the database: stop before
            # anything is moved.
            in_use = SnapshotError(
                f"{db_path} is in use by another process (is the worker or the API still running?); "
                "stop it and run the import again. Nothing was changed."
            )
            try:
                old_conn = sqlite3.connect(db_path, timeout=_BUSY_TIMEOUT_S)
                try:
                    row = old_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                finally:
                    old_conn.close()
            except sqlite3.OperationalError as exc:
                if "lock" in str(exc).lower() or "busy" in str(exc).lower():
                    raise in_use from None
                raise SnapshotError(f"cannot open {db_path} before replacing it: {exc}. Nothing was changed.") from None
            except sqlite3.DatabaseError:  # not a readable database: nothing in it to protect
                logger.warning("could not checkpoint %s before the move", db_path)
            else:
                if row and row[0]:
                    raise in_use
            for suffix in ("", "-wal", "-shm"):
                old = Path(str(db_path) + suffix)
                if old.exists():
                    os.replace(old, Path(str(backup) + suffix))
        os.replace(staging, db_path)
    finally:
        staging.unlink(missing_ok=True)
    db.init_db(db_path)
    logger.info("snapshot %s installed at %s", name, db_path)
    return backup
