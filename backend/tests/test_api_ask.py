"""API tests for POST /ask. The model is never called: `analysis.ask.ask` is replaced."""

from __future__ import annotations

import pytest

from analysis import ask as engine

from .test_api_routes import api_db, client  # noqa: F401 - pytest fixtures

ANSWER = {
    "question": "[TEST] câte mențiuni?",
    "answer": "[TEST] 3 mențiuni.",
    "sql": "SELECT brand, COUNT(*) AS n FROM v_opinions GROUP BY brand LIMIT 500",
    "columns": ["brand", "n"],
    "rows": [["orange", 3], ["digi", None]],
    "chart": "bar",
    "quotes": [{"mention_id": "m1", "text": "[TEST]", "url": None, "source": "youtube", "created_at": None}],
    "cached": False,
    "model": "test",
    "created_at": "2026-12-09T10:00:00Z",
}


def test_ask_returns_the_engine_answer(client, monkeypatch):  # noqa: F811
    asked = []

    def fake(question):
        asked.append(question)
        return engine.AskResponse.model_validate(ANSWER)

    monkeypatch.setattr(engine, "ask", fake)
    response = client.post("/api/ask", json={"question": "[TEST] câte mențiuni?"})
    assert response.status_code == 200
    assert response.json() == ANSWER
    assert asked == ["[TEST] câte mențiuni?"]


@pytest.mark.parametrize(
    "error, status, detail",
    [
        (engine.AskInvalidQuestion("goală"), 422, {"code": "invalid_question", "message": "goală", "reason": None}),
        (engine.AskRejected("nu pot"), 422, {"code": "rejected", "message": "nu pot", "reason": None}),
        (
            engine.AskUnavailable("fără internet", "network_error"),
            503,
            {"code": "unavailable", "message": "fără internet", "reason": "network_error"},
        ),
    ],
)
def test_ask_errors(client, monkeypatch, error, status, detail):  # noqa: F811
    def fail(_):
        raise error

    monkeypatch.setattr(engine, "ask", fail)
    response = client.post("/api/ask", json={"question": "x"})
    assert (response.status_code, response.json()) == (status, {"detail": detail})


def test_ask_needs_a_question(client):  # noqa: F811
    assert client.post("/api/ask", json={}).status_code == 422
