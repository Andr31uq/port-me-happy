"""Semantic search over the analysed mentions: the retrieval half of a RAG for „Întreabă datele".

Text-to-SQL (`analysis/ask.py`) answers "how many / which operator / per week". It cannot answer content
questions ("ce spun oamenii despre eSIM?", "de ce se plâng clienții Digi de instalare?") other than with
LIKE. This module embeds every relevant mention with a small multilingual sentence-embedding model that
runs locally on CPU (fastembed = ONNX Runtime, no PyTorch, no API key, no network at run time) and finds
the mentions closest in meaning to a question.

    from analysis import rag
    rag.build_index()                                  # CLI: embeds what is missing or changed
    rag.update_index()                                 # after each analysis run (extract.run_pending); never raises
    hits = rag.search("probleme cu roamingul in Grecia", k=10, brands=["vodafone"])
    rag.index_status()                                 # vectors, model, coverage (data-quality screen)

Storage. Vectors live in the same SQLite database, table `mention_embeddings` (one row per mention:
model, dim, float32 L2-normalised vector, hash of the embedded text), so they travel inside the snapshot
and work in DEMO_MODE with no extra file and no extra service.

Why no vector server (and no ANN index): the corpus is a few thousand relevant mentions. Exact cosine by
brute force is one matrix-vector product in numpy over at most ~10k x 384 float32 (15 MB), a few
milliseconds; loading the vectors from SQLite costs more than the product. A vector database would add a
process, a second store to keep in sync with `analyses`, and a second thing to ship in the snapshot, for
no measurable gain at this size. Filters (brand, category, source, dates) are applied in SQL through the
views `v_mentions` / `v_opinions`, with bound parameters only, before the vectors are scored.

What is embedded: only mentions that are analysed AND relevant (`v_mentions`, which hides `raw_json` and
`author_hash`), never the author; mentions of sources paused in `config/sources.yaml` are left out the
same way the snapshot leaves them out. The embedded string is the text, prefixed with the title of the
video / thread when the comment is very short, followed by the one-sentence analysis summary (see
`document_text`; both choices were measured on the real snapshot). Mentions that stop being eligible (re-analysed as not relevant,
source paused) lose their vector at the next `build_index`, and `search` never returns them meanwhile
(it joins `v_mentions` and drops paused sources).

Hybrid scoring. The vector score is combined with a small lexical score (query words found in the
mention, diacritics-insensitive, prefix match, IDF-weighted over the candidate set), so that rare exact
terms such as "eSIM", "Fiberlink" or "5G" are not lost by the embedding: score = cosine + LEXICAL_WEIGHT *
std(cosines of this query) * lexical, i.e. the boost is in units of the query's own score spread, so the
same weight works for models with very different cosine ranges. The weight was measured on the real
snapshot (see the report of the RAG task).

Import cost: the API imports `analysis.*` at start-up. numpy, fastembed and the model load lazily, on the
first `build_index` / `search` call.

Tests inject a fake deterministic embedder through the `embedder=` keyword (the seam); production code
passes nothing and gets `default_embedder()` (`settings.embed_model`).
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from db import db
from db.models import BRANDS, CATEGORIES, SOURCES
from settings import settings

if TYPE_CHECKING:  # numpy is imported lazily: the API imports analysis.* at start-up
    import numpy as np

logger = logging.getLogger("analysis.rag")

TABLE = "mention_embeddings"
# Version of the recipe that turns a mention into the embedded string (title rule, passage prefix).
# It is part of `text_hash`, so changing the recipe re-embeds everything at the next build.
RECIPE_VERSION = "1"
# A comment shorter than this gets the parent title (video / thread / page) in front of it.
SHORT_TEXT_CHARS = 60
# Append the analysis summary (one Romanian sentence written by the extraction model) to the text: it
# restates slang / no-diacritics comments in plain Romanian. Measured on the snapshot: +5 on-topic hits of 75.
INCLUDE_SUMMARY = True
MAX_TITLE_CHARS = 200
MAX_DOC_CHARS = 2_000  # the model truncates anyway (128..512 tokens); keeps the tokenizer cheap
MAX_K = 100
# Texts per model call. The batch is padded to its longest text, so a big batch costs memory, not speed.
DEFAULT_BATCH_SIZE = 16
MAX_QUERY_CHARS = 500
LEXICAL_WEIGHT = 1.0  # a full lexical match adds this many standard deviations of the query's cosines
MIN_SPREAD = 0.01  # floor of that standard deviation (one candidate, or identical cosines)
_MIN_TOKEN_CHARS = 3
# Question words that say nothing about the content asked for (no diacritics: compared after normalize_text).
_QUERY_STOPWORDS = frozenset(
    "ce care cum cand unde cine cat cata cati cate de la cu in pe si sau din despre pentru este sunt fost "
    "exista spun spune zic zice oamenii lumea clientii clienti utilizatorii userii parere pareri opinii "
    "plang plangeri reclama reclamatii probleme problema legate legat mai foarte nu da ale lor lui "
    "merge mers functioneaza face fac mult multe putin cred crezi "
    "the and what about".split()
)
_WORD = re.compile(r"[a-z0-9]+")


class RagError(RuntimeError):
    """The index cannot be built here (e.g. DEMO_MODE: the snapshot is read-only)."""


# --- embedders (the seam) ----------------------------------------------------------------


class Embedder(Protocol):
    """Turns texts into L2-normalised float32 vectors. `model` is stored with every vector."""

    model: str
    dim: int

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray: ...  # shape (n, dim)

    def embed_query(self, text: str) -> np.ndarray: ...  # shape (dim,)


# Prefixes some models were trained with (asymmetric retrieval). Models not listed get none.
_PREFIXES: dict[str, tuple[str, str]] = {
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
    "google/embeddinggemma-300m": ("task: search result | query: ", "title: none | text: "),
    "qwen/qwen3-embedding-0.6b": (
        "Instruct: Given a question, retrieve customer comments that answer it\nQuery: ", ""),
    "qwen/qwen3-embedding-0.6b-q": (
        "Instruct: Given a question, retrieve customer comments that answer it\nQuery: ", ""),
}  # fmt: skip


def _normalise_rows(matrix: Any) -> np.ndarray:
    import numpy as np

    m = np.asarray(matrix, dtype=np.float32)
    if m.ndim == 1:
        m = m[None, :]
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return (m / norms).astype(np.float32)


class FastEmbedEmbedder:
    """A fastembed `TextEmbedding`, loaded on first use from the local model cache.

    In the Docker image the model files are baked in at build time (FASTEMBED_CACHE_PATH, HF_HUB_OFFLINE=1
    in backend/Dockerfile), so loading never touches the network. Natively the first load downloads the
    model into fastembed's cache folder (FASTEMBED_CACHE_PATH, default: the system temp folder)."""

    def __init__(self, model: str, *, threads: int | None = None) -> None:
        self.model = model
        self._threads = threads
        self._impl: Any = None
        self._lock = threading.Lock()
        self.dim = 0
        self.load_seconds: float | None = None
        self.query_prefix, self.passage_prefix = _PREFIXES.get(model.lower(), ("", ""))

    def _load(self) -> Any:
        with self._lock:  # the API answers in a thread pool: load once
            if self._impl is None:
                from fastembed import TextEmbedding

                started = time.perf_counter()
                impl = TextEmbedding(model_name=self.model, threads=self._threads)
                probe = _normalise_rows(next(iter(impl.embed(["test"]))))
                self.dim = int(probe.shape[1])
                self.load_seconds = time.perf_counter() - started
                self._impl = impl
                logger.info("embedding model %s loaded in %.1fs (dim %d)", self.model, self.load_seconds, self.dim)
        return self._impl

    def ensure_loaded(self) -> FastEmbedEmbedder:
        self._load()
        return self

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        impl = self._load()
        import numpy as np

        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        docs = [self.passage_prefix + t for t in texts]
        return _normalise_rows(np.stack(list(impl.embed(docs, batch_size=len(docs)))))

    def embed_query(self, text: str) -> np.ndarray:
        impl = self._load()
        return _normalise_rows(next(iter(impl.embed([self.query_prefix + text]))))[0]


