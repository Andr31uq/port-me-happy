"""FastAPI entry point: `uvicorn api.main:app --port 8000` (run from /backend).

Lane 3 adds routers under `api/routes/` and includes them here. Every route lives under `/api`.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db import db
from settings import settings

logger = logging.getLogger("api")


def _warm_search() -> None:
    """Load the embedding model before the first chat question needs it.

    Measured on the home PC: a cold load took over a minute on a busy machine, and the first content
    question came back late and without quotes. Any failure only means the first question loads it.
    """
    started = time.monotonic()
    try:
        from analysis import rag

        rag.search("semnal slab", k=1)
        logger.info("semantic search warmed in %.1fs", time.monotonic() - started)
    except Exception as exc:  # noqa: BLE001 - the chat works without it
        logger.info("semantic search not warmed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.demo_mode:
        db.init_db()  # the snapshot used in DEMO_MODE is read-only and already has the schema
        if "pytest" not in sys.modules:  # DEMO_MODE answers from ask_cache and never searches
            threading.Thread(target=_warm_search, name="rag-warmup", daemon=True).start()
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
