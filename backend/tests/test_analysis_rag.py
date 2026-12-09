"""analysis/rag.py: vector index + semantic search. No network and no real model: a deterministic fake
embedder (hashed bag of words) is injected through the `embedder=` seam. Synthetic rows, temporary DBs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from analysis import rag
from collectors import base as collectors_base
from db import db
from settings import BACKEND_DIR, settings

from .conftest import make_raw


class FakeEmbedder:
    """Hashed bag of words: texts sharing words are close. Counts the texts it embeds."""

    def __init__(self, model: str = "fake-a", dim: int = 64) -> None:
        self.model = model
        self.dim = dim
        self.embedded: list[str] = []
        self.queries: list[str] = []

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for word in db.normalize_text(text).split():
            v[int(hashlib.sha1(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        if not v.any():
            v[0] = 1.0
        return v / np.linalg.norm(v)

    def embed_documents(self, texts):
        self.embedded += list(texts)
        return np.stack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text):
        self.queries.append(text)
        return self._vec(text)


def add_mention(conn, ext: str, text: str, *, relevant: bool = True, source: str = "youtube",
                created_at: str = "2026-12-01T10:00:00Z", opinions=(("digi", "pricing", -0.5),),
                parent_title: str | None = None) -> str:  # fmt: skip
    row = make_raw(ext, text=text, source=source, created_at=created_at, parent_title=parent_title,
                   id=db.mention_id(source, ext))  # fmt: skip
    db.upsert_raw_mention(conn, row)
    conn.execute(
        "INSERT INTO analyses (mention_id, model, is_relevant, summary) VALUES (?, 'test', ?, 'rezumat')",
        (row["id"], int(relevant)),
    )
    for brand, category, sentiment in opinions:
        conn.execute(
            "INSERT INTO opinions (mention_id, brand, category, sentiment, driver) VALUES (?, ?, ?, ?, 'PUSH')",
            (row["id"], brand, category, sentiment),
        )
    conn.execute("UPDATE raw_mentions SET analysis_status = 'done' WHERE id = ?", (row["id"],))
    conn.commit()
    return row["id"]


@pytest.fixture(autouse=True)
def _no_paused_sources(monkeypatch):
    monkeypatch.setattr(collectors_base, "paused_sources", lambda: [])
    monkeypatch.setattr(settings, "demo_mode", False)


@pytest.fixture
def corpus(conn):
    ids = {
        "esim": add_mention(conn, "e1", "am activat esim pe telefon in cinci minute, foarte simplu",
                            opinions=(("orange", "digital_experience", 0.8),)),
        "roaming": add_mention(conn, "r1", "roaming in grecia scump, factura uriasa dupa concediu",
                               opinions=(("vodafone", "roaming", -0.9),), created_at="2026-11-20T08:00:00Z"),
        "install": add_mention(conn, "i1", "tehnicianul digi nu a venit la instalare fibra trei zile",
                               opinions=(("digi", "installation_support", -0.7),), source="reddit"),
        "irrelevant": add_mention(conn, "x1", "esim esim esim reclama la telefoane", relevant=False),
    }
    return ids


def vectors(db_path) -> dict[str, tuple]:
    c = db.connect(db_path, read_only=True)
    try:
        return {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT mention_id, model, dim, text_hash FROM mention_embeddings")}
    finally:
        c.close()


# --- build ------------------------------------------------------------------------------------


def test_build_is_incremental_and_idempotent(db_path, corpus):
    fake = FakeEmbedder()
    first = rag.build_index(db_path=db_path, embedder=fake)
    assert (first.eligible, first.embedded, first.unchanged, first.removed) == (3, 3, 0, 0)
    assert first.model == "fake-a" and first.dim == 64
    assert set(vectors(db_path)) == {corpus["esim"], corpus["roaming"], corpus["install"]}

    second = rag.build_index(db_path=db_path, embedder=fake)
    assert (second.embedded, second.unchanged) == (0, 3)
    assert len(fake.embedded) == 3  # nothing embedded twice


def test_new_mention_and_limit(db_path, conn, corpus):
    fake = FakeEmbedder()
    report = rag.build_index(db_path=db_path, embedder=fake, limit=2)
    assert (report.embedded, report.pending) == (2, 1)
    add_mention(conn, "n1", "semnal slab in metrou la orange")
    report = rag.build_index(db_path=db_path, embedder=fake, batch_size=1)
    assert (report.embedded, report.unchanged, report.pending) == (2, 2, 0)


def test_text_change_re_embeds_only_that_mention(db_path, conn, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    before = vectors(db_path)[corpus["esim"]]
    conn.execute("UPDATE raw_mentions SET text = 'esim nu merge deloc' WHERE id = ?", (corpus["esim"],))
    conn.commit()
    report = rag.build_index(db_path=db_path, embedder=fake)
    assert (report.embedded, report.unchanged) == (1, 2)
    assert vectors(db_path)[corpus["esim"]][2] != before[2]
    assert fake.embedded[-1] == "esim nu merge deloc\nrezumat"  # text + analysis summary
    # a new analysis (another summary) re-embeds as well
    conn.execute("UPDATE analyses SET summary = 'alt rezumat' WHERE mention_id = ?", (corpus["esim"],))
    conn.commit()
    assert rag.build_index(db_path=db_path, embedder=fake).embedded == 1


def test_short_text_gets_the_parent_title(db_path, conn):
    add_mention(conn, "s1", "La fel!", parent_title="Probleme cu fibra Digi")
    add_mention(conn, "s2", "x" * rag.SHORT_TEXT_CHARS, parent_title="Titlu care nu se adauga")
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    assert "Probleme cu fibra Digi\nLa fel!\nrezumat" in fake.embedded
    assert "x" * rag.SHORT_TEXT_CHARS + "\nrezumat" in fake.embedded
    assert not any("someone" in t or "abc" in t for t in fake.embedded)  # never raw_json / author_hash


def test_model_change_does_not_mix_vectors(db_path, corpus, monkeypatch):
    rag.build_index(db_path=db_path, embedder=FakeEmbedder("fake-a", 64))
    other = FakeEmbedder("fake-b", 16)
    report = rag.build_index(db_path=db_path, embedder=other)
    assert report.embedded == 3
    assert {v[0] for v in vectors(db_path).values()} == {"fake-b"}
    assert {v[1] for v in vectors(db_path).values()} == {16}
    # the old model finds nothing; the new one finds its vectors
    assert rag.search("esim", db_path=db_path, embedder=FakeEmbedder("fake-a", 64)) == []
    assert rag.search("esim", db_path=db_path, embedder=other)[0].mention_id == corpus["esim"]
    monkeypatch.setattr(settings, "embed_model", "fake-b")
    status = rag.index_status(db_path)
    assert (status.vectors_current_model, status.covered, status.coverage_pct, status.dim) == (3, 3, 100.0, 16)
    monkeypatch.setattr(settings, "embed_model", "fake-a")
    status = rag.index_status(db_path)
    assert (status.covered, status.other_models) == (0, {"fake-b": 3})


def test_rebuild_re_embeds_everything(db_path, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    assert rag.build_index(db_path=db_path, embedder=fake, rebuild=True).embedded == 3


def test_mention_that_becomes_irrelevant_loses_its_vector(db_path, conn, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    conn.execute("UPDATE analyses SET is_relevant = 0 WHERE mention_id = ?", (corpus["roaming"],))
    conn.commit()
    # before the next build the stale vector exists, but search never returns it
    assert corpus["roaming"] in vectors(db_path)
    hits = rag.search("roaming grecia factura", db_path=db_path, embedder=fake, k=10)
    assert corpus["roaming"] not in {h.mention_id for h in hits}
    report = rag.build_index(db_path=db_path, embedder=fake)
    assert report.removed == 1 and corpus["roaming"] not in vectors(db_path)


def test_non_relevant_mention_is_never_embedded_or_returned(db_path, conn, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    assert corpus["irrelevant"] not in vectors(db_path)
    # even a vector planted for it (e.g. from an older analysis) is not returned
    conn.execute(
        "INSERT INTO mention_embeddings VALUES (?, 'fake-a', 64, ?, 'h', '2026-12-09T00:00:00Z')",
        (corpus["irrelevant"], fake._vec("esim esim esim").astype("<f4").tobytes()),
    )
    conn.commit()
    hits = rag.search("esim esim esim", db_path=db_path, embedder=fake, k=10)
    assert hits and corpus["irrelevant"] not in {h.mention_id for h in hits}


def test_paused_sources_are_excluded(db_path, conn, corpus, monkeypatch):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    assert corpus["install"] in vectors(db_path)
    monkeypatch.setattr(collectors_base, "paused_sources", lambda: ["reddit"])
    # not returned even before the rebuild
    hits = rag.search("tehnicianul instalare fibra", db_path=db_path, embedder=fake, k=10)
    assert corpus["install"] not in {h.mention_id for h in hits}
    report = rag.build_index(db_path=db_path, embedder=fake)
    assert (report.eligible, report.removed) == (2, 1)
    assert corpus["install"] not in vectors(db_path)
    assert rag.index_status(db_path).relevant == 2


# --- search -----------------------------------------------------------------------------------


def test_search_ranks_by_meaning_and_returns_the_mention(db_path, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    hits = rag.search("roaming in grecia", db_path=db_path, embedder=fake, k=3)
    top = hits[0]
    assert top.mention_id == corpus["roaming"]
    assert top.source == "youtube" and top.created_at == "2026-11-20T08:00:00Z"
    assert top.brands == ["vodafone"] and top.categories == ["roaming"] and top.sentiment == -0.9
    assert top.text.startswith("roaming in grecia") and top.url is None
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_filters(db_path, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)

    def ids(**kw):
        return {h.mention_id for h in rag.search("telefon fibra roaming esim", db_path=db_path, embedder=fake, k=10, **kw)}

    assert ids(brands=["digi"]) == {corpus["install"]}
    assert ids(brands=["DIGI", "vodafone"]) == {corpus["install"], corpus["roaming"]}
    assert ids(categories=["roaming"]) == {corpus["roaming"]}
    assert ids(brands=["digi"], categories=["roaming"]) == set()  # brand and category on the same opinion
    assert ids(sources=["reddit"]) == {corpus["install"]}
    assert ids(date_to="2026-11-20") == {corpus["roaming"]}  # inclusive day
    assert ids(date_from="2026-11-21") == {corpus["esim"], corpus["install"]}
    with pytest.raises(ValueError):
        ids(brands=["orange'; DROP TABLE raw_mentions; --"])
    with pytest.raises(ValueError):
        ids(date_from="20-11-2026")
    with pytest.raises(ValueError):
        ids(date_from="2026-12-02", date_to="2026-12-01")


def test_k_and_min_score(db_path, corpus):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    assert len(rag.search("esim", db_path=db_path, embedder=fake, k=2)) == 2
    assert len(rag.search("esim", db_path=db_path, embedder=fake, k=10)) == 3
    same = "am activat esim pe telefon in cinci minute, foarte simplu"  # the esim mention itself (+ summary)
    hits = rag.search(same, db_path=db_path, embedder=fake, k=10, min_score=0.9)
    assert [h.mention_id for h in hits] == [corpus["esim"]] and hits[0].vector_score > 0.9
    for bad in (0, rag.MAX_K + 1):
        with pytest.raises(ValueError):
            rag.search("esim", db_path=db_path, embedder=fake, k=bad)
    with pytest.raises(ValueError):
        rag.search("   ", db_path=db_path, embedder=fake)


def test_hybrid_lexical_boost_rescues_an_exact_term(db_path, conn):
    # same vector for every text: only the lexical part can separate them
    class Flat(FakeEmbedder):
        def _vec(self, text):
            v = np.ones(self.dim, dtype=np.float32)
            return v / np.linalg.norm(v)

    other = add_mention(conn, "a1", "abonamentul e bun si ieftin")
    target = add_mention(conn, "a2", "Fiberlink-ul de la Digi mi-a mers prost")
    flat = Flat()
    rag.build_index(db_path=db_path, embedder=flat)
    hits = rag.search("ce spun oamenii despre fiberlink?", db_path=db_path, embedder=flat, k=2)
    assert hits[0].mention_id == target and hits[0].lexical_score == 1.0 and hits[1].mention_id == other
    plain = rag.search("ce spun oamenii despre fiberlink?", db_path=db_path, embedder=flat, k=2, hybrid=False)
    assert plain[0].lexical_score == 0.0 and plain[0].score == plain[1].score


def test_query_terms_ignore_diacritics_and_inflection():
    assert rag._query_terms("Ce spun oamenii despre eSIM?") == ["esim"]
    assert rag._query_terms("plângeri la instalare în București") == ["instal", "bucure"]
    scores = rag._lexical_scores(rag._query_terms("instalare 5G"), ["Instalatorul a venit", "am 5g", "nimic"])
    assert scores[0] > 0 and scores[1] > 0 and scores[2] == 0


def test_empty_index_and_missing_table(db_path, tmp_path):
    fake = FakeEmbedder()
    assert rag.search("esim", db_path=db_path, embedder=fake) == []  # schema has the table, no vectors
    status = rag.index_status(db_path)
    assert (status.vectors, status.relevant, status.coverage_pct) == (0, 0, None)
    bare = tmp_path / "old.db"  # a database created before the table existed
    c = db.connect(bare)
    c.executescript("CREATE TABLE raw_mentions (id TEXT); CREATE VIEW v_mentions AS SELECT id, 'youtube' AS source FROM raw_mentions;")
    c.close()
    assert rag.search("esim", db_path=bare, embedder=fake) == []
    assert rag.index_status(bare).table_exists is False


def test_index_of_another_model_is_not_searched_and_loads_nothing(db_path, corpus, monkeypatch):
    rag.build_index(db_path=db_path, embedder=FakeEmbedder("fake-a"))
    monkeypatch.setattr(settings, "embed_model", "some/other-model")

    def boom():
        raise AssertionError("the model must not be loaded when the index has no vectors for it")

    monkeypatch.setattr(rag, "default_embedder", boom)
    assert rag.search("esim", db_path=db_path) == []


# --- DEMO_MODE --------------------------------------------------------------------------------


def test_demo_mode_reads_the_snapshot_read_only(db_path, corpus, tmp_path, monkeypatch):
    fake = FakeEmbedder()
    rag.build_index(db_path=db_path, embedder=fake)
    data = tmp_path / "demo"
    (data / "snapshots").mkdir(parents=True)
    snap = data / "snapshots" / "voc_20261209T000000Z.db"
    c = db.connect(db_path)
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    shutil.copyfile(db_path, snap)
    (data / "snapshots" / "latest.json").write_text(json.dumps({"file": snap.name}), encoding="utf-8")
    c = sqlite3.connect(snap)  # snapshots are single files (journal_mode=DELETE)
    c.execute("PRAGMA journal_mode=DELETE")
    c.close()
    before = snap.read_bytes()
    monkeypatch.setattr(settings, "db_path", data / "voc.db")  # the live DB does not even exist
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "embed_model", "fake-a")

    hits = rag.search("roaming grecia", embedder=fake, k=1)
    assert hits[0].mention_id == corpus["roaming"]
    assert rag.index_status().covered == 3
    with pytest.raises(rag.RagError):
        rag.build_index(embedder=fake)
    assert snap.read_bytes() == before and not (data / "voc.db").exists()
    assert not Path(str(snap) + "-wal").exists()


# --- import cost and the real model ---------------------------------------------------------


def test_import_is_cheap():
    code = (
        "import sys; import analysis.rag, analysis.ask; "
        "print(sorted(m for m in ('numpy', 'fastembed', 'onnxruntime') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND_DIR, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def _model_baked_in() -> bool:
    cache = os.environ.get("FASTEMBED_CACHE_PATH")
    return bool(cache) and Path(cache).is_dir() and any(Path(cache).iterdir())


@pytest.mark.skipif(not _model_baked_in(), reason="needs the model baked into the image (FASTEMBED_CACHE_PATH)")
def test_real_model_loads_offline_and_ranks_romanian():
    """In the Docker image: HF_HUB_OFFLINE=1, the model comes from the image, no network."""
    emb = rag.FastEmbedEmbedder(settings.embed_model)
    docs = emb.embed_documents([
        "Am pus eSIM pe telefon la Orange și a mers din prima.",
        "Tehnicianul Digi nu a mai venit la instalarea fibrei.",
    ])  # fmt: skip
    assert docs.shape == (2, emb.dim) and np.allclose(np.linalg.norm(docs, axis=1), 1.0, atol=1e-4)
    q = emb.embed_query("probleme la instalare internet fibra")
    assert float(docs[1] @ q) > float(docs[0] @ q)
