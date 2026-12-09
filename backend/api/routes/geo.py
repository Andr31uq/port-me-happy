"""GET /api/geo - sentiment, churn and dominant complaint per county (PRD §6.5)."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from db.models import SENTIMENT_NEG_BELOW

from .. import config
from ..deps import Conn, FiltersDep, check_choice

router = APIRouter()

PROBLEM_TOP = 5


class CountyStats(BaseModel):
    county: str  # code, e.g. BC
    n: int  # relevant mentions with an opinion about the selected brand(s)
    avg_sentiment: float | None  # mean opinion sentiment, -1..1
    churn_n: int
    churn_pct: float | None  # percent of n, 0..100
    negative_n: int  # mentions with at least one negative opinion (< -0.3)
    negative_pct: float | None
    top_negative_category: str | None  # category named in most negative mentions
    top_negative_n: int


class BrandProblems(BaseModel):
    brand: str
    label: str
    counties: list[CountyStats]  # counties with the most negative mentions, top 5


class GeoCoverage(BaseModel):
    relevant: int  # relevant mentions about the selected brand(s), county filter ignored
    with_county: int  # of them, how many have a known county
    pct: float | None


class Geo(BaseModel):
    coverage: GeoCoverage
    counties: list[CountyStats]  # only counties with data; the map draws the others as "n/a"
    problems: list[BrandProblems]


@router.get("/geo", response_model=Geo)
def geo(
    conn: Conn,
    f: FiltersDep,
    brand: Annotated[str | None, Query(description="one operator; missing = all in the `brands` filter")] = None,
) -> Geo:
    """Per county: n, mean sentiment, % churn and the dominant negative category (§8 definitions).

    A mention counts when its county is known and it has an opinion about one of the selected operators
    (orange, yoxo, digi, vodafone). % churn = mentions in which one of them is the operator left / n.
    `problems` ranks, for each selected operator, the counties by negative mentions (then by lower
    sentiment). `coverage` says how many relevant mentions have a known county (RISKS R-08); it ignores
    the `county` filter, which would make it 100% by construction.
    """
    check_choice("brand", brand, config.KPI_BRANDS)
    brands = [brand] if brand else f.kpi_brands()
    if not brands:
        return Geo(coverage=GeoCoverage(relevant=0, with_county=0, pct=None), counties=[], problems=[])
    marks = ",".join("?" * len(brands))

    cond, params = replace(f, county=None).clauses(m="o", a="o")
    cover = conn.execute(
        f"""SELECT COUNT(DISTINCT o.mention_id) AS total,
                   COUNT(DISTINCT CASE WHEN COALESCE(o.county, '') <> '' THEN o.mention_id END) AS known
            FROM v_opinions o WHERE {" AND ".join([f"o.brand IN ({marks})", *cond])}""",
        [*brands, *params],
    ).fetchone()
    coverage = GeoCoverage(
        relevant=cover["total"],
        with_county=cover["known"],
        pct=round(100 * cover["known"] / cover["total"], 1) if cover["total"] else None,
    )

    cond, params = f.clauses(m="o", a="o")
    where = " AND ".join([f"o.brand IN ({marks})", "COALESCE(o.county, '') <> ''", *cond])
    params = [*brands, *params]
    source_sql = "FROM v_opinions o JOIN v_mentions m ON m.id = o.mention_id"
    left_sql = """m.churn_intent IN ('considering', 'decided', 'done')
                  AND (m.migration_from = o.brand
                       OR (m.migration_from IS NULL AND EXISTS (
                             SELECT 1 FROM v_opinions p
                             WHERE p.mention_id = o.mention_id AND p.brand = o.brand AND p.driver = 'PUSH')))"""

    def stats(by_brand: bool) -> dict[tuple[str, str], CountyStats]:
        """(brand or "", county) -> figures."""
        dim = "o.brand" if by_brand else "''"
        negatives: dict[tuple[str, str], tuple[str, int]] = {}
        for r in conn.execute(
            f"""SELECT {dim} AS b, o.county AS c, o.category, COUNT(DISTINCT o.mention_id) AS n
                {source_sql} WHERE {where} AND o.sentiment < ?
                GROUP BY b, c, o.category ORDER BY n DESC, AVG(o.sentiment), o.category""",
            [*params, SENTIMENT_NEG_BELOW],
        ):
            negatives.setdefault((r["b"], r["c"]), (r["category"], r["n"]))
        out: dict[tuple[str, str], CountyStats] = {}
        for r in conn.execute(
            f"""SELECT {dim} AS b, o.county AS c, COUNT(DISTINCT o.mention_id) AS n, AVG(o.sentiment) AS s,
                       COUNT(DISTINCT CASE WHEN o.sentiment < ? THEN o.mention_id END) AS neg,
                       COUNT(DISTINCT CASE WHEN {left_sql} THEN o.mention_id END) AS churn
                {source_sql} WHERE {where} GROUP BY b, c""",
            [SENTIMENT_NEG_BELOW, *params],
        ):
            category, category_n = negatives.get((r["b"], r["c"]), (None, 0))
            out[(r["b"], r["c"])] = CountyStats(
                county=r["c"],
                n=r["n"],
                avg_sentiment=None if r["s"] is None else round(r["s"], 3),
                churn_n=r["churn"],
                churn_pct=round(100 * r["churn"] / r["n"], 1) if r["n"] else None,
                negative_n=r["neg"],
                negative_pct=round(100 * r["neg"] / r["n"], 1) if r["n"] else None,
                top_negative_category=category,
                top_negative_n=category_n,
            )
        return out

    counties = sorted(stats(by_brand=False).values(), key=lambda c: (-c.n, c.county))
    per_brand = stats(by_brand=True)
    problems = []
    for b in brands:
        worst = [c for (owner, _), c in per_brand.items() if owner == b and c.negative_n > 0]
        worst.sort(key=lambda c: (-c.negative_n, c.avg_sentiment or 0.0, c.county))
        problems.append(BrandProblems(brand=b, label=config.brands()[b]["label"], counties=worst[:PROBLEM_TOP]))
    return Geo(coverage=coverage, counties=counties, problems=problems)
