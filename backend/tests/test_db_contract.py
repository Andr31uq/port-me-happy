import hashlib
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from db import db
from db.models import MentionAnalysis, sentiment_class
from settings import settings

from .conftest import make_raw, table_columns

ANALYSIS = {
    "id": db.mention_id("youtube", "c1"),
    "is_relevant": True,
    "language": "ro",
    "emotion": "frustration",
    "urgency": 3,
    "churn_intent": "decided",
    "migration": {"from": "vodafone", "to": "digi", "status": "declared"},
    "opinions": [
        {"brand": "vodafone", "service": "mobile", "category": "pricing", "sentiment": -0.8,
         "driver": "PUSH", "evidence": "telecom operator"},
        {"brand": "digi", "category": "pricing", "sentiment": 0.7, "driver": "PULL", "evidence": "test mention"},
    ],
}  # fmt: skip


def test_init_db_is_idempotent(db_path):
    db.init_db(db_path)
    db.init_db(db_path)
    conn = db.connect(db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    conn.close()
    assert {
        "raw_mentions", "analyses", "opinions", "alerts", "collection_runs", "llm_usage", "gold_labels",
        "eval_predictions", "collect_requests", "ask_cache", "v_mentions", "v_opinions",
    } <= names  # fmt: skip


def test_wal_mode(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_upsert_is_idempotent_and_keeps_analysis_state(conn):
    assert db.upsert_raw_mention(conn, make_raw()) is True
    conn.execute("UPDATE raw_mentions SET analysis_status = 'done'")
    assert db.upsert_raw_mention(conn, make_raw(likes=42, text="edited text")) is False
    conn.commit()
    rows = conn.execute("SELECT text, likes, analysis_status FROM raw_mentions").fetchall()
    assert len(rows) == 1
    assert rows[0]["likes"] == 42
    assert rows[0]["analysis_status"] == "done"
    assert rows[0]["text"] == "test mention about a telecom operator"


def test_mention_id_is_sha1_of_source_and_external_id():
    assert db.mention_id("youtube", "abc") == hashlib.sha1(b"youtube:abc").hexdigest()
    assert db.mention_id("youtube", "abc") != db.mention_id("reddit", "abc")


def test_read_only_connection_refuses_writes(conn, ro_conn):
    db.upsert_raw_mention(conn, make_raw())
    conn.commit()
    assert ro_conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError):
        ro_conn.execute("DELETE FROM raw_mentions")
    with pytest.raises(sqlite3.OperationalError):
        ro_conn.execute("INSERT INTO ask_cache VALUES ('q', 'q', '{}', 'm', 'now')")


def test_views_do_not_expose_private_columns(conn):
    for view in ("v_mentions", "v_opinions"):
        columns = table_columns(conn, view)
        assert columns, view
        assert not columns & {"raw_json", "author_hash", "external_id", "text_norm_hash"}, view


def test_save_analysis_replaces_previous_result(conn):
    db.upsert_raw_mention(conn, make_raw())
    analysis = MentionAnalysis.model_validate(ANALYSIS)
    for _ in range(2):
        db.save_analysis(conn, analysis, model="m", prompt_version="v1", county="BC")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM opinions").fetchone()[0] == 2
    row = conn.execute("SELECT * FROM v_mentions").fetchone()
    assert (row["migration_from"], row["migration_to"], row["county"]) == ("vodafone", "digi", "BC")
    assert conn.execute("SELECT analysis_status FROM raw_mentions").fetchone()[0] == "done"
    assert conn.execute("SELECT COUNT(*) FROM v_opinions WHERE county = 'BC'").fetchone()[0] == 2


def test_irrelevant_mentions_are_hidden_from_views(conn):
    db.upsert_raw_mention(conn, make_raw())
    analysis = MentionAnalysis.model_validate({**ANALYSIS, "is_relevant": False})
    db.save_analysis(conn, analysis, model="m", prompt_version="v1", county=None)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM v_mentions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM v_opinions").fetchone()[0] == 0


def test_analysis_model_rejects_out_of_range_values():
    with pytest.raises(ValueError):
        MentionAnalysis.model_validate({**ANALYSIS, "urgency": 9})
    bad_opinion = {**ANALYSIS["opinions"][0], "category": "weather"}
    with pytest.raises(ValueError):
        MentionAnalysis.model_validate({**ANALYSIS, "opinions": [bad_opinion]})


def test_normalize_text_folds_both_romanian_encodings():
    comma = "Ștefan țipă în Bacău"
    cedilla = "Ştefan ţipă  în\nBacău"
    assert db.normalize_text(comma) == db.normalize_text(cedilla) == "stefan tipa in bacau"
    assert db.text_norm_hash(comma) == db.text_norm_hash(cedilla)
    assert db.fix_diacritics(cedilla).startswith("Ștefan ț")


def test_to_utc_iso_converts_time_zones():
    bucharest = timezone(timedelta(hours=2))
    assert db.to_utc_iso(datetime(2026, 12, 9, 15, 30, tzinfo=bucharest)) == "2026-12-09T13:30:00Z"
    assert db.to_utc_iso(datetime(2026, 12, 9, 15, 30)) == "2026-12-09T15:30:00Z"


def test_author_hash_depends_on_salt_and_hides_the_id():
    first = db.author_hash("youtube", "user-1", "salt-a")
    assert first != db.author_hash("youtube", "user-1", "salt-b")
    assert "user-1" not in first and len(first) == 64
    assert db.author_hash("youtube", None, "salt-a") is None


def test_llm_usage_logs_cost_with_cache_tokens(conn, monkeypatch):
    for field, price in {
        "price_in_per_mtok_sonnet": 2.0,
        "price_out_per_mtok_sonnet": 10.0,
        "price_cache_read_per_mtok_sonnet": 0.10,
        "price_cache_write_per_mtok_sonnet": 2.50,
    }.items():
        monkeypatch.setattr(settings, field, price)
    cost = db.log_llm_usage(
        conn, model="claude-sonnet-5-5", purpose="extract",
        input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=1_000_000, cache_write_tokens=200_000,
    )  # fmt: skip
    assert cost == pytest.approx(2.0 + 1.0 + 0.10 + 0.50)
    assert db.llm_spend_usd(conn) == pytest.approx(cost)
    assert db.llm_spend_usd(conn, ["chat"]) == 0
    with pytest.raises(RuntimeError):
        settings.cost_usd("some-unknown-model", 1, 1)


def test_sentiment_classes():
    assert [sentiment_class(v) for v in (-0.8, -0.3, 0.0, 0.3, 0.31)] == ["neg", "neu", "neu", "neu", "pos"]


def test_collection_run_lifecycle(conn):
    run_id = db.start_collection_run(conn, "youtube")
    db.finish_collection_run(conn, run_id, items_new=3, items_total=5, est_cost_usd=0.0)
    row = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (run_id,)).fetchone()
    assert (row["status"], row["items_new"], row["items_total"]) == ("done", 3, 5)


