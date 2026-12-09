"""GET /api/overview - KPI per brand, weekly trend, rising topics, database totals."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel

from db.models import SENTIMENT_NEG_BELOW

from .. import config
from ..deps import Conn, FiltersDep

router = APIRouter()

CHURN_INTENTS = ("considering", "decided", "done")
RISING_WINDOW_DAYS = 7
RISING_TOP = 5


class BrandKpi(BaseModel):
    brand: str
    label: str
    parent: str
    n: int  # relevant mentions with at least one opinion about the brand (= volume)
    opinions_n: int  # opinions about the brand behind avg_sentiment
    avg_sentiment: float | None  # mean opinion sentiment, -1..1; null without opinions
    churn_n: int  # mentions in which the brand is the operator being left
    churn_pct: float | None  # percent, 0..100; null when n = 0
    share_of_voice_pct: float | None  # percent of all relevant mentions; null when there are none
    customers_m: float | None  # mobile customers, millions (market.yaml); null when not published
    customers_as_of: str | None
    noise_per_million: float | None  # n / customers_m
    negative_n: int  # mentions with at least one negative opinion (< -0.3) about the brand
    negative_noise_per_million: float | None


class TrendPoint(BaseModel):
    week_start: str  # Monday of the week, ISO 8601 UTC
    brand: str
    n: int  # mentions with an opinion about the brand that week
    avg_sentiment: float | None


class RisingTopic(BaseModel):
    category: str
    n_current: int
    n_previous: int
    change_pct: float | None  # null when n_previous = 0 (new topic)
    avg_sentiment: float | None  # current window


class RisingWindow(BaseModel):
    current_from: str
    current_to: str
    previous_from: str
    previous_to: str


class Totals(BaseModel):
    collected: int
    candidates: int
    analyzed: int
    relevant: int


class Overview(BaseModel):
    totals: Totals
    relevant_total: int
    kpis: list[BrandKpi]
    trend: list[TrendPoint]
    rising_topics: list[RisingTopic]
    rising_window: RisingWindow | None


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(float(value), digits)


@router.get("/overview", response_model=Overview)
def overview(conn: Conn, f: FiltersDep) -> Overview:
    """KPI per brand (orange, yoxo, digi, vodafone), weekly trend and rising topics.

    Interpretations of ARHITECTURE §8 (and the `totals` block, which is an addition to the §10 table):
    - `totals` uses period, source and county filters only (brands do not exist before analysis);
      `collected` = all raw_mentions, `candidates` = is_candidate = 1, `analyzed` = rows in analyses,
      `relevant` = analyses.is_relevant = 1. County = analyses.county, else raw_mentions.place_county.
    - Volume `n` = distinct relevant mentions with at least one opinion about the brand.
    - Share of voice = n / all relevant mentions in the filter (`relevant_total`); mentions can cite several
      brands, so the shares do not sum to 100. The `brands` filter does not change the denominator.
    - % churn: denominator = n. Numerator = those mentions with churn_intent considering/decided/done where
      the brand is the operator left (migration_from = brand, or migration_from empty and the brand has a
      PUSH opinion in the mention). The mention must also have an opinion about the brand.
    - Noise per 1M = n / mobile customers (millions); null for yoxo (no separate customer figure) and for
      brands without one. It is over the selected period, not annualised.
    - Trend: weekly (Monday, UTC), excludes mentions with created_at_estimated = 1.
    - Rising topics: categories whose distinct-mention count in the last 7 days grew over the 7 days before
      (the window ends at the `to` filter, else at the newest relevant mention). Top 5 by absolute growth.
    - Percentages are 0..100, rounded to 1 decimal; sentiment is rounded to 3 decimals.
    """
    # --- totals (raw_mentions LEFT JOIN analyses) ---
    cond, params = f.clauses(county_sql="COALESCE(a.county, m.place_county)")
    where = ("WHERE " + " AND ".join(cond)) if cond else ""
    row = conn.execute(
        f"""SELECT COUNT(*) AS collected,
                   COALESCE(SUM(m.is_candidate = 1), 0) AS candidates,
                   COALESCE(SUM(a.mention_id IS NOT NULL), 0) AS analyzed,
                   COALESCE(SUM(a.is_relevant = 1), 0) AS relevant
            FROM raw_mentions m LEFT JOIN analyses a ON a.mention_id = m.id {where}""",
        params,
    ).fetchone()
    totals = Totals(
        collected=row["collected"], candidates=row["candidates"], analyzed=row["analyzed"], relevant=row["relevant"]
    )

    # --- relevant mentions (analysis-based filters) ---
    cond, params = f.clauses()
    base_where = " AND ".join(["a.is_relevant = 1", *cond])
    relevant_total = conn.execute(
        f"SELECT COUNT(*) FROM raw_mentions m JOIN analyses a ON a.mention_id = m.id WHERE {base_where}", params
    ).fetchone()[0]

    brands = f.kpi_brands()
    if not brands:
        return Overview(
            totals=totals, relevant_total=relevant_total, kpis=[], trend=[], rising_topics=[], rising_window=None
        )
    marks = ",".join("?" * len(brands))
    opinion_from = (
        "FROM opinions o JOIN raw_mentions m ON m.id = o.mention_id JOIN analyses a ON a.mention_id = o.mention_id"
    )
    opinion_where = f"{base_where} AND o.brand IN ({marks})"
    opinion_params = [*params, *brands]

    stats = {
        r["brand"]: r
        for r in conn.execute(
            f"""SELECT o.brand, COUNT(DISTINCT o.mention_id) AS n, COUNT(*) AS opinions_n, AVG(o.sentiment) AS avg_s,
                       COUNT(DISTINCT CASE WHEN o.sentiment < ? THEN o.mention_id END) AS neg_n
                {opinion_from} WHERE {opinion_where} GROUP BY o.brand""",
            [SENTIMENT_NEG_BELOW, *opinion_params],
        )
    }
    churn = {
        r["brand"]: r["c"]
        for r in conn.execute(
            f"""SELECT o.brand, COUNT(DISTINCT o.mention_id) AS c
                {opinion_from}
                WHERE {opinion_where}
                  AND a.churn_intent IN ({",".join("?" * len(CHURN_INTENTS))})
                  AND (a.migration_from = o.brand
                       OR (a.migration_from IS NULL AND EXISTS (
                             SELECT 1 FROM opinions p
                             WHERE p.mention_id = o.mention_id AND p.brand = o.brand AND p.driver = 'PUSH')))
                GROUP BY o.brand""",
            [*opinion_params, *CHURN_INTENTS],
        )
    }

    customers = config.market().get("mobile_customers_total", {})
    kpis: list[BrandKpi] = []
    for brand in brands:
        s = stats.get(brand)
        n = s["n"] if s else 0
        neg_n = s["neg_n"] if s else 0
        churn_n = churn.get(brand, 0)
        market = customers.get(brand)
        millions = float(market["value"]) if market else None
        # Nothing analysed yet: a noise of 0 would be a claim, so it stays null.
        noise_base = millions if relevant_total else None
        kpis.append(
            BrandKpi(
                brand=brand,
                label=config.brands()[brand]["label"],
                parent=config.brands()[brand]["parent"],
                n=n,
                opinions_n=s["opinions_n"] if s else 0,
                avg_sentiment=_round(s["avg_s"], 3) if s else None,
                churn_n=churn_n,
                churn_pct=_round(100 * churn_n / n, 1) if n else None,
                share_of_voice_pct=_round(100 * n / relevant_total, 1) if relevant_total else None,
                customers_m=millions,
                customers_as_of=str(market["as_of"]) if market else None,
                noise_per_million=_round(n / noise_base, 2) if noise_base else None,
                negative_n=neg_n,
                negative_noise_per_million=_round(neg_n / noise_base, 2) if noise_base else None,
            )
        )

    # --- weekly trend (estimated dates excluded) ---
    trend = [
        TrendPoint(
            week_start=f"{r['wk']}T00:00:00Z", brand=r["brand"], n=r["n"], avg_sentiment=_round(r["avg_s"], 3)
        )
        for r in conn.execute(
            f"""SELECT date(substr(m.created_at, 1, 10), 'weekday 0', '-6 days') AS wk, o.brand,
                       COUNT(DISTINCT o.mention_id) AS n, AVG(o.sentiment) AS avg_s
                {opinion_from} WHERE {opinion_where} AND m.created_at_estimated = 0
                GROUP BY wk, o.brand ORDER BY wk, o.brand""",
            opinion_params,
        )
    ]

    # --- rising topics ---
    window: RisingWindow | None = None
    topics: list[RisingTopic] = []
    end_day = f.date_to
    if end_day is None:
        end_day = conn.execute(
            f"SELECT MAX(substr(m.created_at, 1, 10)) FROM raw_mentions m JOIN analyses a ON a.mention_id = m.id "
            f"WHERE {base_where} AND m.created_at_estimated = 0",
            params,
        ).fetchone()[0]
    if end_day:
        end = date.fromisoformat(end_day)
        cur_from = end - timedelta(days=RISING_WINDOW_DAYS - 1)
        prev_to = cur_from - timedelta(days=1)
        prev_from = prev_to - timedelta(days=RISING_WINDOW_DAYS - 1)
        window = RisingWindow(
            current_from=cur_from.isoformat(), current_to=end.isoformat(),
            previous_from=prev_from.isoformat(), previous_to=prev_to.isoformat(),
        )  # fmt: skip
        day = "substr(m.created_at, 1, 10)"
        rows = conn.execute(
            f"""SELECT o.category,
                       COUNT(DISTINCT CASE WHEN {day} BETWEEN ? AND ? THEN o.mention_id END) AS cur,
                       COUNT(DISTINCT CASE WHEN {day} BETWEEN ? AND ? THEN o.mention_id END) AS prev,
                       AVG(CASE WHEN {day} BETWEEN ? AND ? THEN o.sentiment END) AS cur_avg
                {opinion_from} WHERE {opinion_where} AND m.created_at_estimated = 0 AND {day} BETWEEN ? AND ?
                GROUP BY o.category""",
            [
                cur_from.isoformat(), end.isoformat(),
                prev_from.isoformat(), prev_to.isoformat(),
                cur_from.isoformat(), end.isoformat(),
                *opinion_params,
                prev_from.isoformat(), end.isoformat(),
            ],
        ).fetchall()  # fmt: skip
        grown = [r for r in rows if r["cur"] > r["prev"]]
        grown.sort(key=lambda r: (-(r["cur"] - r["prev"]), r["category"]))
        topics = [
            RisingTopic(
                category=r["category"],
                n_current=r["cur"],
                n_previous=r["prev"],
                change_pct=_round(100 * (r["cur"] - r["prev"]) / r["prev"], 1) if r["prev"] else None,
                avg_sentiment=_round(r["cur_avg"], 3),
            )
            for r in grown[:RISING_TOP]
        ]

    return Overview(
        totals=totals,
        relevant_total=relevant_total,
        kpis=kpis,
        trend=trend,
        rising_topics=topics,
        rising_window=window,
    )
