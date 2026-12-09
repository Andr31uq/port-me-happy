"""Runner: row building, dedup, idempotent upsert, run bookkeeping and error isolation (temp database)."""

from datetime import datetime, timedelta, timezone

import pytest

from collectors import base, runner
from db import db
from db.models import RawMention

SALT = "test-salt"
SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def mention(external_id="c1", text="Am semnal prost la Orange de o saptamana", **kw) -> RawMention:
    fields = {
        "source": "youtube",
        "external_id": external_id,
        "text": text,
        "created_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone(timedelta(hours=2))),
        "author_id": "channel-1",
        "likes": 3,
        "raw": {"snippet": "x", "videoId": "v1"},
    }
    fields.update(kw)
    return RawMention(**fields)


class FakeCollector:
    source = "youtube"
    est_cost_usd = 0.0

    def __init__(self, items, fail_after: Exception | None = None):
        self.items, self.fail_after = items, fail_after

    def collect(self, since, limit):
        yield from self.items
        if self.fail_after:
            raise self.fail_after


def rows(conn):
    return {r["external_id"]: r for r in conn.execute("SELECT * FROM raw_mentions")}


def test_row_is_built_by_the_contract_rules(conn):
    summary = runner.run_collector(conn, FakeCollector([mention()]), SINCE, 10, salt=SALT)
    row = rows(conn)["c1"]
    assert (summary.collected, summary.new, summary.candidates) == (1, 1, 1)
    assert row["id"] == db.mention_id("youtube", "c1")
    assert row["author_hash"] == db.author_hash("youtube", "channel-1", SALT)
    assert row["text_norm_hash"] == db.text_norm_hash(row["text"])
    assert row["created_at"] == "2026-12-01T08:00:00Z"  # +02:00 -> UTC
    assert (row["lang"], row["is_candidate"], row["analysis_status"], row["skip_reason"]) == ("ro", 1, "pending", None)
    assert '"videoId": "v1"' in row["raw_json"]
    assert "channel-1" not in str(dict(row))  # the author id is never stored as is


def test_skipped_mentions_carry_a_reason(conn):
    items = [
        mention("a", text="Orange prost"),  # too short
        mention("b", text="My Orange subscription is too expensive and support never answers"),
        mention("c", text="Nu am semnal deloc in zona asta de mult timp"),  # no brand
    ]
    summary = runner.run_collector(conn, FakeCollector(items), SINCE, 10, salt=SALT)
    got = rows(conn)
    assert [got[k]["skip_reason"] for k in "abc"] == ["too_short", "not_romanian", "no_brand"]
    assert all(got[k]["analysis_status"] == "skipped" and got[k]["is_candidate"] == 0 for k in "abc")
    assert dict(summary.skipped) == {"too_short": 1, "not_romanian": 1, "no_brand": 1}
    assert summary.candidates == 0


def test_brand_hint_makes_a_brandless_text_a_candidate(conn):
    text = "Nu am semnal deloc in zona asta de mult timp"
    runner.run_collector(conn, FakeCollector([mention("h", text=text, brand_hint="digi")]), SINCE, 10, salt=SALT)
    assert rows(conn)["h"]["is_candidate"] == 1


def test_duplicate_text_points_to_the_first_mention(conn):
    first = mention("first", text="Am semnal prost la Orange de o saptamana")
    # same text after normalisation (case, diacritics, spaces), different source and id
    again = mention("second", text="  AM semnal prost la  ORANGE de o săptămână ", source="softpedia")
    summary = runner.run_collector(conn, FakeCollector([first, again]), SINCE, 10, salt=SALT)
    got = rows(conn)
    assert got["second"]["skip_reason"] == "duplicate"
    assert got["second"]["duplicate_of"] == got["first"]["id"]
    assert got["second"]["analysis_status"] == "skipped" and got["second"]["is_candidate"] == 0
    assert (summary.candidates, summary.skipped["duplicate"]) == (1, 1)


def test_upsert_is_idempotent_and_only_refreshes_counters(conn):
    runner.run_collector(conn, FakeCollector([mention(likes=3)]), SINCE, 10, salt=SALT)
    conn.execute("UPDATE raw_mentions SET analysis_status = 'done'")
    conn.commit()
    changed = mention(likes=9, text="Text complet schimbat despre Orange si despre semnal")
    second = runner.run_collector(conn, FakeCollector([changed]), SINCE, 10, salt=SALT)
    assert conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 1
    row = rows(conn)["c1"]
    assert row["likes"] == 9
    assert row["text"].startswith("Am semnal prost")  # text and analysis state untouched
    assert row["analysis_status"] == "done"
    assert (second.collected, second.new, second.candidates) == (1, 0, 0)


def test_rerun_of_a_duplicate_does_not_change_its_state(conn):
    items = [mention("a"), mention("b")]
    runner.run_collector(conn, FakeCollector(items), SINCE, 10, salt=SALT)
    runner.run_collector(conn, FakeCollector(items), SINCE, 10, salt=SALT)
    got = rows(conn)
    assert (got["a"]["skip_reason"], got["b"]["skip_reason"]) == (None, "duplicate")
    assert conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 2