@lru_cache(maxsize=2)
def _cached_embedder(model: str) -> FastEmbedEmbedder:
    return FastEmbedEmbedder(model)


def default_embedder() -> FastEmbedEmbedder:
    """The process-wide embedder for `settings.embed_model` (loaded once, on first use)."""
    return _cached_embedder(settings.embed_model).ensure_loaded()


# --- what is embedded --------------------------------------------------------------------


def document_text(text: str | None, parent_title: str | None, summary: str | None = None) -> str:
    """The string embedded for one mention: the text, with the parent title in front when the text is
    very short (a bare "La fel!" under a video about Digi says nothing without the title). With
    INCLUDE_SUMMARY, the one-sentence analysis summary is appended. Never the author."""
    body = (text or "").strip()[:MAX_DOC_CHARS]
    title = (parent_title or "").strip()[:MAX_TITLE_CHARS]
    if title and len(body) < SHORT_TEXT_CHARS:
        body = f"{title}\n{body}"
    if INCLUDE_SUMMARY and summary and summary.strip():
        body = f"{body}\n{summary.strip()}"
    return body


def text_hash(doc: str, *, passage_prefix: str = "") -> str:
    return hashlib.sha1(f"{RECIPE_VERSION}\x00{passage_prefix}\x00{doc}".encode("utf-8")).hexdigest()


