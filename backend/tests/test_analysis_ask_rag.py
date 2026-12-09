"""ask() + semantic search (analysis/rag.py): the draft's `search` phrase, hits merged into the quote candidates
after the ids derived from the query and marked as examples, every rag failure turned into "no hits", the
index upkeep after an analysis run. Fake Claude client and fake embedder: no network, no real model.
Synthetic rows in temporary databases."""

from __future__ import annotations

import logging
import sys
import time

import pytest

import analysis
from analysis import ask as ask_mod
from analysis import extract, rag
from analysis.ask import AskResponse, ask
from collectors import base as collectors_base
from settings import settings

from .test_analysis_ask import (
    PRICES,
    ExplodingClient,
    FakeClient,
    answer_payload,
    is_sql_call,
    seed_cache,
)
from .test_analysis_rag import FakeEmbedder
from .test_analysis_rag import add_mention as add

_real_default_embedder = rag.default_embedder  # before any fixture replaces it

LIST_ORANGE = "SELECT mention_id, evidence FROM v_opinions WHERE brand = 'orange' ORDER BY mention_id"
COUNT_DIGI = "SELECT count(*) AS n FROM v_opinions WHERE brand = 'digi' AND category = 'installation_support'"
QUESTION = "De ce se plâng clienții Digi de instalare?"
PHRASE = "instalare fibra digi tehnician"


@pytest.fixture(autouse=True)
def chat_and_index_settings(monkeypatch):
    for kind, value in PRICES.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)
    monkeypatch.setattr(settings, "chat_model", "claude-sonnet-5-5")
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(settings, "chat_budget_usd", 10.0)
    monkeypatch.setattr(settings, "embed_model", "fake-a")
    monkeypatch.setattr(collectors_base, "paused_sources", lambda: [])
    fake = FakeEmbedder()
    monkeypatch.setattr(rag, "default_embedder", lambda: fake)  # the seam rag.search uses without embedder=
    yield
    rag._cached_embedder.cache_clear()


@pytest.fixture
def corpus(conn, db_path):
    ids = {
        "install": add(conn, "i1", "tehnicianul digi nu a venit la instalare fibra trei zile",
                       opinions=(("digi", "installation_support", -0.7),), source="reddit"),
        "install2": add(conn, "i2", "instalare fibra digi amanata de doua ori, tehnician nervos",
                        opinions=(("digi", "installation_support", -0.6),)),
        "orange": add(conn, "o1", "orange are semnal bun la munte", opinions=(("orange", "network_quality", 0.6),)),
        "orange2": add(conn, "o2", "orange mi-a schimbat abonamentul fara sa intrebe",
                       opinions=(("orange", "pricing", -0.5),)),
        "roaming": add(conn, "r1", "roaming in grecia scump, factura uriasa dupa concediu",
                       opinions=(("vodafone", "roaming", -0.9),)),
    }  # fmt: skip
    report = rag.build_index(db_path=db_path, embedder=FakeEmbedder())
    assert report.embedded == 5
    return ids


def draft(sql=LIST_ORANGE, search=PHRASE, answerable=True):
    return {"answerable": answerable, "sql": sql, "search": search}


def capture(seen: dict, quote_ids=None):
    def answer(kwargs):
        seen.update(answer_payload(kwargs))
        chosen = quote_ids(seen) if quote_ids else []
        return {"answer": "Răspuns.", "chart": "table", "quote_ids": chosen}

    return answer


def search_ids(payload) -> list[str]:
    return [c["id"] for c in payload["candidate_quotes"] if c.get("via") == "search"]


# --- schema and prompt -------------------------------------------------------------------------------------


def test_search_is_a_required_field_of_the_sql_draft():
    schema = ask_mod.SQL_OUTPUT_SCHEMA
    assert schema["properties"]["search"]["type"] == "string"
    assert set(schema["required"]) == {"answerable", "sql", "search"} and schema["additionalProperties"] is False
    prompt = ask_mod.sql_system_prompt()
    assert "Rule for search" in prompt and "never figures" in prompt
    assert "via" in ask_mod.ANSWER_SYSTEM_PROMPT and "search_query" in ask_mod.ANSWER_SYSTEM_PROMPT


def test_search_phrase_is_cleaned_and_capped():
    parsed = ask_mod._SqlDraft.model_validate_json(
        '{"answerable": true, "sql": "SELECT 1", "search": "  instalare\\n  fibra  "}'
    )
    assert parsed.search == "instalare fibra"
    long = ask_mod._SqlDraft(answerable=True, sql="SELECT 1", search="x " * 500)
    assert len(long.search) == ask_mod.SEARCH_MAX_CHARS
    assert ask_mod._SqlDraft(answerable=True, sql="SELECT 1", search="esim \ud800").search == ""
    assert ask_mod._SqlDraft(answerable=True, sql="SELECT 1").search == ""  # an older reply shape still parses


