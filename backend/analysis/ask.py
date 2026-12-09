"""„Întreabă datele": text-to-SQL over the views `v_mentions` and `v_opinions` (docs/ARHITECTURE.md §9).

PUBLIC CONTRACT — used by the API route `POST /ask` (Lane 3). The names, fields and exception types
below are fixed by the orchestrator; the implementation behind `ask()` may change, the surface may not.

    from analysis.ask import ask, AskResponse, AskInvalidQuestion, AskRejected, AskUnavailable

    try:
        response = ask(question)            # blocking; call it from a sync route (threadpool)
    except AskInvalidQuestion as exc:        # 422: empty or too long question
        ...
    except AskRejected as exc:               # 422: no safe single SELECT could be produced for the question
        ...
    except AskUnavailable as exc:            # 503: no live answer possible and nothing in ask_cache
        ...                                  # exc.reason: demo_mode | no_api_key | budget_exhausted | network_error

Every exception carries `message` (Romanian, safe to show in the UI: no SQL, no keys, no stack trace)
and `code` (stable, English, for the client).

Behaviour (ARHITECTURE §9):
- Online: Claude (`settings.chat_model`) writes ONE `SELECT` over `v_mentions` / `v_opinions`; it is
  validated (single statement, SELECT only, only the two views, `LIMIT` <= MAX_ROWS), run on a read-only
  connection, then Claude phrases the answer in Romanian with up to 3 quotes and a chart type. The answer
  is stored in `ask_cache` (key: `db.normalize_text(question)`) and overwrites an older one.
- `DEMO_MODE=true`, a network error, a missing key or `CHAT_BUDGET_USD` reached: the saved answer is
  returned with `cached=True`; if the question is not in `ask_cache`, `AskUnavailable` is raised.
- Every Claude call is logged in `llm_usage` with `purpose='chat'`.
- `ask()` opens and closes its own connections: read-only for the generated SQL, read-write only for
  `ask_cache` and `llm_usage` (the tables the API process is allowed to write).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

MAX_QUESTION_CHARS = 500
MAX_ROWS = 500
MAX_QUOTES = 3
ALLOWED_VIEWS = ("v_mentions", "v_opinions")
PURPOSE = "chat"

ChartType = Literal["bar", "line", "table", "map"]
UnavailableReason = Literal["demo_mode", "no_api_key", "budget_exhausted", "network_error"]


class AskQuote(BaseModel):
    """A real mention quoted as evidence. `mention_id` / `url` let a snapshot export match it to its source."""

    mention_id: str
    text: str
    url: str | None = None
    source: str | None = None
    created_at: str | None = Field(default=None, description="ISO 8601 UTC")


class AskResponse(BaseModel):
    """What `POST /ask` returns and what is stored (as JSON) in `ask_cache.response_json`."""

    question: str
    answer: str = Field(description="Romanian, with figures taken from `rows`")
    sql: str = Field(description="the single validated SELECT that was run")
    columns: list[str]
    rows: list[list[Any]] = Field(description=f"at most {MAX_ROWS} rows of JSON scalars, in `columns` order")
    chart: ChartType
    quotes: list[AskQuote] = Field(description=f"at most {MAX_QUOTES}")
    cached: bool = Field(default=False, description="true = served from ask_cache (offline / budget reached)")
    model: str | None = None
    created_at: str = Field(description="ISO 8601 UTC, when the answer was computed")


class AskError(Exception):
    """Base class. `message` is Romanian and safe to show; `code` is a stable English identifier."""

    code = "ask_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AskInvalidQuestion(AskError):
    """The question is empty or longer than MAX_QUESTION_CHARS. Nothing was sent to the model."""

    code = "invalid_question"


class AskRejected(AskError):
    """No safe query could be produced: the generated SQL failed validation or execution, even after one retry."""

    code = "rejected"


class AskUnavailable(AskError):
    """A live answer is not possible right now and the question is not in `ask_cache`."""

    code = "unavailable"

    def __init__(self, message: str, reason: UnavailableReason) -> None:
        super().__init__(message)
        self.reason: UnavailableReason = reason


def ask(question: str) -> AskResponse:
    """Answer one question in Romanian from the analysed data. See the module docstring for the contract."""
    raise NotImplementedError("analysis.ask.ask(): contract only; the implementation is in progress (task 3.1)")
