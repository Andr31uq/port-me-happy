"""GET /api/mentions - paginated relevant mentions with their opinions (Explorer)."""

from __future__ import annotations

import math
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from db import db
from db.models import BRANDS, CATEGORIES, DRIVERS, SOURCES

from .. import config
from ..deps import Conn, FiltersDep, check_choice, iso_z, leaving_clause

router = APIRouter()

MAX_PAGE_SIZE = 100
MAX_PAGE = 1_000_000  # keeps the OFFSET inside SQLite's integers


class OpinionOut(BaseModel):
    brand: str
    service: str | None
    category: str
    sentiment: float
    driver: str
    evidence: str | None


class MigrationOut(BaseModel):
    from_brand: str | None
    to_brand: str | None
    status: str | None


class MentionOut(BaseModel):
    id: str
    source: str
    url: str | None
    parent_title: str | None
    text: str
    rating: float | None
    likes: int | None
    replies: int | None
    created_at: str  # ISO 8601 UTC
    created_at_estimated: bool
    emotion: str | None
    urgency: int | None
    churn_intent: str | None
    migration: MigrationOut
    segment: str | None
    life_stage: str | None
    location_mentioned: str | None
    county: str | None
    sarcasm: bool
    summary: str | None
    confidence: float | None
    opinions: list[OpinionOut]


class MentionsPage(BaseModel):
    items: list[MentionOut]
    total: int  # mentions matching the filters
    page: int
    page_size: int
    pages: int  # 0 when total = 0


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/mentions", response_model=MentionsPage)
def mentions(
    conn: Conn,
    f: FiltersDep,
    brand: Annotated[str | None, Query(description="brand id (brands.yaml, incl. telekom)")] = None,
    category: Annotated[str | None, Query(description="taxonomy category key")] = None,
    driver: Annotated[str | None, Query(description="PUSH|PULL|STAY|BARRIER|NONE")] = None,
    source: Annotated[str | None, Query(description="single source id")] = None,
    migration_from: Annotated[str | None, Query(description="operator left; 'unknown' = not named")] = None,
    migration_to: Annotated[str | None, Query(description="operator chosen; 'unknown' = not named")] = None,
    migration_status: Annotated[str | None, Query(description="declared|considering")] = None,
    leaving: Annotated[str | None, Query(description="operator whose declared leavers to show")] = None,
    q: Annotated[str | None, Query(description="text search in text and summary, diacritics ignored")] = None,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
) -> MentionsPage:
    """Relevant, analysed mentions, newest first, each with all of its opinions.

    Mention-level filters: period, `sources` / `source` (both apply), `county`. Opinion-level filters
    (`brands`, `brand`, `category`, `driver`) must hold on the same opinion of the mention. The returned
    `opinions` are always all the mention's opinions, not only the matching ones. `q` is a
    case- and diacritic-insensitive substring search in the text and the summary. The `migration_*`
    parameters select the mentions behind one flow of /migrations (called without `brands`, which here
    filters opinions, not the operators of the move). `leaving` selects the mentions behind `leaving.n` of
    /retention: their authors say they left, will leave or think about leaving that operator.
    """
    check_choice("brand", brand, set(config.brands()))
    check_choice("category", category, CATEGORIES)
    check_choice("driver", driver, DRIVERS)
    check_choice("source", source, SOURCES)
    check_choice("migration_from", migration_from, {*BRANDS, "unknown"})
    check_choice("migration_to", migration_to, {*BRANDS, "unknown"})
    check_choice("migration_status", migration_status, ("declared", "considering"))

    check_choice("leaving", leaving, config.KPI_BRANDS)

    cond, params = f.clauses()
    cond.insert(0, "a.is_relevant = 1")
    if leaving:
        leaving_sql, leaving_params = leaving_clause("m.id", leaving)
        cond.append(leaving_sql)
        params.extend(leaving_params)
    if source:
        cond.append("m.source = ?")
        params.append(source)
    for column, value in (("migration_from", migration_from), ("migration_to", migration_to)):
        if value:
            cond.append(f"COALESCE(a.{column}, 'unknown') = ?")
            params.append(value)
    if migration_status:
        cond.append("a.migration_status = ?")
        params.append(migration_status)
    if q and q.strip():
        cond.append("(norm(m.text) LIKE ? ESCAPE '\\' OR norm(a.summary) LIKE ? ESCAPE '\\')")
        pattern = f"%{_like_escape(db.normalize_text(q))}%"
        params.extend([pattern, pattern])

    op_cond: list[str] = []
    op_params: list[object] = []
    if f.brands:
        op_cond.append(f"o.brand IN ({','.join('?' * len(f.brands))})")
        op_params.extend(f.brands)
    for column, value in (("brand", brand), ("category", category), ("driver", driver)):
        if value:
            op_cond.append(f"o.{column} = ?")
            op_params.append(value)
    if op_cond:
        cond.append(
            "EXISTS (SELECT 1 FROM opinions o WHERE o.mention_id = m.id AND " + " AND ".join(op_cond) + ")"
        )
        params.extend(op_params)

    where = " AND ".join(cond)
    from_sql = "FROM raw_mentions m JOIN analyses a ON a.mention_id = m.id"
    total = conn.execute(f"SELECT COUNT(*) {from_sql} WHERE {where}", params).fetchone()[0]
    rows = conn.execute(
        f"""SELECT m.id, m.source, m.url, m.parent_title, m.text, m.rating, m.likes, m.replies,
                   m.created_at, m.created_at_estimated,
                   a.emotion, a.urgency, a.churn_intent, a.migration_from, a.migration_to, a.migration_status,
                   a.segment, a.life_stage, a.location_mentioned, a.county, a.sarcasm, a.summary, a.confidence
            {from_sql} WHERE {where}
            ORDER BY m.created_at DESC, m.id LIMIT ? OFFSET ?""",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()

    opinions: dict[str, list[OpinionOut]] = {r["id"]: [] for r in rows}
    if rows:
        ids = list(opinions)
        for o in conn.execute(
            f"""SELECT mention_id, brand, service, category, sentiment, driver, evidence FROM opinions
                WHERE mention_id IN ({','.join('?' * len(ids))}) ORDER BY id""",
            ids,
        ):
            opinions[o["mention_id"]].append(
                OpinionOut(
                    brand=o["brand"], service=o["service"], category=o["category"],
                    sentiment=o["sentiment"], driver=o["driver"], evidence=o["evidence"],
                )  # fmt: skip
            )

    items = [
        MentionOut(
            id=r["id"], source=r["source"], url=r["url"], parent_title=r["parent_title"], text=r["text"],
            rating=r["rating"], likes=r["likes"], replies=r["replies"],
            created_at=iso_z(r["created_at"]) or r["created_at"],
            created_at_estimated=bool(r["created_at_estimated"]),
            emotion=r["emotion"], urgency=r["urgency"], churn_intent=r["churn_intent"],
            migration=MigrationOut(
                from_brand=r["migration_from"], to_brand=r["migration_to"], status=r["migration_status"]
            ),
            segment=r["segment"], life_stage=r["life_stage"], location_mentioned=r["location_mentioned"],
            county=r["county"], sarcasm=bool(r["sarcasm"]), summary=r["summary"], confidence=r["confidence"],
            opinions=opinions[r["id"]],
        )  # fmt: skip
        for r in rows
    ]
    return MentionsPage(
        items=items, total=total, page=page, page_size=page_size, pages=math.ceil(total / page_size)
    )