def test_collection_spend_sums_finished_runs_per_source(conn):
    assert db.collection_spend_usd(conn) == 0.0
    for source, cost in (("reddit", 0.40), ("reddit", 0.10), ("trustpilot", 0.25), ("youtube", 0.0)):
        run_id = db.start_collection_run(conn, source)
        db.finish_collection_run(conn, run_id, items_new=1, items_total=1, est_cost_usd=cost)
    db.start_collection_run(conn, "reddit")  # still running: no cost logged yet
    assert db.collection_spend_usd(conn) == pytest.approx(0.75)
    assert db.collection_spend_usd(conn, ["reddit"]) == pytest.approx(0.50)
    assert db.collection_spend_usd(conn, ["reddit", "trustpilot"]) == pytest.approx(0.75)
    assert db.collection_spend_usd(conn, []) == 0.0


def test_collect_request_queue_lifecycle(conn):
    assert db.claim_collect_request(conn) is None
    first = db.enqueue_collect_request(conn, "youtube")
    second = db.enqueue_collect_request(conn, "reddit")

    claimed = db.claim_collect_request(conn)
    assert (claimed["id"], claimed["source"], claimed["status"]) == (first, "youtube", "running")
    assert claimed["started_at"].endswith("Z")
    db.finish_collect_request(conn, first, status="done", items_new=7, items_analyzed=5, error="analysis: budget reached")

    claimed = db.claim_collect_request(conn)
    assert claimed["id"] == second
    db.finish_collect_request(conn, second, status="failed", error="APIFY_TOKEN is not set")
    assert db.claim_collect_request(conn) is None

    rows = {r["id"]: r for r in conn.execute("SELECT * FROM collect_requests")}
    assert (rows[first]["status"], rows[first]["items_new"], rows[first]["items_analyzed"]) == ("done", 7, 5)
    assert rows[first]["error"] == "analysis: budget reached" and rows[first]["finished_at"]
    assert (rows[second]["status"], rows[second]["items_new"]) == ("failed", None)
    with pytest.raises(ValueError):
        db.finish_collect_request(conn, first, status="running")


