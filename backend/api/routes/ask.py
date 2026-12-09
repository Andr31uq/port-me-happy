"""POST /api/ask - "Întreabă datele" (ARHITECTURE §9). The work is done by `analysis.ask`."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from analysis import ask as engine
from analysis.ask import AskError, AskResponse, AskUnavailable

router = APIRouter()


class AskRequest(BaseModel):
    question: str  # the length is checked by analysis.ask, which explains it in Romanian


class AskProblem(BaseModel):
    code: str  # invalid_question | rejected | unavailable
    message: str  # Romanian, safe to show
    reason: str | None  # why it is unavailable: demo_mode | no_api_key | budget_exhausted | network_error


class AskFailure(BaseModel):
    detail: AskProblem


@router.post("/ask", response_model=AskResponse, responses={503: {"model": AskFailure}})
def ask(body: AskRequest) -> AskResponse:
    """Answer one question in Romanian from the analysed data. Blocking (two model calls), so a sync route.

    422 with `detail = {code, message, reason}` when the question is empty, too long or cannot become a
    safe query; 503 when no live answer is possible and the question has no saved answer.
    """
    try:
        return engine.ask(body.question)
    except AskError as exc:
        unavailable = isinstance(exc, AskUnavailable)
        problem = AskProblem(code=exc.code, message=exc.message, reason=exc.reason if unavailable else None)
        raise HTTPException(status_code=503 if unavailable else 422, detail=problem.model_dump()) from exc