def _vector_blob(vector: Any) -> bytes:
    import numpy as np

    return np.asarray(vector, dtype="<f4").tobytes()


def _blob_matrix(blobs: Sequence[bytes], dim: int) -> np.ndarray:
    import numpy as np

    if not blobs:
        return np.zeros((0, dim), dtype=np.float32)
    return np.frombuffer(b"".join(blobs), dtype="<f4").reshape(len(blobs), dim)


# --- schema --------------------------------------------------------------------------------
# The contract table is in db/schema.sql; the same statement is repeated here so build_index works on a
# database created before the table existed (db.init_db() would also create it).
_CREATE_TABLE = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
  mention_id TEXT PRIMARY KEY REFERENCES raw_mentions(id),
  model TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vector BLOB NOT NULL,
  text_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
)"""


def _table_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).fetchone()
    return row is not None


_paused_cache: dict[tuple[Any, float], list[str]] = {}


def _paused() -> list[str]:
    """Paused sources from sources.yaml, re-read only when the file changes (parsing it cost ~35 ms a query)."""
    from collectors import base as collectors_base

    try:
        mtime = collectors_base.SOURCES_YAML.stat().st_mtime
    except OSError:
        mtime = -1.0
    key = (collectors_base.paused_sources, mtime)  # the function is part of the key: tests replace it
    if key not in _paused_cache:
        _paused_cache.clear()
        _paused_cache[key] = list(collectors_base.paused_sources())
    return list(_paused_cache[key])


def _marks(values: Sequence[Any]) -> str:
    return ",".join("?" for _ in values)


# --- build -----------------------------------------------------------------------------------


@dataclass
class IndexReport:
    model: str
    dim: int
    eligible: int  # relevant, analysed mentions of sources that are not paused
    embedded: int  # vectors written by this run (new, changed text, other model, --rebuild)
    unchanged: int  # already embedded with this model and this text
    removed: int  # vectors deleted: the mention is no longer eligible
    pending: int  # still to embed after this run (only with `limit`)
    seconds: float
    load_seconds: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _eligible_rows(conn: sqlite3.Connection, paused: Sequence[str]) -> list[sqlite3.Row]:
    sql = "SELECT id, text, parent_title, summary FROM v_mentions"
    if paused:
        sql += f" WHERE source NOT IN ({_marks(paused)})"
    return conn.execute(sql + " ORDER BY created_at DESC, id", list(paused)).fetchall()


def build_index(
    *,
    db_path: Path | str | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    limit: int | None = None,
    rebuild: bool = False,
    embedder: Embedder | None = None,
) -> IndexReport:
    """Embed every eligible mention that has no vector for the current model or whose text changed; delete
    the vectors of mentions that are no longer eligible. Idempotent: a second run embeds nothing.

    `db_path`: the database to write (default `settings.db_path`). Refused in DEMO_MODE without an explicit
    path (the demo reads a read-only snapshot). `limit`: embed at most this many (newest first) in this
    run. `rebuild`: re-embed everything. Vectors are written and committed per batch, so an interrupted run
    keeps its progress; the model runs outside any write transaction.
    """
    if db_path is None and settings.demo_mode:
        raise RagError("DEMO_MODE: the index is built on the live database, not on the read-only snapshot")
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    started = time.perf_counter()
    path = Path(db_path) if db_path is not None else settings.db_path
    emb = embedder if embedder is not None else default_embedder()
    prefix = getattr(emb, "passage_prefix", "")
    paused = _paused()

    conn = db.connect(path)
    try:
        conn.execute(_CREATE_TABLE)
        conn.commit()
        rows = _eligible_rows(conn, paused)
        existing = {
            r["mention_id"]: (r["model"], r["dim"], r["text_hash"])
            for r in conn.execute(f"SELECT mention_id, model, dim, text_hash FROM {TABLE}")
        }
        eligible_ids = {r["id"] for r in rows}
        stale = [mid for mid in existing if mid not in eligible_ids]
        for i in range(0, len(stale), 500):
            chunk = stale[i : i + 500]
            conn.execute(f"DELETE FROM {TABLE} WHERE mention_id IN ({_marks(chunk)})", chunk)
        conn.commit()

        todo: list[tuple[str, str, str]] = []  # (id, document, hash)
        unchanged = 0
        for r in rows:
            doc = document_text(r["text"], r["parent_title"], r["summary"])
            h = text_hash(doc, passage_prefix=prefix)
            have = existing.get(r["id"])
            if not rebuild and have is not None and have[0] == emb.model and have[2] == h:
                unchanged += 1
                continue
            todo.append((r["id"], doc, h))
        pending = 0
        if limit is not None and len(todo) > limit:
            pending = len(todo) - max(limit, 0)
            todo = todo[: max(limit, 0)]

        embedded = 0
        for i in range(0, len(todo), batch_size):
            batch = todo[i : i + batch_size]
            vectors = emb.embed_documents([doc for _, doc, _ in batch])
            dim = int(vectors.shape[1])
            now = db.utc_now()
            conn.executemany(
                f"""INSERT INTO {TABLE} (mention_id, model, dim, vector, text_hash, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(mention_id) DO UPDATE SET model = excluded.model, dim = excluded.dim,
                      vector = excluded.vector, text_hash = excluded.text_hash, created_at = excluded.created_at""",
                [(mid, emb.model, dim, _vector_blob(v), h, now) for (mid, _, h), v in zip(batch, vectors)],
            )
            conn.commit()
            embedded += len(batch)
            logger.info("embedded %d/%d", embedded, len(todo))
    finally:
        conn.close()

    report = IndexReport(
        model=emb.model, dim=int(emb.dim), eligible=len(rows), embedded=embedded, unchanged=unchanged,
        removed=len(stale), pending=pending, seconds=round(time.perf_counter() - started, 3),
        load_seconds=getattr(emb, "load_seconds", None),
    )  # fmt: skip
    logger.info("index: %s", report)
    return report


UPKEEP_LIMIT = 300  # vectors per upkeep run (newest first): bounds the time added to an analysis run


def update_index(
    *, db_path: Path | str | None = None, limit: int | None = UPKEEP_LIMIT, embedder: Embedder | None = None
) -> IndexReport | None:
    """Incremental `build_index` after an analysis run (`extract.run_pending`), so newly analysed mentions are
    searchable. Never raises: any problem is logged and returns None (the analysis result stands).

    Uses its own embedder, not the cached `default_embedder()`: the model (~1 GB in RAM) is loaded only when
    something is to embed and is freed when the run ends, so a long-lived worker does not keep it. Skipped in
    DEMO_MODE (the snapshot is read-only)."""
    if settings.demo_mode and db_path is None:
        return None
    try:
        emb = embedder if embedder is not None else FastEmbedEmbedder(settings.embed_model)
        report = build_index(db_path=db_path, limit=limit, embedder=emb)
    except Exception as exc:  # noqa: BLE001 - the index is a convenience; the analysis must not fail for it
        logger.warning("search index not updated: %s: %s", type(exc).__name__, settings.redact(exc))
        return None
    logger.info("search index updated: %d embedded, %d removed, %d still pending in %.1fs",
                report.embedded, report.removed, report.pending, report.seconds)  # fmt: skip
    return report


# --- search ----------------------------------------------------------------------------------


@dataclass
class SearchHit:
    mention_id: str
    score: float  # cosine + LEXICAL_WEIGHT * std(cosines of the query) * lexical (cosine alone with hybrid=False)
    vector_score: float
    lexical_score: float
    text: str
    url: str | None
    source: str
    created_at: str
    summary: str | None = None
    brands: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    sentiment: float | None = None  # mean sentiment of the mention's opinions (-1..1), None without opinions

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_values(name: str, values: Iterable[str] | None, allowed: Sequence[str]) -> list[str] | None:
    if values is None:
        return None
    out = [str(v).strip().lower() for v in values if str(v).strip()]
    unknown = sorted(set(out) - set(allowed))
    if unknown:
        raise ValueError(f"unknown {name}: {', '.join(unknown)} (allowed: {', '.join(allowed)})")
    return out or None


def _check_date(name: str, value: str | date | None) -> str | None:
    if value is None:
        return None
    try:
        return (value if isinstance(value, date) else date.fromisoformat(str(value))).isoformat()
    except ValueError:
        raise ValueError(f"{name} must be a YYYY-MM-DD date") from None


def _query_terms(query: str) -> list[str]:
    """Normalised query words used for the lexical score, as prefixes (light stemming for Romanian
    inflection: "instalare" -> "instal" matches "instalat", "instalatorul")."""
    terms: list[str] = []
    for word in _WORD.findall(db.normalize_text(query)):
        has_digit = any(ch.isdigit() for ch in word)
        if word in _QUERY_STOPWORDS or (len(word) < _MIN_TOKEN_CHARS and not has_digit):
            continue
        stem = word if len(word) <= 5 else word[: max(5, len(word) - 3)]
        if stem not in terms:
            terms.append(stem)
    return terms


@lru_cache(maxsize=50_000)
def _lexical_text(text: str) -> str:
    """" word word word" of a mention, normalised once per process (it was half the time of a query)."""
    return " " + " ".join(_WORD.findall(db.normalize_text(text)))


def _lexical_scores(terms: Sequence[str], texts: Sequence[str]) -> np.ndarray:
    """Share of the query's IDF weight whose terms start a word of the text (0..1)."""
    import numpy as np

    n = len(texts)
    if not terms or not n:
        return np.zeros(n, dtype=np.float32)
    padded = [_lexical_text(t or "") for t in texts]
    hits = np.zeros((len(terms), n), dtype=bool)
    for i, term in enumerate(terms):
        needle = " " + term
        hits[i] = [needle in doc for doc in padded]
    df = hits.sum(axis=1)
    idf = np.log((n + 1) / (df + 1)) + 1.0
    return (idf @ hits.astype(np.float32) / idf.sum()).astype(np.float32)


def search(
    query: str,
    *,
    k: int = 20,
    brands: Iterable[str] | None = None,
    sources: Iterable[str] | None = None,
    categories: Iterable[str] | None = None,
    date_from: str | date | None = None,
    date_to: str | date | None = None,
    min_score: float | None = None,
    db_path: Path | str | None = None,
    hybrid: bool = True,
    embedder: Embedder | None = None,
) -> list[SearchHit]:
    """The `k` relevant mentions closest in meaning to `query`, best first.

    Read-only (`db.connect(read_only=True)`; default path `db.read_path()`, i.e. the snapshot in DEMO_MODE).
    `brands` / `categories`: the mention must have one opinion matching both (same rule as /mentions).
    `sources`: source ids. `date_from` / `date_to`: calendar days (UTC, inclusive) on `created_at`.
    `min_score`: drop hits below this final score. Only vectors of the current model are searched; an empty
    or missing index returns []. Raises ValueError for an empty query or an unknown filter value.
    """
    text = (query or "").strip()
    if not text:
        raise ValueError("empty query")
    text = text[:MAX_QUERY_CHARS]
    if not 1 <= int(k) <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}")
    brand_list = _check_values("brand", brands, BRANDS)
    source_list = _check_values("source", sources, SOURCES)
    category_list = _check_values("category", categories, CATEGORIES)
    d_from, d_to = _check_date("date_from", date_from), _check_date("date_to", date_to)
    if d_from and d_to and d_from > d_to:
        raise ValueError("date_from is after date_to")

    import numpy as np

    path = Path(db_path) if db_path is not None else db.read_path()
    conn = db.connect(path, read_only=True)
    try:
        if not _table_exists(conn):
            logger.info("search: no %s table in %s", TABLE, path.name)
            return []
        emb = embedder if embedder is not None else _embedder_for(conn)
        if emb is None:
            return []

        where = ["e.model = ?"]
        params: list[Any] = [emb.model]
        paused = _paused()
        if paused:
            where.append(f"m.source NOT IN ({_marks(paused)})")
            params += paused
        if source_list:
            where.append(f"m.source IN ({_marks(source_list)})")
            params += source_list
        if d_from:
            where.append("date(m.created_at) >= ?")
            params.append(d_from)
        if d_to:
            where.append("date(m.created_at) <= ?")
            params.append(d_to)
        if brand_list or category_list:
            cond = ["o.mention_id = m.id"]
            if brand_list:
                cond.append(f"o.brand IN ({_marks(brand_list)})")
                params += brand_list
            if category_list:
                cond.append(f"o.category IN ({_marks(category_list)})")
                params += category_list
            where.append(f"EXISTS (SELECT 1 FROM v_opinions o WHERE {' AND '.join(cond)})")
        rows = conn.execute(
            f"""SELECT e.mention_id, e.dim, e.vector, m.text, m.parent_title, m.url, m.source, m.created_at,
                       m.summary
                FROM {TABLE} e JOIN v_mentions m ON m.id = e.mention_id
                WHERE {' AND '.join(where)}""",
            params,
        ).fetchall()
        dim = int(emb.dim)
        rows = [r for r in rows if r["dim"] == dim]  # one model has one dimension; guards a corrupt row
        if not rows:
            return []
        matrix = _blob_matrix([r["vector"] for r in rows], dim)
        q = np.asarray(emb.embed_query(text), dtype=np.float32)
        if q.shape[0] != dim:
            raise RagError(f"query vector has {q.shape[0]} dimensions, the index {dim} (model {emb.model})")
        vec = matrix @ q
        if hybrid and LEXICAL_WEIGHT:
            lex = _lexical_scores(_query_terms(text), [r["text"] for r in rows])
        else:
            lex = np.zeros(len(rows), dtype=np.float32)
        # Each model has its own cosine range (e5: 0.78..0.88, MiniLM: 0.1..0.8), so the lexical boost is
        # measured in standard deviations of this query's cosines: scale-free across models.
        spread = max(float(vec.std()), MIN_SPREAD)
        score = vec + (LEXICAL_WEIGHT * spread * lex if hybrid else 0.0)
        order = np.argsort(-score, kind="stable")
        picked = []
        for idx in order:
            if min_score is not None and score[idx] < min_score:
                break
            picked.append(int(idx))
            if len(picked) >= k:
                break
        hits = [
            SearchHit(
                mention_id=rows[i]["mention_id"], score=round(float(score[i]), 4),
                vector_score=round(float(vec[i]), 4), lexical_score=round(float(lex[i]), 4),
                text=rows[i]["text"], url=rows[i]["url"], source=rows[i]["source"],
                created_at=rows[i]["created_at"], summary=rows[i]["summary"],
            )  # fmt: skip
            for i in picked
        ]
        _attach_opinions(conn, hits)
        return hits
    finally:
        conn.close()