def test_a_request_is_claimed_only_once(db_path):
    a, b = db.connect(db_path), db.connect(db_path)
    try:
        db.enqueue_collect_request(a, "youtube")
        assert db.claim_collect_request(a) is not None
        assert db.claim_collect_request(b) is None
    finally:
        a.close()
        b.close()


def test_interrupted_requests_are_closed_at_worker_start(conn):
    stuck = db.enqueue_collect_request(conn, "youtube")
    waiting = db.enqueue_collect_request(conn, "reddit")
    db.claim_collect_request(conn)
    assert db.fail_interrupted_collect_requests(conn, "worker restarted") == 1
    rows = {r["id"]: r for r in conn.execute("SELECT id, status, error FROM collect_requests")}
    assert (rows[stuck]["status"], rows[stuck]["error"]) == ("failed", "worker restarted")
    assert rows[waiting]["status"] == "queued"


def test_gold_labels_and_eval_predictions_are_replaced_per_mention(conn):
    mid = db.mention_id("youtube", "c1")
    db.save_gold_labels(conn, mid, {"is_relevant": "1", "brand": "digi", "sentiment": "neg"}, labeler="AB")
    db.save_gold_labels(conn, mid, {"is_relevant": "1", "brand": "orange"}, labeler="CD")
    labels = {r["field"]: (r["value"], r["labeler"]) for r in conn.execute("SELECT * FROM gold_labels")}
    assert labels == {"is_relevant": ("1", "CD"), "brand": ("orange", "CD")}

    for model, brand in (("model-a", "orange"), ("model-b", "digi"), ("model-a", "yoxo")):
        db.save_eval_predictions(
            conn, mid, model=model, prompt_version="v1", values={"is_relevant": "1", "brand": brand}
        )
    db.save_eval_predictions(conn, mid, model="model-a", prompt_version="v2", values={"brand": "digi"})
    rows = conn.execute(
        "SELECT model, prompt_version, field, value FROM eval_predictions ORDER BY model, prompt_version, field"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("model-a", "v1", "brand", "yoxo"),
        ("model-a", "v1", "is_relevant", "1"),
        ("model-a", "v2", "brand", "digi"),
        ("model-b", "v1", "brand", "digi"),
        ("model-b", "v1", "is_relevant", "1"),
    ]
    with pytest.raises(ValueError):
        db.save_gold_labels(conn, mid, {"age": "30"})
    with pytest.raises(ValueError):
        db.save_eval_predictions(conn, mid, model="m", prompt_version="v1", values={"segment": "b2c"})


def test_error_columns_never_store_secret_values(conn, monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "youtube_api_key", SecretStr("AIzaSy-stored-key"))
    leaky = "HttpError 403 when requesting https://youtube.googleapis.com/youtube/v3/search?key=AIzaSy-stored-key&q=digi"

    run_id = db.start_collection_run(conn, "youtube")
    db.finish_collection_run(conn, run_id, items_new=0, items_total=0, error=leaky)
    request_id = db.enqueue_collect_request(conn, "youtube")
    db.claim_collect_request(conn)
    db.finish_collect_request(conn, request_id, status="failed", error=leaky)
    other = db.enqueue_collect_request(conn, "youtube")
    db.claim_collect_request(conn)
    db.fail_interrupted_collect_requests(conn, "worker restarted, last call had key AIzaSy-stored-key")

    stored = [r[0] for r in conn.execute("SELECT error FROM collection_runs")]
    stored += [r[0] for r in conn.execute("SELECT error FROM collect_requests WHERE id IN (?, ?)", (request_id, other))]
    assert len(stored) == 3 and all("AIzaSy" not in e for e in stored)
    assert "search?key=***&q=digi" in stored[0]
