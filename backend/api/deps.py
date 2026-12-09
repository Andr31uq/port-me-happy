"""Shared FastAPI dependencies: the read-only connection and the global filters (ARHITECTURE §10)."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException, Query

from db import db
from db.models import SOURCES

from . import config

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_conn() -> Iterator[sqlite3.Connection]:
    """Read-only connection (mode=ro). `norm()` is a pure helper for diacritic-insensitive search.

    The same as `db.connect(read_only=True)`, but usable from another thread: FastAPI runs this dependency
    and the route in a thread pool, not always on the same thread, and SQLite refuses that by default (500
    under simultaneous requests). One request never uses its connection from two threads at once.
    """
    uri = f"{db.read_path().resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=db.BUSY_TIMEOUT_MS / 1000, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={db.BUSY_TIMEOUT_MS}")
    conn.create_function("norm", 1, lambda v: db.normalize_text(v) if v else "", deterministic=True)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


def _parse_day(name: str, value: str | None) -> str | None:
    if value is None:
        return None
    if not _DAY.match(value):
        raise _bad(f"'{name}' must be a calendar day YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _bad(f"'{name}' is not a valid date") from None
    return value


def parse_list(name: str, value: str | None, allowed: set[str] | frozenset[str] | tuple[str, ...]) -> list[str] | None:
    if value is None:
        return None
    items = [part.strip() for part in value.split(",")]
    if not items or any(not part for part in items):
        raise _bad(f"'{name}' must be a comma-separated list without empty items")
    unknown = sorted({i for i in items if i not in allowed})
    if unknown:
        raise _bad(f"unknown value(s) for '{name}': {', '.join(unknown)}")
    return list(dict.fromkeys(items))


def check_choice(name: str, value: str | None, allowed: set[str] | frozenset[str] | tuple[str, ...]) -> str | None:
    if value is not None and value not in allowed:
        raise _bad(f"unknown value for '{name}': {value}")
    return value


@dataclass(frozen=True)
class Filters:
    """Global filters. `date_from`/`date_to` are UTC calendar days, both inclusive."""

    date_from: str | None = None
    date_to: str | None = None
    brands: list[str] | None = None
    sources: list[str] | None = None
    county: str | None = None

    def clauses(
        self, m: str = "m", a: str = "a", county_sql: str | None = None
    ) -> tuple[list[str], list[object]]:
        """SQL conditions on raw_mentions (alias m) and analyses (alias a); brands are handled by callers."""
        sql: list[str] = []
        params: list[object] = []
        if self.date_from:
            sql.append(f"substr({m}.created_at, 1, 10) >= ?")
            params.append(self.date_from)
        if self.date_to:
            sql.append(f"substr({m}.created_at, 1, 10) <= ?")
            params.append(self.date_to)
        if self.sources:
            sql.append(f"{m}.source IN ({','.join('?' * len(self.sources))})")
            params.extend(self.sources)
        if self.county:
            sql.append(f"{county_sql or a + '.county'} = ?")
            params.append(self.county)
        return sql, params

    def kpi_brands(self) -> list[str]:
        """KPI brands left after the `brands` filter."""
        return [b for b in config.KPI_BRANDS if self.brands is None or b in self.brands]


def get_filters(
    date_from: Annotated[str | None, Query(alias="from", description="UTC day YYYY-MM-DD, inclusive")] = None,
    date_to: Annotated[str | None, Query(alias="to", description="UTC day YYYY-MM-DD, inclusive")] = None,
    brands: Annotated[str | None, Query(description="comma-separated brand ids from brands.yaml")] = None,
    sources: Annotated[str | None, Query(description="comma-separated source ids")] = None,
    county: Annotated[str | None, Query(description="county code from geo_ro.yaml, e.g. BC")] = None,
) -> Filters:
    start = _parse_day("from", date_from)
    end = _parse_day("to", date_to)
    if start and end and start > end:
        raise _bad("'from' must not be after 'to'")
    return Filters(
        date_from=start,
        date_to=end,
        brands=parse_list("brands", brands, set(config.brands())),
        sources=parse_list("sources", sources, SOURCES),
        county=check_choice("county", county, config.county_codes()),
    )


FiltersDep = Annotated[Filters, Depends(get_filters)]


def leaving_clause(column: str, brand: str) -> tuple[str, list[object]]:
    """SQL condition + parameters: `column` is a mention in which `brand` is the operator being left.

    The numerator of % churn (§8). The signal is the declared intent (`churn_intent`, `migration_from`). A
    PUSH opinion is any complaint (§6), so it only says which operator is left when a mention with a
    declared intent does not name it.
    """
    sql = f"""{column} IN (
        SELECT v.id FROM v_mentions v
        WHERE v.churn_intent IN ('considering', 'decided', 'done')
          AND EXISTS (SELECT 1 FROM v_opinions x WHERE x.mention_id = v.id AND x.brand = ?)
          AND (v.migration_from = ?
               OR (v.migration_from IS NULL AND EXISTS (
                     SELECT 1 FROM v_opinions x WHERE x.mention_id = v.id AND x.brand = ? AND x.driver = 'PUSH'))))"""
    return sql, [brand, brand, brand]


def iso_z(value: str | None) -> str | None:
    """Normalise a stored timestamp to ISO 8601 UTC with a trailing Z."""
    if not value:
        return None
    from datetime import datetime, timezone

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return db.to_utc_iso(parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed)