# --- hits in the candidates -------------------------------------------------------------------------------


def test_hits_follow_the_query_ids_are_marked_and_can_be_quoted(conn, db_path, corpus):
    seen: dict = {}
    client = FakeClient([draft()], [capture(seen, lambda p: [search_ids(p)[0], corpus["orange"]])])
    result = ask(QUESTION, client=client, db_path=db_path)

    ids = [c["id"] for c in seen["candidate_quotes"]]
    assert ids[:2] == sorted([corpus["orange"], corpus["orange2"]])  # the query's ids first, in row order
    assert all("via" not in c for c in seen["candidate_quotes"][:2])
    hits = search_ids(seen)
    assert ids[2:] == hits and set(hits) == {corpus["install"], corpus["install2"], corpus["roaming"]}
    assert hits[0] in (corpus["install"], corpus["install2"])  # best first
    assert seen["search_query"] == PHRASE
    # a hit picked by the model becomes a normal quote, loaded from the database
    assert [q.mention_id for q in result.quotes] == [hits[0], corpus["orange"]]
    row = conn.execute("SELECT text, url, source FROM raw_mentions WHERE id = ?", (hits[0],)).fetchone()
    assert (result.quotes[0].text, result.quotes[0].url, result.quotes[0].source) == tuple(row)
    cached = AskResponse.model_validate_json(
        conn.execute("SELECT response_json FROM ask_cache").fetchone()[0]
    )  # the cached answer keeps the hit quote (DEMO_MODE serves it later)
    assert [q.mention_id for q in cached.quotes] == [hits[0], corpus["orange"]]


def test_hits_follow_the_filter_ids_when_the_rows_have_none(db_path, corpus):
    seen: dict = {}
    result = ask(QUESTION, client=FakeClient([draft(COUNT_DIGI)], [capture(seen)]), db_path=db_path)
    assert result.rows == [[2]]
    ids = [c["id"] for c in seen["candidate_quotes"]]
    query_part = [c["id"] for c in seen["candidate_quotes"] if "via" not in c]
    assert set(query_part) == {corpus["install"], corpus["install2"]}  # the query's own filters
    assert ids[: len(query_part)] == query_part  # then the hits, without the two already listed
    assert corpus["install"] not in search_ids(seen) and corpus["install2"] not in search_ids(seen)
    assert len(ids) == len(set(ids))


def test_a_hit_already_in_the_rows_is_listed_once_without_the_mark(db_path, corpus):
    seen: dict = {}
    listing = "SELECT mention_id, evidence FROM v_opinions WHERE brand = 'digi' ORDER BY mention_id"
    ask(QUESTION, client=FakeClient([draft(listing)], [capture(seen)]), db_path=db_path)
    ids = [c["id"] for c in seen["candidate_quotes"]]
    assert len(ids) == len(set(ids))
    assert {corpus["install"], corpus["install2"]} <= set(ids)
    assert not {corpus["install"], corpus["install2"]} & set(search_ids(seen))


def test_the_candidate_cap_holds_and_keeps_slots_for_hits(db_path, corpus, monkeypatch):
    monkeypatch.setattr(ask_mod, "MAX_CANDIDATES", 3)
    monkeypatch.setattr(ask_mod, "SEARCH_SLOTS", 1)
    seen: dict = {}
    listing = "SELECT id AS mention_id FROM v_mentions WHERE source <> 'reddit' ORDER BY id"  # 4 ids
    ask(QUESTION, client=FakeClient([draft(listing)], [capture(seen)]), db_path=db_path)
    cands = seen["candidate_quotes"]
    assert len(cands) == 3
    assert [c.get("via") for c in cands] == [None, None, "search"]
    assert cands[2]["id"] in (corpus["install"], corpus["install2"])  # the best hit not among the query's ids
    assert cands[2]["id"] not in {c["id"] for c in cands[:2]}


def test_hit_texts_respect_the_payload_caps(conn, db_path, corpus):
    long = add(conn, "l1", "instalare fibra digi tehnician " + "foarte lung " * 200,
               opinions=(("digi", "installation_support", -0.4),))  # fmt: skip
    rag.build_index(db_path=db_path, embedder=FakeEmbedder())
    seen: dict = {}
    ask(QUESTION, client=FakeClient([draft()], [capture(seen)]), db_path=db_path)
    entry = next(c for c in seen["candidate_quotes"] if c["id"] == long)
    assert entry["via"] == "search" and len(entry["text"]) == ask_mod.CANDIDATE_TEXT_CHARS
    assert len(seen["candidate_quotes"]) <= ask_mod.MAX_CANDIDATES


