"""Snapshot export/import (worker/snapshot.py and scripts/snapshot.py) on temporary databases."""

import importlib.util
import inspect
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from db import db
from settings import settings
from worker import snapshot

from .conftest import make_raw

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
MARKER = "RAWJSON-MARKER-7f3a9c1e"
HASH = "deadbeef" * 8


def _seed(conn) -> None:
    for i in range(3):
        db.upsert_raw_mention(
            conn,
            make_raw(f"s{i}", text=f"Orange mention number {i}", raw_json=json.dumps({"m": MARKER, "i": i, "pad": "x" * 6000}),
                     author_hash=HASH),
        )
    conn.execute(
        "INSERT INTO analyses (mention_id, model, prompt_version, is_relevant, language, analyzed_at) "
        "VALUES (?, 'm', 'v1', 1, 'ro', '2026-12-09T12:00:00Z')",
        (db.mention_id("youtube", "s0"),),
    )
    conn.execute(
        "INSERT INTO opinions (mention_id, brand, service, category, sentiment, driver, evidence) "
        "VALUES (?, 'Orange', 'mobil', 'pret', 'negative', 'PUSH', 'Orange mention')",
        (db.mention_id("youtube", "s0"),),
    )
    conn.execute("UPDATE raw_mentions SET analysis_status = 'done' WHERE external_id = 's0'")
    conn.commit()


@pytest.fixture
def seeded(conn, db_path, tmp_path):
    _seed(conn)
    return db_path, tmp_path / "snaps"


def _export(db_path, snaps, **kw):
    return snapshot.export_snapshot(db_path, snaps, tmp_dir=db_path.parent, **kw)


def test_snapshot_has_no_raw_json_or_author_hash(seeded):
    db_path, snaps = seeded
    result = _export(db_path, snaps)
    data = result.path.read_bytes()
    assert MARKER.encode() not in data
    assert HASH.encode() not in data
    assert b"someone" not in data
    ro = db.connect(result.path, read_only=True)
    try:
        assert ro.execute(
            "SELECT COUNT(*) FROM raw_mentions WHERE raw_json IS NOT NULL OR author_hash IS NOT NULL"
        ).fetchone()[0] == 0
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3
        assert ro.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert ro.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert ro.execute("SELECT COUNT(*) FROM v_mentions").fetchone()[0] >= 1
        assert ro.execute("SELECT COUNT(*) FROM v_opinions").fetchone()[0] == 1
    finally:
        ro.close()
    assert not list(result.path.parent.glob("*-wal")) and not list(result.path.parent.glob("*-shm"))


