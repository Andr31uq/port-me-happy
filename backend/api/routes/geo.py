"""GET /api/geo and /api/geo/compare - sentiment, churn and dominant complaint per county (PRD §6.5)."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from db.models import SENTIMENT_NEG_BELOW

from .. import config
from ..deps import Conn, Filters, FiltersDep, check_choice, parse_list

router = APIRouter()

PROBLEM_TOP = 5
COMPARE_MIN, COMPARE_MAX = 2, 4


class AreaStats(BaseModel):
    n: int  # relevant mentions with an opinion about the selected brand(s)
    avg_sentiment: float | None  # mean opinion sentiment, -1..1
    churn_n: int
    churn_pct: float | None  # percent of n, 0..100
    negative_n: int  # mentions with at least one negative opinion (< -0.3)
    negative_pct: float | None
    top_negative_category: str | None  # category named in most negative mentions
    top_negative_n: int


class CountyStats(AreaStats):
    county: str  # code, e.g. BC


class OperatorStats(AreaStats):
    """Figures of one operator in one area; without mentions n is 0 and every average or percent is null."""

    brand: str
    label: str


class CompareArea(BaseModel):
    county: str | None  # code, e.g. BC; null = the whole country
    operators: list[OperatorStats]  # one per selected operator, always in the same order


class GeoCompare(BaseModel):
    counties: list[CompareArea]  # in the order they were asked for
    national: CompareArea  # the benchmark: every mention of the operator, known county or not


class BrandProblems(BaseModel):
    brand: str
    label: str
    counties: list[CountyStats]  # counties with the most negative mentions, top 5


class SourceCount(BaseModel):
    source: str
    n: int


class GeoCoverage(BaseModel):
    relevant: int  # relevant mentions about the selected brand(s), county filter ignored
    with_county: int  # of them, how many have a known county
    pct: float | None
    # where the mentions with a known county come from, most first: shop reviews are not the whole conversation
    by_source: list[SourceCount]


class Geo(BaseModel):
    coverage: GeoCoverage
    counties: list[CountyStats]  # only counties with data; the map draws the others as "n/a"
    problems: list[BrandProblems]


def _figures(
    conn: sqlite3.Connection, f: Filters, brands: list[str], *, by_brand: bool = False, by_county: bool = True
) -> dict[tuple[str, str], AreaStats]:
    """(brand or "", county or "") -> figures. Without `by_county`, mentions of unknown county count too."""
    marks = ",".join("?" * len(brands))
    cond, params = f.clauses(m="o", a="o")
    known = ["COALESCE(o.county, '') <> ''"] if by_county else []
    where = " AND ".join([f"o.brand IN ({marks})", *known, *cond])
    params = [*brands, *params]
    brand_dim = "o.brand" if by_brand else "''"
    county_dim = "o.county" if by_county else "''"
    source_sql = "FROM v_opinions o JOIN v_mentions m ON m.id = o.mention_id"
    left_sql = """m.churn_intent IN ('considering', 'decided', 'done')
                  AND (m.migration_from = o.brand
                       OR (m.migration_from IS NULL AND EXISTS (
                             SELECT 1 FROM v_opinions p
                             WHERE p.mention_id = o.mention_id AND p.brand = o.brand AND p.driver = 'PUSH')))"""

    negatives: dict[tuple[str, str], tuple[str, int]] = {}
    for r in conn.execute(
        f"""SELECT {brand_dim} AS b, {county_dim} AS c, o.category, COUNT(DISTINCT o.mention_id) AS n
            {source_sql} WHERE {where} AND o.sentiment < ?
            GROUP BY b, c, o.category ORDER BY n DESC, AVG(o.sentiment), o.category""",
        [*params, SENTIMENT_NEG_BELOW],
    ):
        negatives.setdefault((r["b"], r["c"]), (r["category"], r["n"]))
    out: dict[tuple[str, str], AreaStats] = {}
    for r in conn.execute(
        f"""SELECT {brand_dim} AS b, {county_dim} AS c, COUNT(DISTINCT o.mention_id) AS n, AVG(o.sentiment) AS s,
                   COUNT(DISTINCT CASE WHEN o.sentiment < ? THEN o.mention_id END) AS neg,
                   COUNT(DISTINCT CASE WHEN {left_sql} THEN o.mention_id END) AS churn
            {source_sql} WHERE {where} GROUP BY b, c""",
        [SENTIMENT_NEG_BELOW, *params],
    ):
        category, category_n = negatives.get((r["b"], r["c"]), (None, 0))
        out[(r["b"], r["c"])] = AreaStats(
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


def _by_county(figures: dict[tuple[str, str], AreaStats]) -> list[CountyStats]:
    return [CountyStats(county=county, **stats.model_dump()) for (_, county), stats in figures.items()]


NO_MENTIONS = AreaStats(
    n=0, avg_sentiment=None, churn_n=0, churn_pct=None, negative_n=0, negative_pct=None,
    top_negative_category=None, top_negative_n=0,
)  # fmt: skip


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
        return Geo(coverage=GeoCoverage(relevant=0, with_county=0, pct=None, by_source=[]), counties=[], problems=[])
    marks = ",".join("?" * len(brands))

    cond, params = replace(f, county=None).clauses(m="o", a="o")
    cover_where = " AND ".join([f"o.brand IN ({marks})", *cond])
    cover = conn.execute(
        f"""SELECT COUNT(DISTINCT o.mention_id) AS total,
                   COUNT(DISTINCT CASE WHEN COALESCE(o.county, '') <> '' THEN o.mention_id END) AS known
            FROM v_opinions o WHERE {cover_where}""",
        [*brands, *params],
    ).fetchone()
    sources = conn.execute(
        f"""SELECT o.source, COUNT(DISTINCT o.mention_id) AS n FROM v_opinions o
            WHERE {cover_where} AND COALESCE(o.county, '') <> '' GROUP BY o.source ORDER BY n DESC, o.source""",
        [*brands, *params],
    ).fetchall()
    coverage = GeoCoverage(
        relevant=cover["total"],
        with_county=cover["known"],
        pct=round(100 * cover["known"] / cover["total"], 1) if cover["total"] else None,
        by_source=[SourceCount(source=r["source"], n=r["n"]) for r in sources],
    )

    counties = sorted(_by_county(_figures(conn, f, brands)), key=lambda c: (-c.n, c.county))
    per_brand = _figures(conn, f, brands, by_brand=True)
    problems = []
    for b in brands:
        own = {key: figures for key, figures in per_brand.items() if key[0] == b and figures.negative_n > 0}
        worst = _by_county(own)
        worst.sort(key=lambda c: (-c.negative_n, c.avg_sentiment or 0.0, c.county))
        problems.append(BrandProblems(brand=b, label=config.brands()[b]["label"], counties=worst[:PROBLEM_TOP]))
    return Geo(coverage=coverage, counties=counties, problems=problems)


@router.get("/geo/compare", response_model=GeoCompare)
def geo_compare(
    conn: Conn,
    f: FiltersDep,
    counties: Annotated[
        str, Query(description=f"{COMPARE_MIN}-{COMPARE_MAX} county codes from geo_ro.yaml, comma separated: B,CJ,IS")
    ],
    brand: Annotated[str | None, Query(description="one operator; missing = all in the `brands` filter")] = None,
) -> GeoCompare:
    """The figures of `/geo` per operator, side by side for 2-4 counties, plus the whole country.

    Period, source and operator filters apply as on the map. The `county` filter does not: the counties to
    show are the ones in `counties`. The country counts all mentions, including those of unknown county, so
    it is not the average of the counties.
    """
    check_choice("brand", brand, config.KPI_BRANDS)
    codes = parse_list("counties", counties, config.county_codes()) or []
    if not COMPARE_MIN <= len(codes) <= COMPARE_MAX:
        raise HTTPException(
            status_code=422, detail=f"'counties' must name {COMPARE_MIN} to {COMPARE_MAX} different counties"
        )
    brands = [brand] if brand else f.kpi_brands()
    f = replace(f, county=None)
    per_county = _figures(conn, f, brands, by_brand=True) if brands else {}
    country = _figures(conn, f, brands, by_brand=True, by_county=False) if brands else {}

    def area(county: str | None) -> CompareArea:
        figures = country if county is None else per_county
        return CompareArea(
            county=county,
            operators=[
                OperatorStats(
                    brand=b,
                    label=config.brands()[b]["label"],
                    **figures.get((b, county or ""), NO_MENTIONS).model_dump(),
                )
                for b in brands
            ],
        )

    return GeoCompare(counties=[area(code) for code in codes], national=area(None))