def test_the_phrase_of_the_draft_that_is_used_is_searched(db_path, corpus, monkeypatch):
    searched: list[str] = []
    real = rag.search
    monkeypatch.setattr(rag, "search", lambda q, **kw: searched.append(q) or real(q, **kw))
    bad = draft("SELECT * FROM raw_mentions", search="primul draft")
    seen: dict = {}
    ask(QUESTION, client=FakeClient([bad, draft()], [capture(seen)]), db_path=db_path)
    assert searched == [PHRASE] and seen["search_query"] == PHRASE


def test_no_phrase_means_no_search_and_an_unchanged_payload(db_path, corpus, monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(rag, "search", lambda q, **kw: called.append(q) or [])
    seen: dict = {}
    client = FakeClient([draft(search="  ")], [capture(seen)])
    ask("Ce sentiment are fiecare brand?", client=client, db_path=db_path)
    assert called == []
    assert "search_query" not in seen and search_ids(seen) == []
    assert all(set(c) == {"id", "source", "created_at", "text"} for c in seen["candidate_quotes"])
    assert sum(is_sql_call(c) for c in client.calls) == 1


# --- every rag problem is "no hits" -----------------------------------------------------------------------


def _drop_table(conn, db_path, monkeypatch):
    conn.execute("DROP TABLE mention_embeddings")
    conn.commit()


def _empty_index(conn, db_path, monkeypatch):
    conn.execute("DELETE FROM mention_embeddings")
    conn.commit()


def _model_changed(conn, db_path, monkeypatch):  # EMBED_MODEL changed without a rebuild: the model is not loaded
    monkeypatch.setattr(settings, "embed_model", "another-model")
    monkeypatch.setattr(rag, "default_embedder", lambda: pytest.fail("the model must not be loaded"))


def _model_not_loadable(conn, db_path, monkeypatch):  # the real loader; fastembed not installed (native venv)
    rag._cached_embedder.cache_clear()
    monkeypatch.setattr(rag, "default_embedder", _real_default_embedder)
    monkeypatch.setitem(sys.modules, "fastembed", None)


def _numpy_missing(conn, db_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "numpy", None)


def _rag_not_importable(conn, db_path, monkeypatch):
    monkeypatch.delattr(analysis, "rag")
    monkeypatch.setitem(sys.modules, "analysis.rag", None)


def _dimension_mismatch(conn, db_path, monkeypatch):
    other = FakeEmbedder(dim=32)
    monkeypatch.setattr(rag, "default_embedder", lambda: other)


def _search_crashes(conn, db_path, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("index corrupt")

    monkeypatch.setattr(rag, "search", boom)


@pytest.mark.parametrize(
    "breakage",
    [_drop_table, _empty_index, _model_changed, _model_not_loadable, _numpy_missing, _rag_not_importable,
     _dimension_mismatch, _search_crashes],
)  # fmt: skip
def test_any_rag_problem_means_no_hits_and_the_answer_goes_on(conn, db_path, corpus, monkeypatch, caplog, breakage):
    breakage(conn, db_path, monkeypatch)
    caplog.set_level(logging.INFO, logger="analysis.ask")
    seen: dict = {}
    result = ask(QUESTION, client=FakeClient([draft()], [capture(seen)]), db_path=db_path)
    assert result.answer == "Răspuns." and result.cached is False
    assert search_ids(seen) == []
    assert {c["id"] for c in seen["candidate_quotes"]} == {corpus["orange"], corpus["orange2"]}
    assert "semantic search" in caplog.text


def test_a_slow_search_is_abandoned_after_the_timeout(db_path, corpus, monkeypatch, caplog):
    monkeypatch.setattr(ask_mod, "SEARCH_TIMEOUT_S", 0.2)

    def slow(*a, **kw):
        time.sleep(2)
        return []

    monkeypatch.setattr(rag, "search", slow)
    caplog.set_level(logging.WARNING, logger="analysis.ask")
    seen: dict = {}
    started = time.monotonic()
    ask(QUESTION, client=FakeClient([draft()], [capture(seen)]), db_path=db_path)
    assert time.monotonic() - started < 1.5
    assert search_ids(seen) == [] and "still running" in caplog.text


def test_rag_errors_never_leak_a_key_into_the_log(db_path, corpus, monkeypatch, caplog):
    from pydantic import SecretStr

    secret = "sk-ant-secret-rag-0123456789"
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr(secret))

    def boom(*a, **kw):
        raise RuntimeError(f"failed with {secret}")

    monkeypatch.setattr(rag, "search", boom)
    caplog.set_level(logging.DEBUG)
    ask(QUESTION, client=FakeClient([draft()], [capture({})]), db_path=db_path)
    assert "semantic search failed" in caplog.text and secret not in caplog.text


# --- unchanged paths ------------------------------------------------------------------------------------


def test_demo_mode_returns_the_cache_before_any_search(conn, db_path, corpus, monkeypatch):
    from .test_analysis_ask import QUESTION as CACHED_QUESTION

    seed_cache(db_path, conn, {"digi": corpus["install"]})
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(rag, "search", lambda *a, **kw: pytest.fail("no search in DEMO_MODE"))
    assert ask(CACHED_QUESTION, client=ExplodingClient(), db_path=db_path).cached is True


def test_importing_ask_does_not_import_rag_or_numpy():
    import os
    import subprocess
    from pathlib import Path

    env = {k: v for k, v in os.environ.items() if "ANTHROPIC" not in k.upper()}
    code = (
        "import sys, analysis.ask; "
        "print(','.join(m for m in ('analysis.rag', 'numpy', 'fastembed', 'onnxruntime') if m in sys.modules) "
        "or 'none')"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], env=env,
                          capture_output=True, text=True, timeout=60)  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == "none"


