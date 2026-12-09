"""FastAPI entry point: `uvicorn api.main:app --port 8000` (run from /backend).

Lane 3 adds routers under `api/routes/` and includes them here. Every route lives under `/api`.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db import db
from settings import settings

logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.demo_mode:
        db.init_db()  # the snapshot used in DEMO_MODE is read-only and already has the schema
    logger.info("api started (demo_mode=%s)", settings.demo_mode)
    yield


app = FastAPI(title="Port Me Happy! API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        # Lane 3 development server, next to the Docker stack
        "http://localhost:3100",
        "http://127.0.0.1:3100",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

router = APIRouter(prefix="/api")


class Health(BaseModel):
    status: str
    demo_mode: bool
    mentions: int
    analyzed: int


@router.get("/health", response_model=Health)
def health() -> Health:
    conn = db.connect(read_only=True)
    try:
        mentions = conn.execute("SELECT COUNT(*) FROM raw_mentions").fetchone()[0]
        analyzed = conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
    finally:
        conn.close()
    return Health(status="ok", demo_mode=settings.demo_mode, mentions=mentions, analyzed=analyzed)


from .routes import (  # noqa: E402
    alerts,
    ask,
    collect,
    geo,
    market,
    matrix,
    mentions,
    migrations,
    overview,
    quality,
    retention,
)

for _module in (
    overview, matrix, market, mentions, collect, retention, migrations, geo, alerts, quality, ask,
):  # fmt: skip
    router.include_router(_module.router)

app.include_router(router)