def test_source_keeps_raw_json_and_counts_match(seeded):
    db_path, snaps = seeded
    result = _export(db_path, snaps)
    src = db.connect(db_path, read_only=True)
    try:
        assert src.execute("SELECT COUNT(*) FROM raw_mentions WHERE raw_json LIKE ?", (f"%{MARKER}%",)).fetchone()[0] == 3
        assert src.execute("SELECT COUNT(*) FROM raw_mentions WHERE author_hash = ?", (HASH,)).fetchone()[0] == 3
        tables = [r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        snap = db.connect(result.path, read_only=True)
        try:
            for t in tables:
                assert src.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == snap.execute(
                    f"SELECT COUNT(*) FROM {t}"
                ).fetchone()[0], t
        finally:
            snap.close()
    finally:
        src.close()


def test_latest_json_and_latest_snapshot_path(seeded, monkeypatch):
    db_path, snaps = seeded
    result = _export(db_path, snaps)
    meta = json.loads((snaps / "latest.json").read_text(encoding="utf-8"))
    assert meta["file"] == result.path.name
    assert meta["counts"]["raw_mentions"] == 3
    monkeypatch.setattr(type(settings), "snapshots_dir", property(lambda self: snaps))
    assert db.latest_snapshot_path() == result.path


def test_export_works_while_a_writer_holds_wal(seeded):
    db_path, snaps = seeded
    writer = db.connect(db_path)
    try:
        writer.execute("BEGIN")
        db.upsert_raw_mention(writer, make_raw("uncommitted", raw_json=MARKER))
        result = _export(db_path, snaps)  # the uncommitted row is not part of the copy
    finally:
        writer.rollback()
        writer.close()
    ro = db.connect(result.path, read_only=True)
    try:
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3
    finally:
        ro.close()


def test_keep_prunes_old_but_never_the_latest(seeded):
    db_path, snaps = seeded
    snaps.mkdir()
    for name in ("voc_20200101T000000Z.db", "voc_20200102T000000Z.db", "voc_20200103T000000Z.db"):
        (snaps / name).write_bytes(b"old")
    result = _export(db_path, snaps, keep=2)
    names = sorted(p.name for p in snaps.glob("voc_*.db"))
    assert names == ["voc_20200103T000000Z.db", result.path.name]
    assert len(result.removed) == 2
    # latest.json points at the newest even when a "newer" name sorts after it
    assert json.loads((snaps / "latest.json").read_text())["file"] == result.path.name


def test_prune_protects_the_file_named_in_latest(tmp_path):
    for name in ("voc_20200101T000000Z.db", "voc_20300101T000000Z.db"):
        (tmp_path / name).write_bytes(b"x")
    snapshot.prune_snapshots(tmp_path, 1, protect="voc_20200101T000000Z.db")
    assert (tmp_path / "voc_20200101T000000Z.db").exists()


def test_failed_verification_leaves_nothing(seeded, monkeypatch):
    db_path, snaps = seeded
    snaps.mkdir()
    original = snapshot._scrub_and_verify
    monkeypatch.setattr(snapshot, "_scrub_and_verify", lambda tmp, expected: original(tmp, {**expected, "raw_mentions": 99}))
    with pytest.raises(snapshot.SnapshotError, match="row counts differ"):
        _export(db_path, snaps)
    assert list(snaps.iterdir()) == []
    assert not [p for p in db_path.parent.iterdir() if ".snapshot-" in p.name]


def test_interrupted_export_leaves_nothing_in_snapshots(seeded, monkeypatch):
    db_path, snaps = seeded
    snaps.mkdir()

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(snapshot.os, "replace", boom)
    with pytest.raises(KeyboardInterrupt):
        _export(db_path, snaps)
    assert list(snaps.iterdir()) == []
    assert not [p for p in db_path.parent.iterdir() if ".snapshot-" in p.name]


def test_missing_or_empty_database(tmp_path, db_path):
    snaps = tmp_path / "snaps"
    with pytest.raises(snapshot.SnapshotError, match="does not exist"):
        snapshot.export_snapshot(tmp_path / "nope.db", snaps)
    with pytest.raises(snapshot.SnapshotError, match="no mentions"):
        snapshot.export_snapshot(db_path, snaps, tmp_dir=db_path.parent)
    assert not snaps.exists() or list(snaps.iterdir()) == []


# --- import -------------------------------------------------------------------


def test_import_into_empty_location(seeded, tmp_path):
    db_path, snaps = seeded
    _export(db_path, snaps)
    target = tmp_path / "new" / "voc.db"
    assert snapshot.import_snapshot(target, snaps) is None
    conn = db.connect(target, read_only=True)
    try:
        assert conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()


def test_roundtrip_keeps_mentions_analyses_opinions(seeded, tmp_path):
    db_path, snaps = seeded
    _export(db_path, snaps)
    target = tmp_path / "rt" / "voc.db"
    snapshot.import_snapshot(target, snaps)
    a, b = db.connect(db_path, read_only=True), db.connect(target, read_only=True)
    try:
        for t in ("raw_mentions", "analyses", "opinions"):
            cols = "id, text, analysis_status" if t == "raw_mentions" else "*"
            q = f"SELECT {cols} FROM {t} ORDER BY 1"
            assert [tuple(r) for r in a.execute(q)] == [tuple(r) for r in b.execute(q)], t
        assert b.execute("SELECT COUNT(*) FROM opinions").fetchone()[0] == 1
    finally:
        a.close()
        b.close()


def test_import_refuses_database_with_mentions_and_force_backs_up(seeded, tmp_path):
    db_path, snaps = seeded
    _export(db_path, snaps)
    with pytest.raises(snapshot.SnapshotError, match="--force"):
        snapshot.import_snapshot(db_path, snaps)
    c = db.connect(db_path, read_only=True)
    try:
        assert c.execute("SELECT COUNT(*) FROM raw_mentions WHERE raw_json IS NOT NULL").fetchone()[0] == 3
    finally:
        c.close()
    backup = snapshot.import_snapshot(db_path, snaps, force=True)
    assert backup is not None and backup.exists() and ".bak-" in backup.name and backup.suffix == ".db"
    b = db.connect(backup, read_only=True)
    try:
        assert b.execute("SELECT COUNT(*) FROM raw_mentions WHERE raw_json IS NOT NULL").fetchone()[0] == 3
    finally:
        b.close()
    n = db.connect(db_path, read_only=True)
    try:
        assert n.execute("SELECT COUNT(*) FROM raw_mentions WHERE raw_json IS NOT NULL").fetchone()[0] == 0
    finally:
        n.close()


def test_import_errors_leave_target_untouched(seeded, tmp_path):
    db_path, snaps = seeded
    before = db_path.read_bytes()
    with pytest.raises(snapshot.SnapshotError, match="latest.json"):
        snapshot.import_snapshot(db_path, snaps, force=True)
    snaps.mkdir()
    (snaps / "latest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(snapshot.SnapshotError, match="not valid JSON"):
        snapshot.import_snapshot(db_path, snaps, force=True)
    (snaps / "latest.json").write_text(json.dumps({"file": "voc_missing.db"}), encoding="utf-8")
    with pytest.raises(snapshot.SnapshotError, match="does not exist"):
        snapshot.import_snapshot(db_path, snaps, force=True)
    (snaps / "latest.json").write_text(json.dumps({"file": "../voc.db"}), encoding="utf-8")
    with pytest.raises(snapshot.SnapshotError):
        snapshot.import_snapshot(db_path, snaps, force=True)
    (snaps / "voc_bad.db").write_bytes(b"this is not a database" * 50)
    with pytest.raises(snapshot.SnapshotError):
        snapshot.import_snapshot(db_path, snaps, file="voc_bad.db", force=True)
    assert db_path.read_bytes() == before


# --- CLI ---------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch, seeded):
    db_path, snaps = seeded
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("snapshot_script", SCRIPTS / "snapshot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(type(settings), "snapshots_dir", property(lambda self: snaps))

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["snapshot.py", *argv])
        return module.main()

    return run


def test_cli_export_and_exclusive_flags(cli, capsys, seeded):
    _, snaps = seeded
    assert cli("--export") == 0
    assert "snapshot written" in capsys.readouterr().out
    assert (snaps / "latest.json").exists()
    with pytest.raises(SystemExit):
        cli("--export", "--import")
    with pytest.raises(SystemExit):
        cli()


def test_cli_export_on_missing_db_fails_without_files(cli, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(settings, "db_path", tmp_path / "none" / "voc.db")
    snaps = tmp_path / "s"
    monkeypatch.setattr(type(settings), "snapshots_dir", property(lambda self: snaps))
    assert cli("--export") == 1
    assert "does not exist" in capsys.readouterr().err
    assert not snaps.exists()


def test_cli_import_refuses_then_forces(cli, capsys):
    assert cli("--export") == 0
    assert cli("--import") == 1
    assert "--force" in capsys.readouterr().err
    assert cli("--import", "--force") == 0


def test_vacuum_runs_even_without_secure_delete(seeded, monkeypatch):
    """Without VACUUM the old raw_json pages stay in the file when secure_delete is off (e.g. Windows builds)."""
    db_path, snaps = seeded
    real_connect = sqlite3.connect

    def connect(*a, **k):
        c = real_connect(*a, **k)
        c.execute("PRAGMA secure_delete=OFF")
        return c

    monkeypatch.setattr(snapshot.sqlite3, "connect", connect)
    result = _export(db_path, snaps)
    assert MARKER.encode() not in result.path.read_bytes()
    ro = db.connect(result.path, read_only=True)
    try:
        assert ro.execute("PRAGMA freelist_count").fetchone()[0] == 0
    finally:
        ro.close()


def test_scrub_without_vacuum_is_caught(seeded, monkeypatch):
    db_path, snaps = seeded
    snaps.mkdir()
    src = inspect.getsource(snapshot._scrub_and_verify)
    assert 'conn.execute("VACUUM")' in src
    namespace = dict(vars(snapshot))
    exec(src.replace('conn.execute("VACUUM")', "pass"), namespace)  # the same function, minus VACUUM
    monkeypatch.setattr(snapshot, "_scrub_and_verify", namespace["_scrub_and_verify"])
    with pytest.raises(snapshot.SnapshotError, match="free pages"):
        _export(db_path, snaps)
    assert list(snaps.iterdir()) == []


def test_prune_treats_hand_made_names_as_oldest_and_orders_suffixes(tmp_path):
    names = ["voc_handmade.db", "voc_20200101T000000Z.db", "voc_20200101T000000Z-1.db", "voc_20190101T000000Z.db"]
    for n in names:
        (tmp_path / n).write_bytes(b"x")
    snapshot.prune_snapshots(tmp_path, 2)
    assert sorted(p.name for p in tmp_path.glob("voc_*.db")) == ["voc_20200101T000000Z-1.db", "voc_20200101T000000Z.db"]


def test_cli_import_os_error_is_reported(cli, monkeypatch, capsys):
    assert cli("--export") == 0

    def boom(*a, **k):
        raise PermissionError("locked")

    monkeypatch.setattr(snapshot, "import_snapshot", boom)
    assert cli("--import", "--force") == 1
    assert "PermissionError" in capsys.readouterr().err


# --- paused sources stay out of the snapshot (docs/RISKS.md R-43) -------------------------------

PAUSED_TEXT = "PAUSED-SOURCE-TEXT-51c0ffee"


def _seed_paused(conn) -> str:
    """One forum post from a paused source, with everything that can hang on a mention."""
    mid = db.mention_id("softpedia", "p0")
    db.upsert_raw_mention(
        conn,
        make_raw("p0", id=mid, source="softpedia", text=f"Digi fibra {PAUSED_TEXT}",
                 url="https://forum.example/PAUSED-URL-9", raw_json=json.dumps({"m": MARKER}), author_hash=HASH),
    )  # fmt: skip
    conn.execute(
        "INSERT INTO analyses (mention_id, model, prompt_version, is_relevant, language, analyzed_at) "
        "VALUES (?, 'm', 'v1', 1, 'ro', '2026-12-09T12:00:00Z')",
        (mid,),
    )
    conn.execute(
        "INSERT INTO opinions (mention_id, brand, service, category, sentiment, driver, evidence) "
        "VALUES (?, 'Digi', 'fix', 'retea', 'positive', 'STAY', ?)",
        (mid, PAUSED_TEXT),
    )
    conn.execute("INSERT INTO gold_labels (mention_id, field, value, labeler) VALUES (?, 'brand', 'digi', 'x')", (mid,))
    conn.execute(
        "INSERT INTO eval_predictions (mention_id, model, prompt_version, field, value) VALUES (?, 'm', 'v1', 'brand', 'digi')",
        (mid,),
    )
    conn.execute(
        "INSERT INTO mention_embeddings (mention_id, model, dim, vector, text_hash, created_at) "
        "VALUES (?, 'm', 2, ?, 'h', '2026-12-09T12:00:00Z')",
        (mid, b"\x00" * 8),
    )
    conn.execute("INSERT INTO alerts (brand, summary, mention_ids) VALUES ('digi', ?, ?)", (PAUSED_TEXT, json.dumps([mid])))
    conn.execute(
        "INSERT INTO alerts (brand, summary, mention_ids) VALUES ('orange', 'kept', ?)",
        (json.dumps([db.mention_id("youtube", "s0")]),),
    )
    conn.execute("INSERT INTO collection_runs (source, status) VALUES ('softpedia', 'ok'), ('youtube', 'ok')")
    conn.commit()
    return mid


def test_paused_source_is_left_out_of_the_snapshot(seeded, conn):
    db_path, snaps = seeded
    mid = _seed_paused(conn)
    result = _export(db_path, snaps, exclude_sources=["softpedia"])
    assert result.excluded == {"softpedia": 1}
    data = result.path.read_bytes()
    for needle in (PAUSED_TEXT, "PAUSED-URL-9", mid, MARKER, HASH):
        assert needle.encode() not in data
    ro = db.connect(result.path, read_only=True)
    try:
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions WHERE source = 'softpedia'").fetchone()[0] == 0
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3
        for table in ("analyses", "opinions", "gold_labels", "eval_predictions", "mention_embeddings"):
            assert ro.execute(f"SELECT COUNT(*) FROM {table} WHERE mention_id = ?", (mid,)).fetchone()[0] == 0
        assert ro.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 1  # the youtube one stays
        assert [r[0] for r in ro.execute("SELECT summary FROM alerts")] == ["kept"]
        assert [r[0] for r in ro.execute("SELECT source FROM collection_runs")] == ["youtube"]
    finally:
        ro.close()
    assert json.loads((snaps / "latest.json").read_text(encoding="utf-8"))["excluded_sources"] == ["softpedia"]
    # the live database keeps everything
    assert conn.execute("SELECT COUNT(*) FROM raw_mentions WHERE source = 'softpedia'").fetchone()[0] == 1
    assert conn.execute("SELECT raw_json FROM raw_mentions WHERE id = ?", (mid,)).fetchone()[0]


def test_paused_sources_come_from_sources_yaml_by_default(seeded, conn, monkeypatch):
    from collectors import base as collectors_base

    # own config: the real sources.yaml has no paused source since Softpedia was resumed (2026-12-09)
    monkeypatch.setattr(
        collectors_base, "load_sources_config", lambda: {"sources": {"softpedia": {"enabled": True, "paused": "test"}}}
    )
    db_path, snaps = seeded
    _seed_paused(conn)
    result = _export(db_path, snaps)  # no exclude_sources: softpedia is paused in the config above
    assert result.excluded == {"softpedia": 1}
    assert PAUSED_TEXT.encode() not in result.path.read_bytes()


def test_nothing_to_export_when_every_mention_is_from_a_paused_source(conn, db_path, tmp_path):
    db.upsert_raw_mention(conn, make_raw("p0", id=db.mention_id("softpedia", "p0"), source="softpedia", text="Digi"))
    conn.commit()
    snaps = tmp_path / "snaps"
    with pytest.raises(snapshot.SnapshotError, match="paused source"):
        _export(db_path, snaps, exclude_sources=["softpedia"])
    assert not snaps.exists() or not list(snaps.iterdir())
    assert not list(db_path.parent.glob(".snapshot-*"))


def test_small_rows_without_vacuum_are_caught_by_the_byte_check(conn, db_path, tmp_path, monkeypatch):
    """Rows that fit in a page free no page when emptied, so the free-page guard alone would not notice."""
    for i in range(40):
        db.upsert_raw_mention(
            conn, make_raw(f"k{i}", text=f"Orange {i}", raw_json=json.dumps({"m": MARKER}), author_hash=f"{i:02d}" + HASH)
        )
    conn.commit()
    src = inspect.getsource(snapshot._scrub_and_verify).replace('conn.execute("VACUUM")', "pass")
    assert "VACUUM" not in src.split("def _scrub_and_verify")[1].split("check = ")[0].replace("by VACUUM", "")
    namespace = dict(vars(snapshot))
    exec(src, namespace)  # noqa: S102 - the module's own source, minus one line
    monkeypatch.setattr(snapshot, "_scrub_and_verify", namespace["_scrub_and_verify"])
    snaps = tmp_path / "snaps"
    with pytest.raises(snapshot.SnapshotError, match="still readable|free pages"):
        _export(db_path, snaps, exclude_sources=[])
    assert not snaps.exists() or not list(snaps.glob("voc_*.db"))


def test_import_stops_when_another_connection_still_reads_the_database(seeded, conn, monkeypatch):
    db_path, snaps = seeded
    _export(db_path, snaps)
    reader = sqlite3.connect(db_path)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3  # holds an old read snapshot
        db.upsert_raw_mention(conn, make_raw("late", text="Orange only in the WAL", raw_json="{}"))
        conn.commit()
        monkeypatch.setattr(snapshot, "_BUSY_TIMEOUT_S", 0.2)
        with pytest.raises(snapshot.SnapshotError, match="in use by another process"):
            snapshot.import_snapshot(db_path, snaps, force=True)
    finally:
        reader.close()
    assert not list(db_path.parent.glob("*.bak-*")) and not list(db_path.parent.glob(".import-*"))
    assert conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 4  # nothing moved, nothing lost


def test_cached_chat_answers_that_quote_a_paused_source_are_left_out(seeded, conn):
    db_path, snaps = seeded
    mid = _seed_paused(conn)
    quote = f"Digi fibra {PAUSED_TEXT}"
    rows = [
        ("by text", json.dumps({"answer": "a", "quotes": [{"text": quote}]})),
        ("by id", json.dumps({"answer": "b", "rows": [[mid, 1]]})),
        ("by url", json.dumps({"answer": "c", "quotes": [{"url": "https://forum.example/PAUSED-URL-9"}]})),
        # words of a removed mention that no mark can recognise: only the query shows where they came from
        ("by substr", json.dumps({"answer": "d", "sql": "SELECT upper(substr(text, 61)) FROM v_mentions", "rows": [["X"]]})),
        ("by evidence", json.dumps({"answer": "e", "sql": "SELECT o.evidence FROM v_opinions o", "rows": [["mid quote"]]})),
        ("by star", json.dumps({"answer": "f", "sql": "SELECT m.* FROM v_mentions m LIMIT 1", "rows": []})),
        ("no query", json.dumps({"answer": "Orange mention number 0", "quotes": []})),
        (
            "kept",
            json.dumps({
                "answer": "Orange mention number 0",
                "sql": "SELECT brand, 100.0 * SUM(sentiment = 'negative') / COUNT(*) FROM v_opinions GROUP BY brand",
                "quotes": [],
            }),
        ),
    ]
    for question, response in rows:
        conn.execute(
            "INSERT INTO ask_cache (question_norm, question, response_json, created_at) VALUES (?, ?, ?, '2026-12-09T12:00:00Z')",
            (question, question, response),
        )
    conn.commit()
    result = _export(db_path, snaps, exclude_sources=["softpedia"])
    assert PAUSED_TEXT.encode() not in result.path.read_bytes()
    ro = db.connect(result.path, read_only=True)
    try:
        assert [r[0] for r in ro.execute("SELECT question FROM ask_cache")] == ["kept"]
    finally:
        ro.close()
    assert conn.execute("SELECT COUNT(*) FROM ask_cache").fetchone()[0] == 8  # the live database is not touched


def test_a_kept_duplicate_of_a_paused_mention_loses_its_pointer(seeded, conn):
    db_path, snaps = seeded
    mid = _seed_paused(conn)
    conn.execute("UPDATE raw_mentions SET duplicate_of = ? WHERE external_id = 's1'", (mid,))
    conn.commit()
    result = _export(db_path, snaps, exclude_sources=["softpedia"])  # used to stop: the id was still in the file
    ro = db.connect(result.path, read_only=True)
    try:
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions WHERE duplicate_of IS NOT NULL").fetchone()[0] == 0
        assert ro.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 3
    finally:
        ro.close()
    assert mid.encode() not in result.path.read_bytes()


def test_the_final_check_stops_an_export_that_did_not_remove_a_paused_source(seeded, conn, monkeypatch):
    db_path, snaps = seeded
    _seed_paused(conn)
    monkeypatch.setattr(snapshot, "_drop_sources", lambda conn, sources: {})
    with pytest.raises(snapshot.SnapshotError, match="still readable|paused source"):
        _export(db_path, snaps, exclude_sources=["softpedia"])
    assert not snaps.exists() or not list(snaps.glob("voc_*.db"))