# --- index upkeep after an analysis run -------------------------------------------------------------------


def test_update_index_embeds_only_what_is_new(conn, db_path, corpus):
    add(conn, "n1", "mentiune noua despre esim", opinions=(("orange", "digital_experience", 0.5),))
    fake = FakeEmbedder()
    report = rag.update_index(db_path=db_path, embedder=fake)
    assert report is not None and (report.embedded, report.unchanged) == (1, 5)
    assert len(fake.embedded) == 1


def test_update_index_loads_no_model_when_nothing_is_new(db_path, corpus):
    class Unloadable(FakeEmbedder):
        def embed_documents(self, texts):
            raise AssertionError("nothing should be embedded")

    report = rag.update_index(db_path=db_path, embedder=Unloadable())
    assert report is not None and report.embedded == 0 and report.unchanged == 5


def test_update_index_never_raises(conn, db_path, corpus, caplog):
    class Broken(FakeEmbedder):
        def embed_documents(self, texts):
            raise RuntimeError("model file missing")

    add(conn, "n1", "mentiune noua", opinions=(("digi", "pricing", -0.2),))
    caplog.set_level(logging.WARNING, logger="analysis.rag")
    assert rag.update_index(db_path=db_path, embedder=Broken()) is None
    assert "search index not updated: RuntimeError" in caplog.text


def test_update_index_is_skipped_in_demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(rag, "build_index", lambda **kw: pytest.fail("no index build in DEMO_MODE"))
    assert rag.update_index() is None


@pytest.fixture
def fake_extraction(monkeypatch, db_path):
    monkeypatch.setattr(settings, "db_path", db_path)

    def make(done):
        async def run_extraction(conn, **kwargs):
            return extract.ExtractionReport(model="m", selected=done, done=done)

        monkeypatch.setattr(extract, "run_extraction", run_extraction)

    return make


def test_run_pending_updates_the_index_after_new_analyses(fake_extraction, monkeypatch):
    fake_extraction(3)
    calls: list[dict] = []
    monkeypatch.setattr(rag, "update_index", lambda **kw: calls.append(kw) or rag.IndexReport(
        model="fake-a", dim=64, eligible=3, embedded=3, unchanged=0, removed=0, pending=0, seconds=0.1))  # fmt: skip
    report = extract.run_pending(batch_size=5)
    assert calls == [{}] and report.indexed == 3


@pytest.mark.parametrize("done, flag", [(0, True), (2, False)])
def test_run_pending_skips_the_index_when_nothing_was_analysed_or_asked(fake_extraction, monkeypatch, done, flag):
    fake_extraction(done)
    monkeypatch.setattr(rag, "update_index", lambda **kw: pytest.fail("no index update expected"))
    assert extract.run_pending(update_index=flag).indexed is None


def test_run_pending_survives_an_index_failure(fake_extraction, monkeypatch, caplog):
    fake_extraction(2)

    def boom(**kw):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(rag, "update_index", boom)
    caplog.set_level(logging.WARNING, logger="analysis.extract")
    report = extract.run_pending()
    assert report.done == 2 and report.indexed is None
    assert "search index not updated" in caplog.text


def test_run_pending_index_upkeep_end_to_end(conn, db_path, fake_extraction, monkeypatch):
    """The real update_index on the analysis database, with the fake embedder in place of the model."""
    add(conn, "a1", "tehnician digi instalare", opinions=(("digi", "installation_support", -0.5),))
    fake_extraction(1)
    monkeypatch.setattr(rag, "FastEmbedEmbedder", lambda model: FakeEmbedder(model))
    report = extract.run_pending()
    assert report.indexed == 1
    assert conn.execute("SELECT model FROM mention_embeddings").fetchall()[0][0] == "fake-a"