def test_collection_run_is_recorded(conn):
    summary = runner.run_collector(conn, FakeCollector([mention("a"), mention("b", text="Orange prost")]), SINCE, 10, salt=SALT)
    run = conn.execute("SELECT * FROM collection_runs WHERE id = ?", (summary.run_id,)).fetchone()
    assert (run["source"], run["status"], run["items_new"], run["items_total"]) == ("youtube", "done", 2, 2)
    assert run["finished_at"] and run["error"] is None


def test_limit_is_respected(conn):
    items = [mention(f"m{i}", text=f"Comentariu numarul {i} despre Orange si semnalul") for i in range(10)]
    summary = runner.run_collector(conn, FakeCollector(items), SINCE, 4, salt=SALT)
    assert summary.collected == 4 and conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 4


def test_a_bad_mention_does_not_stop_the_rest(conn, monkeypatch):
    real = runner.build_row

    def flaky(m, c, salt, collected_at=None):
        if m.external_id == "bad":
            raise ValueError("boom")
        return real(m, c, salt, collected_at)

    monkeypatch.setattr(runner, "build_row", flaky)
    items = [mention("a"), mention("bad"), mention("c", text="Digi are internet bun in zona mea")]
    summary = runner.run_collector(conn, FakeCollector(items), SINCE, 10, salt=SALT)
    assert (summary.collected, summary.errors, summary.error) == (2, 1, None)
    assert set(rows(conn)) == {"a", "c"}


def test_a_failing_source_keeps_what_it_stored_and_is_marked_failed(conn):
    collector = FakeCollector([mention("a")], fail_after=RuntimeError("connection reset"))
    summary = runner.run_collector(conn, collector, SINCE, 10, salt=SALT)
    assert summary.error == "RuntimeError: connection reset"
    assert set(rows(conn)) == {"a"}
    run = conn.execute("SELECT status, error FROM collection_runs").fetchone()
    assert (run["status"], run["error"]) == ("failed", "RuntimeError: connection reset")


def test_window_of_created_at_is_reported(conn):
    items = [
        mention("a", created_at=datetime(2026, 3, 1, tzinfo=timezone.utc)),
        mention("b", text="Alt comentariu despre Orange si preturi", created_at=datetime(2026, 11, 5, tzinfo=timezone.utc)),
    ]
    summary = runner.run_collector(conn, FakeCollector(items), SINCE, 10, salt=SALT)
    assert (summary.oldest, summary.newest) == ("2026-03-01T00:00:00Z", "2026-11-05T00:00:00Z")


def test_registry_and_sources_yaml():
    cfg = base.load_sources_config()
    assert "youtube" in base.enabled_sources()
    assert "softpedia" in base.enabled_sources()  # resumed 2026-12-09, RISKS R-43
    assert set(base.implemented_sources()) >= {"youtube", "softpedia", "reddit", "trustpilot"}
    assert base.source_config("softpedia")["min_interval_seconds"] >= 2
    # brand24 is a file import, so no live collector exists for it
    with pytest.raises(base.CollectorUnavailable, match="not implemented"):
        base.get_collector("brand24", cfg["sources"]["brand24"])


def test_collect_cli_reports_a_missing_youtube_key_cleanly(monkeypatch, capsys, tmp_path):
    from collectors import cli
    from settings import settings

    monkeypatch.setattr(settings, "youtube_api_key", None)
    monkeypatch.setattr(settings, "author_hash_salt", "x")
    monkeypatch.setattr(settings, "db_path", tmp_path / "voc.db")
    code = cli.main(["--source", "youtube", "--limit", "5"])
    err = capsys.readouterr().err
    assert code == 1
    assert "YOUTUBE_API_KEY is not set" in err and "Traceback" not in err


def test_collect_cli_runs_a_registered_collector(monkeypatch, capsys, tmp_path):
    from collectors import cli
    from settings import settings

    monkeypatch.setattr(settings, "author_hash_salt", "x")
    monkeypatch.setattr(settings, "db_path", tmp_path / "voc.db")
    monkeypatch.setitem(base._REGISTERED, "youtube", lambda cfg: FakeCollector([mention()]))
    code = cli.main(["--source", "youtube", "--limit", "5", "--since", "2026-01-01"])
    out = capsys.readouterr().out
    assert code == 0
    assert "collected=1 new=1 candidates=1" in out
    assert db.connect(tmp_path / "voc.db").execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0] == 1


def test_a_source_error_that_quotes_the_api_key_is_stored_and_reported_without_it(conn, monkeypatch):
    from pydantic import SecretStr

    from settings import settings

    monkeypatch.setattr(settings, "youtube_api_key", SecretStr("AIzaSy-runner-key"))

    class Failing:
        source = "youtube"

        def collect(self, since, limit):
            raise RuntimeError("403 when requesting https://youtube.googleapis.com/youtube/v3/search?key=AIzaSy-runner-key")
            yield  # pragma: no cover - makes this a generator

    summary = runner.run_collector(conn, Failing(), SINCE, 10, salt=SALT)
    stored = conn.execute("SELECT error FROM collection_runs").fetchone()[0]
    assert "AIzaSy" not in summary.error and "AIzaSy" not in stored and "AIzaSy" not in str(summary)
    assert "search?key=***" in stored


def test_softpedia_is_resumed_and_no_source_is_paused():
    # Andrei resumed Softpedia on 2026-12-09 (R-43); the `paused` mechanism itself is tested with own configs
    assert base.paused_sources() == []
    assert base.source_config("softpedia")["enabled"] is True