def _embedder_for(conn: sqlite3.Connection) -> Embedder | None:
    """The default embedder, if the index holds vectors of its model; else None (logged)."""
    model = settings.embed_model
    if conn.execute(f"SELECT 1 FROM {TABLE} WHERE model = ? LIMIT 1", (model,)).fetchone() is None:
        others = [r[0] for r in conn.execute(f"SELECT DISTINCT model FROM {TABLE}")]
        logger.warning("search: no vectors for EMBED_MODEL=%s in the index (it has: %s)", model, others or "none")
        return None
    return default_embedder()


def _attach_opinions(conn: sqlite3.Connection, hits: list[SearchHit]) -> None:
    if not hits:
        return
    ids = [h.mention_id for h in hits]
    by_id = {h.mention_id: h for h in hits}
    sums: dict[str, list[float]] = {}
    for r in conn.execute(
        f"SELECT mention_id, brand, category, sentiment FROM v_opinions WHERE mention_id IN ({_marks(ids)}) ORDER BY id",
        ids,
    ):
        h = by_id[r["mention_id"]]
        if r["brand"] not in h.brands:
            h.brands.append(r["brand"])
        if r["category"] not in h.categories:
            h.categories.append(r["category"])
        sums.setdefault(r["mention_id"], []).append(float(r["sentiment"]))
    for mid, values in sums.items():
        by_id[mid].sentiment = round(sum(values) / len(values), 3)


