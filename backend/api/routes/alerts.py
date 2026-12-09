"""GET /api/alerts - anomalies found by the analysis lane in the `alerts` table (PRD §6.6)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from db import db
from settings import settings

from ..deps import Conn, FiltersDep, iso_z

router = APIRouter()

QUOTES_PER_ALERT = 3
MAX_HOURS = 24 * 366 * 2


class AlertQuote(BaseModel):
    mention_id: str
    quote: str
    url: str | None
    source: str
    created_at: str  # ISO 8601 UTC


class AlertOut(BaseModel):
    id: int
    brand: str | None
    category: str | None  # set for brand x category anomalies
    county: str | None  # set for brand x county anomalies
    window_start: str | None
    window_end: str | None
    neg_count: int | None
    baseline_mean: float | None
    baseline_std: float | None
    z: float | None
    summary: str | None  # written by the model from the quotes; null when there is none
    created_at: str | None
    mentions_n: int  # mentions behind the alert
    quotes: list[AlertQuote]


class Alerts(BaseModel):
    hours: int
    since: str  # alerts whose window ends after this moment, ISO 8601 UTC
    as_of: str  # the "now" of the interval; in DEMO_MODE, the newest collection in the snapshot
    items: list[AlertOut]
    older_n: int  # alerts in the filter that are older than the interval


def _ids(value: str | None) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
    except ValueError:
        return []
    return [str(i) for i in parsed] if isinstance(parsed, list) else []


def _quotes(conn: sqlite3.Connection, ids: list[str], row: sqlite3.Row) -> list[AlertQuote]:
    """Real quotes of the alert: the most negative opinion of each mention on the alert's brand/category."""
    if not ids:
        return []
    cond = ["o.mention_id IN (SELECT value FROM json_each(?))", "TRIM(COALESCE(o.evidence, '')) <> ''"]
    params: list[object] = [json.dumps(ids)]
    for column in ("brand", "category"):
        if row[column]:
            cond.append(f"o.{column} = ?")
            params.append(row[column])
    rows = conn.execute(
        f"""SELECT mention_id, evidence, url, source, created_at FROM (
              SELECT o.*, ROW_NUMBER() OVER (PARTITION BY o.mention_id ORDER BY o.sentiment, o.id) AS rank
              FROM v_opinions o WHERE {" AND ".join(cond)}
            ) WHERE rank = 1 ORDER BY (COALESCE(url, '') <> '') DESC, sentiment, mention_id LIMIT ?""",
        [*params, QUOTES_PER_ALERT],
    )
    return [
        AlertQuote(
            mention_id=r["mention_id"], quote=r["evidence"], url=r["url"] or None, source=r["source"],
            created_at=iso_z(r["created_at"]) or r["created_at"],
        )  # fmt: skip
        for r in rows
    ]


def _as_of(conn: sqlite3.Connection) -> datetime:
    """Now; in DEMO_MODE the snapshot's newest collection, so the demo does not empty itself as time passes."""
    if settings.demo_mode:
        newest = iso_z(conn.execute("SELECT MAX(collected_at) FROM raw_mentions").fetchone()[0])
        if newest:
            try:
                return datetime.fromisoformat(newest.replace("Z", "+00:00"))
            except ValueError:
                pass
    return datetime.now(timezone.utc)


@router.get("/alerts", response_model=Alerts)
def alerts(
    conn: Conn,
    f: FiltersDep,
    hours: Annotated[int, Query(ge=1, le=MAX_HOURS, description="length of the interval")] = 24,
) -> Alerts:
    """Alerts whose window ends in the last `hours`, strongest first. Only `brands` and `county` filter them.

    The age of an alert is the end of its window, not the moment it was computed: a backtest run today
    over last month's data is an old alert, not a new one.
    """
    cond: list[str] = []
    params: list[object] = []
    if f.brands:
        cond.append(f"brand IN ({','.join('?' * len(f.brands))})")
        params.extend(f.brands)
    if f.county:
        cond.append("county = ?")
        params.append(f.county)
    where = f"WHERE {' AND '.join(cond)}" if cond else ""
    as_of = _as_of(conn)
    since = db.to_utc_iso(as_of - timedelta(hours=hours))
    rows = conn.execute(
        f"""SELECT id, brand, category, county, window_start, window_end, neg_count, baseline_mean,
                   baseline_std, z, summary, mention_ids, created_at
            FROM alerts {where}""",
        params,
    ).fetchall()

    def ends(row: sqlite3.Row) -> str:
        return iso_z(row["window_end"] or row["created_at"]) or ""

    recent = sorted((r for r in rows if ends(r) >= since), key=lambda r: (-(r["z"] or 0.0), r["id"]))
    items = []
    for r in recent:
        ids = _ids(r["mention_ids"])
        items.append(
            AlertOut(
                id=r["id"], brand=r["brand"], category=r["category"], county=r["county"],
                window_start=iso_z(r["window_start"]), window_end=iso_z(r["window_end"]),
                neg_count=r["neg_count"], baseline_mean=r["baseline_mean"], baseline_std=r["baseline_std"],
                z=r["z"], summary=r["summary"], created_at=iso_z(r["created_at"]),
                mentions_n=len(ids), quotes=_quotes(conn, ids, r),
            )  # fmt: skip
        )
    return Alerts(
        hours=hours, since=since, as_of=db.to_utc_iso(as_of), items=items, older_n=len(rows) - len(recent)
    )
