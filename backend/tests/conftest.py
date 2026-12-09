import sqlite3
from pathlib import Path

import pytest

from db import db
from settings import settings

SECRET_SETTINGS = ("anthropic_api_key", "apify_token", "youtube_api_key", "brand24_api_key", "author_hash_salt")


@pytest.fixture(autouse=True)
def _no_machine_secrets(monkeypatch):
    """Tests never see the keys of the machine they run on.

    Under `docker compose run`, `env_file: .env` puts the real keys into the environment. Without this, a
    result could depend on which keys happen to be set, and a test that forgets to fake a client could make
    a paid call. A test that needs a key sets a fake one itself (`monkeypatch.setattr(settings, ...)`).
    """
    for name in SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, None)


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
