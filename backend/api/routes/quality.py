"""GET /api/quality - volume per source, collection runs, Claude cost, accuracy on the gold set (PRD §6.8)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from db import db
from settings import settings

from ..deps import Conn, iso_z

router = APIRouter()

RECENT_RUNS = 20


class SourceVolume(BaseModel):
    source: str
    collected: int
    candidates: int  # passed the pre-filter (brand + Romanian)
    analyzed: int
    relevant: int
    pending: int  # candidates waiting for the analysis
    failed: int
    newest_mention_at: str | None  # ISO 8601 UTC
    runs: int
    collect_cost_usd: float | None  # sum of collection_runs.est_cost_usd; null when no run is logged


class SkipCount(BaseModel):
    reason: str
    n: int


class RunOut(BaseModel):
    id: int
    source: str
    status: str | None
    started_at: str | None
    finished_at: str | None
    items_new: int | None
    items_total: int | None
    est_cost_usd: float | None
    error: str | None  # redacted when stored


class LlmUsage(BaseModel):
    model: str
    purpose: str  # extract|chat|alert_summary|eval
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float


class Budget(BaseModel):
    spent_usd: float
    limit_usd: float


class Budgets(BaseModel):
    analysis: Budget  # purposes extract + eval
    chat: Budget  # purposes chat + alert_summary
    apify: Budget  # all collection_runs


class ExtractionModel(BaseModel):
    model: str | None
    prompt_version: str | None
    analyzed: int


class FieldAccuracy(BaseModel):
    field: str
    n: int
    correct: int
    accuracy_pct: float | None  # 0..100; null when n = 0
    threshold_pct: float | None  # PRD §7; null when the field has no target
    passes: bool | None


class ModelQuality(BaseModel):
    model: str
    prompt_version: str | None
    with_prediction: int
    without_prediction: int
    fields: list[FieldAccuracy]
    calls: int
    cost_usd: float
    cost_per_1000_usd: float | None


class GoldReport(BaseModel):
    mentions: int
    relevant: int
    not_relevant: int
    models: list[ModelQuality]
    recommendation: str | None  # null until there are labels and predictions


class Quality(BaseModel):
    sources: list[SourceVolume]
    skipped: list[SkipCount]
    runs: list[RunOut]  # newest first, at most 20
    runs_total: int
    llm: list[LlmUsage]
    llm_total_usd: float
    extract_cost_per_1000_usd: float | None  # extraction cost per 1,000 analysed mentions
    extraction_models: list[ExtractionModel]
    budgets: Budgets
    gold: GoldReport


def _pct(value: float | None) -> float | None:
    return None if value is None else round(100 * value, 1)


def _gold(conn: Conn) -> GoldReport:
    # Imported here: gold_eval pulls in the Claude client, which no other route needs at start-up.
    from analysis import gold_eval

    report = gold_eval.accuracy_report(conn)
    gold, models = report["gold"], report["models"]
    return GoldReport(
        mentions=gold["mentions"],
        relevant=gold["relevant"],
        not_relevant=gold["not_relevant"],
        models=[
            ModelQuality(
                model=m["model"],
                prompt_version=m["prompt_version"],
                with_prediction=m["with_prediction"],
                without_prediction=m["without_prediction"],
                fields=[
                    FieldAccuracy(
                        field=name, n=s["n"], correct=s["correct"], accuracy_pct=_pct(s["accuracy"]),
                        threshold_pct=_pct(s["threshold"]), passes=s["passes"],
                    )  # fmt: skip
                    for name, s in m["fields"].items()
                ],
                calls=m["cost"]["calls"],
                cost_usd=m["cost"]["usd"],
                # 0 calls logged = the cost is not known, not zero
                cost_per_1000_usd=m["cost"]["per_1000_mentions_usd"] if m["cost"]["calls"] else None,
            )
            for m in models
        ],
        recommendation=report["recommendation"] if gold["mentions"] and models else None,
    )


@router.get("/quality", response_model=Quality)
def quality(conn: Conn) -> Quality:
    """Figures straight from `raw_mentions`, `collection_runs`, `llm_usage` and the gold set. No filters apply.

    `extract_cost_per_1000_usd` divides all logged extraction cost (retries included) by the analysed
    mentions, so it is what a thousand mentions really cost; null until something was analysed and logged.
    """
    runs_by_source = {
        r["source"]: r
        for r in conn.execute(
            "SELECT source, COUNT(*) AS runs, SUM(est_cost_usd) AS cost FROM collection_runs GROUP BY source"
        )
    }
    volumes = {
        r["source"]: r
        for r in conn.execute(
            """SELECT m.source, COUNT(*) AS collected, SUM(m.is_candidate = 1) AS candidates,
                      SUM(a.mention_id IS NOT NULL) AS analyzed, COALESCE(SUM(a.is_relevant = 1), 0) AS relevant,
                      SUM(m.is_candidate = 1 AND m.analysis_status = 'pending') AS pending,
                      SUM(m.analysis_status = 'failed') AS failed, MAX(m.created_at) AS newest
               FROM raw_mentions m LEFT JOIN analyses a ON a.mention_id = m.id GROUP BY m.source"""
        )
    }
    sources = []
    for name in {*volumes, *runs_by_source}:
        v, r = volumes.get(name), runs_by_source.get(name)
        sources.append(
            SourceVolume(
                source=name,
                collected=v["collected"] if v else 0,
                candidates=v["candidates"] if v else 0,
                analyzed=v["analyzed"] if v else 0,
                relevant=v["relevant"] if v else 0,
                pending=v["pending"] if v else 0,
                failed=v["failed"] if v else 0,
                newest_mention_at=iso_z(v["newest"]) if v else None,
                runs=r["runs"] if r else 0,
                collect_cost_usd=r["cost"] if r else None,
            )
        )
    sources.sort(key=lambda s: (-s.collected, s.source))

    llm = [
        LlmUsage(
            model=r["model"] or "?", purpose=r["purpose"] or "?", calls=r["calls"], input_tokens=r["i"],
            output_tokens=r["o"], cache_read_tokens=r["cr"], cache_write_tokens=r["cw"], cost_usd=r["cost"],
        )  # fmt: skip
        for r in conn.execute(
            """SELECT model, purpose, COUNT(*) AS calls, COALESCE(SUM(input_tokens), 0) AS i,
                      COALESCE(SUM(output_tokens), 0) AS o, COALESCE(SUM(cache_read_tokens), 0) AS cr,
                      COALESCE(SUM(cache_write_tokens), 0) AS cw, COALESCE(SUM(est_cost_usd), 0) AS cost
               FROM llm_usage GROUP BY model, purpose ORDER BY cost DESC, model, purpose"""
        )
    ]
    extract_cost = sum(u.cost_usd for u in llm if u.purpose == "extract")
    analyzed = sum(s.analyzed for s in sources)

    runs = conn.execute(
        """SELECT id, source, status, started_at, finished_at, items_new, items_total, est_cost_usd, error
           FROM collection_runs ORDER BY id DESC LIMIT ?""",
        (RECENT_RUNS,),
    )
    return Quality(
        sources=sources,
        skipped=[
            SkipCount(reason=r["reason"], n=r["n"])
            for r in conn.execute(
                """SELECT COALESCE(skip_reason, 'unknown') AS reason, COUNT(*) AS n FROM raw_mentions
                   WHERE analysis_status = 'skipped' GROUP BY reason ORDER BY n DESC, reason"""
            )
        ],
        runs=[
            RunOut(
                id=r["id"], source=r["source"], status=r["status"], started_at=iso_z(r["started_at"]),
                finished_at=iso_z(r["finished_at"]), items_new=r["items_new"], items_total=r["items_total"],
                est_cost_usd=r["est_cost_usd"], error=r["error"],
            )  # fmt: skip
            for r in runs
        ],
        runs_total=sum(r["runs"] for r in runs_by_source.values()),
        llm=llm,
        llm_total_usd=sum(u.cost_usd for u in llm),
        extract_cost_per_1000_usd=1000 * extract_cost / analyzed if analyzed and extract_cost else None,
        extraction_models=[
            ExtractionModel(model=r["model"], prompt_version=r["prompt_version"], analyzed=r["n"])
            for r in conn.execute(
                """SELECT model, prompt_version, COUNT(*) AS n FROM analyses
                   GROUP BY model, prompt_version ORDER BY n DESC"""
            )
        ],
        budgets=Budgets(
            analysis=Budget(spent_usd=db.llm_spend_usd(conn, ["extract", "eval"]), limit_usd=settings.analysis_budget_usd),
            chat=Budget(spent_usd=db.llm_spend_usd(conn, ["chat", "alert_summary"]), limit_usd=settings.chat_budget_usd),
            apify=Budget(spent_usd=db.collection_spend_usd(conn), limit_usd=settings.apify_budget_usd),
        ),
        gold=_gold(conn),
    )
