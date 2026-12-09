"""GET /api/retention - who leaves one operator, what people complain about, praise and choose (PRD §6.3)."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from .. import config
from ..deps import Conn, FiltersDep, check_choice, iso_z, leaving_clause

router = APIRouter()

REASON_DRIVERS = ("STAY", "PUSH", "PULL", "BARRIER")


class Reason(BaseModel):
    category: str
    n: int  # distinct mentions giving this reason
    pct: float  # percent of all reasons with the same driver, 0..100; sums to ~100 per driver
    quote: str | None  # exact fragment of a real mention; null when no reason has one
    url: str | None  # link to that mention
    mention_id: str | None
    source: str | None
    created_at: str | None  # ISO 8601 UTC
    created_at_estimated: bool


class Leaving(BaseModel):
    """Declared intent to leave the operator (`churn_intent`, `migration_from`), not complaints about it."""

    n: int  # mentions in which the operator is the one being left; the numerator of % churn
    pct: float | None  # percent of the operator's mentions, 0..100; null without mentions
    considering_n: int  # thinks about it
    decided_n: int  # has decided
    done_n: int  # has already left


class Retention(BaseModel):
    brand: str
    label: str
    n: int  # relevant mentions with at least one opinion about the brand
    leaving: Leaving
    stay: list[Reason]
    push: list[Reason]
    pull: list[Reason]
    barrier: list[Reason]
    # distinct mentions behind each list (a mention can give several reasons)
    stay_n: int
    push_n: int
    pull_n: int
    barrier_n: int


@router.get("/retention", response_model=Retention)
def retention(
    conn: Conn,
    f: FiltersDep,
    brand: Annotated[str, Query(description="operator: orange, yoxo, digi or vodafone")],
) -> Retention:
    """Distribution of the reasons (categories) per driver for one operator, each with a real quote (§8).

    All four lists read opinions about `brand` (§6, the convention of prompt v2): PUSH = any complaint or bad
    experience, which is not an intention to leave; STAY = satisfaction of its own customers; PULL = a positive
    reason to choose it; BARRIER = what stops someone from leaving it or from moving to it.
    Who says they leave is in `leaving`, read from `churn_intent` and `migration_from` (§8, % churn).
    `n` counts distinct mentions per (driver, category); `pct` = n / sum of n in the same driver.
    The quote is the opinion's `evidence` from the mention with the highest `confidence`; mentions with a
    link come first, so a reason has no link only when none of its mentions has one.
    Global filters apply, except `brands` (the screen shows one operator at a time).
    """
    check_choice("brand", brand, config.KPI_BRANDS)
    cond, params = f.clauses(m="o", a="o")
    where = " AND ".join(["o.brand = ?", *cond])
    params = [brand, *params]

    total = conn.execute(f"SELECT COUNT(DISTINCT o.mention_id) FROM v_opinions o WHERE {where}", params).fetchone()[0]
    leaving_sql, leaving_params = leaving_clause("o.mention_id", brand)
    intents = {
        r["churn_intent"]: r["n"]
        for r in conn.execute(
            f"""SELECT m.churn_intent, COUNT(DISTINCT o.mention_id) AS n
                FROM v_opinions o JOIN v_mentions m ON m.id = o.mention_id
                WHERE {where} AND {leaving_sql} GROUP BY m.churn_intent""",
            [*params, *leaving_params],
        )
    }
    leaving_n = sum(intents.values())
    marks = ",".join("?" * len(REASON_DRIVERS))
    counts = conn.execute(
        f"""SELECT o.driver, o.category, COUNT(DISTINCT o.mention_id) AS n
            FROM v_opinions o WHERE {where} AND o.driver IN ({marks})
            GROUP BY o.driver, o.category""",
        [*params, *REASON_DRIVERS],
    ).fetchall()
    mentions_per_driver = {
        r["driver"]: r["n"]
        for r in conn.execute(
            f"""SELECT o.driver, COUNT(DISTINCT o.mention_id) AS n
                FROM v_opinions o WHERE {where} AND o.driver IN ({marks}) GROUP BY o.driver""",
            [*params, *REASON_DRIVERS],
        )
    }
    quotes: dict[tuple[str, str], sqlite3.Row] = {
        (r["driver"], r["category"]): r
        for r in conn.execute(
            f"""SELECT * FROM (
                  SELECT o.driver, o.category, o.evidence, o.url, o.mention_id, o.source, o.created_at,
                         m.created_at_estimated,
                         ROW_NUMBER() OVER (
                           PARTITION BY o.driver, o.category
                           ORDER BY (COALESCE(o.url, '') <> '') DESC, m.confidence DESC, o.created_at DESC, o.id
                         ) AS rank
                  FROM v_opinions o JOIN v_mentions m ON m.id = o.mention_id
                  WHERE {where} AND o.driver IN ({marks}) AND TRIM(COALESCE(o.evidence, '')) <> ''
                ) WHERE rank = 1""",
            [*params, *REASON_DRIVERS],
        )
    }

    lists: dict[str, list[Reason]] = {}
    for driver in REASON_DRIVERS:
        rows = sorted((r for r in counts if r["driver"] == driver), key=lambda r: (-r["n"], r["category"]))
        reasons_total = sum(r["n"] for r in rows)
        lists[driver] = []
        for r in rows:
            q = quotes.get((driver, r["category"]))
            lists[driver].append(
                Reason(
                    category=r["category"],
                    n=r["n"],
                    pct=round(100 * r["n"] / reasons_total, 1),
                    quote=q["evidence"] if q else None,
                    url=(q["url"] or None) if q else None,
                    mention_id=q["mention_id"] if q else None,
                    source=q["source"] if q else None,
                    created_at=iso_z(q["created_at"]) if q else None,
                    created_at_estimated=bool(q["created_at_estimated"]) if q else False,
                )
            )

    return Retention(
        brand=brand,
        label=config.brands()[brand]["label"],
        n=total,
        leaving=Leaving(
            n=leaving_n,
            pct=round(100 * leaving_n / total, 1) if total else None,
            considering_n=intents.get("considering", 0),
            decided_n=intents.get("decided", 0),
            done_n=intents.get("done", 0),
        ),
        stay=lists["STAY"],
        push=lists["PUSH"],
        pull=lists["PULL"],
        barrier=lists["BARRIER"],
        stay_n=mentions_per_driver.get("STAY", 0),
        push_n=mentions_per_driver.get("PUSH", 0),
        pull_n=mentions_per_driver.get("PULL", 0),
        barrier_n=mentions_per_driver.get("BARRIER", 0),
    )
