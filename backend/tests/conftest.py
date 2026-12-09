import sqlite3
from pathlib import Path

import pytest

from db import db


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """An empty database with the contract schema, in a folder with a space (like the real repo path)."""
    path = tmp_path / "dir with space" / "voc.db"
    db.init_db(path)
    return path


@pytest.fixture
def conn(db_path: Path):
    connection = db.connect(db_path)
    yield connection
    connection.close()


@pytest.fixture
def ro_conn(db_path: Path):
    connection = db.connect(db_path, read_only=True)
    yield connection
    connection.close()


def make_raw(external_id: str = "c1", **overrides) -> dict:
    """A minimal, valid `raw_mentions` row for tests (synthetic text, never shown on a screen)."""
    row = {
        "id": db.mention_id("youtube", external_id),
        "source": "youtube",
        "external_id": external_id,
        "text": "test mention about a telecom operator",
        "created_at": "2026-12-01T10:00:00Z",
        "collected_at": "2026-12-09T12:00:00Z",
        "is_candidate": 1,
        "likes": 1,
        "raw_json": '{"author": "someone"}',
        "author_hash": "abc",
    }
    row.update(overrides)
    return row


def table_columns(connection: sqlite3.Connection, name: str) -> set[str]:
    return {r["name"] for r in connection.execute(f"PRAGMA table_info({name})")}