# --- status ----------------------------------------------------------------------------------


@dataclass
class IndexStatus:
    table_exists: bool
    model: str  # settings.embed_model
    dim: int | None
    vectors: int  # all rows in the table
    vectors_current_model: int
    other_models: dict[str, int]
    relevant: int  # relevant analysed mentions of sources that are not paused
    covered: int  # of those, with a vector of the current model
    coverage_pct: float | None  # 0..100, one decimal; None when there is nothing relevant
    last_built_at: str | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def index_status(db_path: Path | str | None = None) -> IndexStatus:
    """Counts only (no model load): how many relevant mentions have a vector of `settings.embed_model`."""
    path = Path(db_path) if db_path is not None else db.read_path()
    model = settings.embed_model
    paused = _paused()
    conn = db.connect(path, read_only=True)
    try:
        not_paused = f" WHERE source NOT IN ({_marks(paused)})" if paused else ""
        relevant = int(conn.execute(f"SELECT COUNT(*) FROM v_mentions{not_paused}", paused).fetchone()[0])
        if not _table_exists(conn):
            return IndexStatus(False, model, None, 0, 0, {}, relevant, 0, 0.0 if relevant else None, None)
        per_model = {r[0]: int(r[1]) for r in conn.execute(f"SELECT model, COUNT(*) FROM {TABLE} GROUP BY model")}
        dim_row = conn.execute(f"SELECT dim FROM {TABLE} WHERE model = ? LIMIT 1", (model,)).fetchone()
        m_paused = f" AND m.source NOT IN ({_marks(paused)})" if paused else ""
        covered = int(
            conn.execute(
                f"SELECT COUNT(*) FROM {TABLE} e JOIN v_mentions m ON m.id = e.mention_id WHERE e.model = ?{m_paused}",
                [model, *paused],
            ).fetchone()[0]
        )
        last = conn.execute(f"SELECT MAX(created_at) FROM {TABLE}").fetchone()[0]
    finally:
        conn.close()
    return IndexStatus(
        table_exists=True, model=model, dim=int(dim_row[0]) if dim_row else None,
        vectors=sum(per_model.values()), vectors_current_model=per_model.get(model, 0),
        other_models={k: v for k, v in per_model.items() if k != model}, relevant=relevant, covered=covered,
        coverage_pct=round(100.0 * covered / relevant, 1) if relevant else None, last_built_at=last,
    )  # fmt: skip


__all__ = [
    "Embedder", "FastEmbedEmbedder", "IndexReport", "IndexStatus", "RagError", "SearchHit",
    "build_index", "default_embedder", "document_text", "index_status", "search", "update_index",
]  # fmt: skip
