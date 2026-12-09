"""POST /api/collect/{source} and GET /api/collect/requests/{id} - the "Refresh live" queue.

The API never collects: it inserts a row in `collect_requests` and answers at once; the worker executes it.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path
from pydantic import BaseModel

from db import db
from db.models import SOURCES, RequestStatus
from settings import settings

from .. import config
from ..deps import Conn, check_choice, iso_z

router = APIRouter()

DEMO_MESSAGE = "Mod demo: colectarea live este oprită, datele vin din snapshot."
BUSY_MESSAGE = "Baza de date este ocupată cu altă colectare. Încearcă din nou în câteva secunde."


class CollectAccepted(BaseModel):
    request_id: int
    status: RequestStatus
    already_active: bool  # true = the source already had a queued/running request, which is returned


class CollectRequestOut(BaseModel):
    id: int
    source: str
    status: RequestStatus
    requested_at: str  # ISO 8601 UTC
    started_at: str | None
    finished_at: str | None
    items_new: int | None
    items_analyzed: int | None
    error: str | None  # secrets already redacted when the worker wrote it


class CollectSource(BaseModel):
    source: str
    enabled: bool  # can be refreshed live: enabled and not paused in sources.yaml


class CollectSources(BaseModel):
    demo_mode: bool
    sources: list[CollectSource]


def _can_refresh(source: str) -> bool:
    block = config.sources().get(source) or {}
    return bool(block.get("enabled")) and not block.get("paused")


@router.get("/collect/sources", response_model=CollectSources)
def collect_sources() -> CollectSources:
    """Which sources the "Refresh live" button may use right now."""
    return CollectSources(
        demo_mode=settings.demo_mode,
        sources=[CollectSource(source=s, enabled=_can_refresh(s)) for s in SOURCES],
    )


def _active_request(conn: sqlite3.Connection, source: str) -> CollectAccepted | None:
    row = conn.execute(
        """SELECT id, status FROM collect_requests
           WHERE source = ? AND status IN ('queued', 'running') ORDER BY id DESC LIMIT 1""",
        (source,),
    ).fetchone()
    if row is None:
        return None
    return CollectAccepted(request_id=row["id"], status=row["status"], already_active=True)


@router.post("/collect/{source}", response_model=CollectAccepted, status_code=202)
def collect(source: str) -> CollectAccepted:
    """Queue a live collection for one source and answer immediately.

    422 unknown source; 409 in DEMO_MODE or when the source is disabled/paused in sources.yaml; 503 when
    the worker holds the write lock longer than the busy timeout. A source
    that already has a queued or running request gets that one back, so a double click costs nothing
    (each YouTube refresh spends ~1,200 quota units, RISKS R-51).
    """
    check_choice("source", source, SOURCES)
    if settings.demo_mode:
        raise HTTPException(status_code=409, detail=DEMO_MESSAGE)
    if not _can_refresh(source):
        raise HTTPException(status_code=409, detail=f"Sursa „{source}” nu este activă pentru colectare.")
    conn = db.connect()
    try:
        # Plain read first: the usual double click lands while the worker is writing, and needs no lock.
        active = _active_request(conn, source)
        if active is not None:
            return active
        # BEGIN IMMEDIATE takes the write lock, so two clicks cannot both find the queue empty.
        conn.execute("BEGIN IMMEDIATE")
        active = _active_request(conn, source)
        if active is not None:
            conn.rollback()
            return active
        request_id = db.enqueue_collect_request(conn, source)
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_BUSY:
            raise
        raise HTTPException(status_code=503, detail=BUSY_MESSAGE) from exc
    finally:
        conn.close()
    return CollectAccepted(request_id=request_id, status="queued", already_active=False)


@router.get("/collect/requests/{request_id}", response_model=CollectRequestOut)
def collect_request(conn: Conn, request_id: Annotated[int, Path(ge=1)]) -> CollectRequestOut:
    """State of one request: queued, running, done or failed. 404 when it does not exist."""
    row = conn.execute(
        """SELECT id, source, status, requested_at, started_at, finished_at, items_new, items_analyzed, error
           FROM collect_requests WHERE id = ?""",
        (request_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Cererea de colectare nu există.")
    return CollectRequestOut(
        id=row["id"],
        source=row["source"],
        status=row["status"],
        requested_at=iso_z(row["requested_at"]) or row["requested_at"],
        started_at=iso_z(row["started_at"]),
        finished_at=iso_z(row["finished_at"]),
        items_new=row["items_new"],
        items_analyzed=row["items_analyzed"],
        error=row["error"],
    )
