"""Claude extraction of pending candidate mentions -> `analyses` + `opinions` (docs/ARHITECTURE.md §7).

Flow per batch (default 20 mentions):
  budget check -> call Claude (structured output, BatchAnalysis schema) -> log usage (always, also for
  unusable responses) -> check stop_reason -> validate with Pydantic -> per-mention code rules
  (evidence must be an exact fragment, non-Romanian = not relevant, migration consistency, county)
  -> save_analysis.
Invalid output: one retry of the same batch; still invalid: split the batch in half and repeat;
a single mention that is still invalid is marked 'failed'. Mentions the model left out of an otherwise
valid answer go through the same retry/split path. API errors never mark mentions as failed: they stay
'pending'. Results are never invented: nothing is saved for a mention without a validated analysis.

Why `messages.create(output_config=...)` and not `messages.parse()`: `parse()` validates inside the SDK
and raises before returning, so an invalid or truncated (`max_tokens`) answer would lose
`response.usage` and its cost could not be logged. We send the exact same request `parse()` builds
(SDK `transform_schema` on the contract model `BatchAnalysis`) and validate with the same model ourselves.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import math
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import anthropic
from pydantic import ValidationError

from db import db
from db.models import BatchAnalysis, MentionAnalysis, Migration
from settings import settings

from . import prompt
from .geo import location_in_text, resolve_county

logger = logging.getLogger("analysis.extract")

PURPOSE = "extract"
# llm_usage purposes counted against ANALYSIS_BUDGET_USD (chat and alert summaries have CHAT_BUDGET_USD).
ANALYSIS_PURPOSES = ("extract", "eval")
EFFORT = "low"
MAX_TOKENS_CAP = 20_000  # non-streaming requests above ~21k max_tokens are refused by the SDK
OUTPUT_TOKENS_PER_MENTION = 700  # headroom for max_tokens (JSON + low-effort thinking)
MAX_CONSECUTIVE_TRANSIENT_ERRORS = 3
_DEFAULT_HINT = re.compile(r"default: [^,}]*(?:, )?")

# Estimation constants (used by --estimate and by the in-flight budget reservation). Deliberately pessimistic.
CHARS_PER_TOKEN = 3.0  # Romanian with diacritics tokenizes worse than English (~4 chars/token)
PER_MENTION_OVERHEAD_TOKENS = 40  # JSON keys, id, source, brand_hint, place_city
SCHEMA_OVERHEAD_TOKENS = 1_500  # structured-output schema added by the API (not measured yet)
EST_OUTPUT_TOKENS_PER_MENTION = 400  # ~250 JSON + thinking at effort=low; to be measured on the first live run
RETRY_CONTINGENCY = 0.10


class InvalidOutput(Exception):
    """The response cannot be used (refusal, truncation, invalid JSON/schema)."""


class BudgetExhausted(Exception):
    pass


class FatalAPIError(Exception):
    """A request the API rejects (400/401/403/404...): retrying or splitting will not help."""


# --- request building --------------------------------------------------------


def output_schema() -> dict[str, Any]:
    """JSON schema sent as `output_config.format`: the SDK transform of `BatchAnalysis` (what `parse()` sends),
    with every property made required so the model states each field instead of falling back to the
    model defaults (a default like emotion='neutral' would look like an analysis that never happened)."""
    schema = copy.deepcopy(anthropic.transform_schema(BatchAnalysis))

    def require_all(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and isinstance(node.get("properties"), dict):
                node["required"] = list(node["properties"].keys())
            if isinstance(node.get("description"), str):  # drop "{default: ...}" hints added by the SDK
                desc = _DEFAULT_HINT.sub("", node["description"]).replace("{, ", "{").replace("{}", "").strip()
                if desc:
                    node["description"] = desc
                else:
                    del node["description"]
            for value in node.values():
                require_all(value)
        elif isinstance(node, list):
            for value in node:
                require_all(value)

    require_all(schema)
    return schema


def max_tokens_for(batch_size: int) -> int:
    return min(MAX_TOKENS_CAP, 2_000 + OUTPUT_TOKENS_PER_MENTION * batch_size)


def build_request(model: str, payloads: list[dict[str, Any]]) -> dict[str, Any]:
    """Keyword arguments for `client.messages.create`. No temperature, no tool_choice, no thinking budget,
    no assistant prefill (all rejected on Sonnet 5.5). Thinking is left at the model default (adaptive)."""
    return {
        "model": model,
        "max_tokens": max_tokens_for(len(payloads)),
        "system": [{"type": "text", "text": prompt.system_prompt(), "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": prompt.user_message(payloads)}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": output_schema()}},
    }


# --- estimation --------------------------------------------------------------


def estimate_tokens(text_chars: int) -> int:
    return math.ceil(text_chars / CHARS_PER_TOKEN)


def system_prompt_tokens() -> int:
    return estimate_tokens(len(prompt.system_prompt())) + SCHEMA_OVERHEAD_TOKENS


def estimate_batch_cost(model: str, mention_chars: int, n_mentions: int, *, cache_hit: bool) -> float:
    """Pessimistic cost of one call: system prefix (cache write or read) + mentions + outputs."""
    prefix = system_prompt_tokens()
    variable = estimate_tokens(mention_chars) + PER_MENTION_OVERHEAD_TOKENS * n_mentions
    return settings.cost_usd(
        model,
        input_tokens=variable,
        output_tokens=EST_OUTPUT_TOKENS_PER_MENTION * n_mentions,
        cache_read_tokens=prefix if cache_hit else 0,
        cache_write_tokens=0 if cache_hit else prefix,
    )


@dataclass
class Estimate:
    model: str
    pending: int
    batches: int
    text_chars: int
    system_tokens: int
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int
    cost_usd: float
    spent_usd: float
    budget_usd: float

    @property
    def remaining_usd(self) -> float:
        return self.budget_usd - self.spent_usd


def pending_stats(conn: sqlite3.Connection, limit: int | None = None) -> tuple[int, int]:
    """(number of pending candidates, total characters of text + parent_title) - optionally the first `limit`."""
    sql = """SELECT COUNT(*), COALESCE(SUM(LENGTH(text) + COALESCE(LENGTH(parent_title), 0)), 0) FROM (
               SELECT text, parent_title FROM raw_mentions
               WHERE is_candidate = 1 AND analysis_status = 'pending'
               ORDER BY created_at, id LIMIT ?)"""
    n, chars = conn.execute(sql, (-1 if limit is None else limit,)).fetchone()
    return int(n), int(chars)


@dataclass
class CostEstimate:
    batches: int
    system_tokens: int
    input_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    output_tokens: int
    cost_usd: float


def estimate_cost(model: str, n_mentions: int, text_chars: int, batch_size: int) -> CostEstimate:
    """Pessimistic cost of analyzing `n_mentions` mentions totalling `text_chars` characters. No API call.

    tokens(text) = chars / 3.0; + 40 tokens per mention for the JSON envelope; output = 400 tokens per
    mention; the system prefix (prompt + ~1,500 schema tokens) is written to the cache once (warm-up call)
    and read from it by the other batches; +10% for retries. Shared by `estimate` and the gold evaluation.
    """
    batches = math.ceil(n_mentions / batch_size) if n_mentions else 0
    sys_tokens = system_prompt_tokens()
    # run_extraction makes one warm-up call before fanning out, so normally only that call writes the cache;
    # with a single batch per wave (concurrency 1) the 5-minute TTL keeps it warm between calls as well.
    writes = 1 if batches else 0
    reads = batches - writes
    input_tokens = estimate_tokens(text_chars) + PER_MENTION_OVERHEAD_TOKENS * n_mentions
    output_tokens = EST_OUTPUT_TOKENS_PER_MENTION * n_mentions
    cost = 0.0
    if n_mentions:
        cost = settings.cost_usd(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=reads * sys_tokens,
            cache_write_tokens=writes * sys_tokens,
        ) * (1 + RETRY_CONTINGENCY)
    return CostEstimate(
        batches=batches, system_tokens=sys_tokens, input_tokens=input_tokens,
        cache_write_tokens=writes * sys_tokens, cache_read_tokens=reads * sys_tokens,
        output_tokens=output_tokens, cost_usd=cost,
    )  # fmt: skip


def estimate(
    conn: sqlite3.Connection, *, model: str, batch_size: int, concurrency: int, limit: int | None = None
) -> Estimate:
    """Cost estimate for analyzing the pending candidates (see `estimate_cost`). No API call.
    `concurrency` is kept for the signature only."""
    n, chars = pending_stats(conn, limit)
    c = estimate_cost(model, n, chars, batch_size)
    return Estimate(
        model=model, pending=n, batches=c.batches, text_chars=chars, system_tokens=c.system_tokens,
        input_tokens=c.input_tokens, cache_write_tokens=c.cache_write_tokens, cache_read_tokens=c.cache_read_tokens,
        output_tokens=c.output_tokens, cost_usd=c.cost_usd, spent_usd=db.llm_spend_usd(conn, ANALYSIS_PURPOSES),
        budget_usd=settings.analysis_budget_usd,
    )  # fmt: skip


# --- response handling -------------------------------------------------------


def _usage_counts(response: Any) -> tuple[int, int, int, int]:
    """(input, output, cache_read, cache_write). `input_tokens` excludes cached tokens."""
    usage = getattr(response, "usage", None)

    def get(name: str) -> int:
        return int(getattr(usage, name, 0) or 0)

    return (
        get("input_tokens"),
        get("output_tokens"),
        get("cache_read_input_tokens"),
        get("cache_creation_input_tokens"),
    )


def response_text(response: Any) -> str:
    """The text of a structured-output response after the `stop_reason` checks, or InvalidOutput.
    Shared with analysis/ask.py. Call only after the usage was logged."""
    stop = getattr(response, "stop_reason", None)
    if stop == "refusal":
        details = getattr(response, "stop_details", None)
        raise InvalidOutput(f"refusal ({getattr(details, 'category', None)})")
    if stop == "max_tokens":
        raise InvalidOutput("truncated at max_tokens")
    if stop not in ("end_turn", "stop_sequence"):
        raise InvalidOutput(f"unexpected stop_reason {stop!r}")
    text = "".join(b.text for b in getattr(response, "content", []) if getattr(b, "type", None) == "text")
    if not text.strip():
        raise InvalidOutput("no text block in response")
    return text


def parse_response(response: Any) -> BatchAnalysis:
    """Validated batch output, or InvalidOutput. Call only after the usage was logged."""
    text = response_text(response)
    try:
        return BatchAnalysis.model_validate_json(text)
    except ValidationError as exc:
        raise InvalidOutput(f"schema validation failed: {exc.error_count()} error(s)") from exc


@dataclass
class Cleaned:
    analysis: MentionAnalysis
    opinions_dropped: int
    location_dropped: bool


def _evidence_ok(evidence: str, text_norm: str) -> bool:
    ev = db.normalize_text(evidence).strip(" \"'„”“«»`.,;:!?…")
    return len(ev) >= 3 and ev in text_norm


def apply_rules(analysis: MentionAnalysis, mention: dict[str, Any]) -> Cleaned:
    """Code-side rules from §7.3 on one model analysis. Never adds information, only removes it."""
    text = mention["text"]
    text_norm = db.normalize_text(text)
    updates: dict[str, Any] = {"id": mention["id"]}

    language = analysis.language.strip().lower()
    is_ro = language == "ro" or language.startswith("ro-") or language.startswith("ro_")
    is_relevant = analysis.is_relevant and is_ro
    updates["is_relevant"] = is_relevant

    # Not relevant -> no opinions (rule, not an evidence failure); relevant -> keep only verified evidence.
    opinions = [o for o in analysis.opinions if _evidence_ok(o.evidence, text_norm)] if is_relevant else []
    dropped = len(analysis.opinions) - len(opinions) if is_relevant else 0
    updates["opinions"] = opinions

    mig = analysis.migration
    if mig.status == "none" or (mig.from_brand is None and mig.to_brand is None):
        updates["migration"] = Migration()

    location = analysis.location_mentioned
    location_dropped = False
    if location is not None and (not location.strip() or not location_in_text(location, text)):
        updates["location_mentioned"] = None
        location_dropped = True

    return Cleaned(analysis.model_copy(update=updates), dropped, location_dropped)


# --- run ---------------------------------------------------------------------


@dataclass
class ExtractionReport:
    model: str
    selected: int = 0
    done: int = 0
    failed: int = 0
    calls: int = 0
    invalid_responses: int = 0
    cost_usd: float = 0.0
    opinions_saved: int = 0
    opinions_dropped: int = 0
    locations_dropped: int = 0
    with_county: int = 0
    stopped: str | None = None  # None | "budget" | "fatal: ..." | "transient: ..."
    errors: list[str] = field(default_factory=list)
    indexed: int | None = None  # vectors written by the search-index upkeep after run_pending (None: not run / failed)

    @property
    def still_pending(self) -> int:
        return self.selected - self.done - self.failed


def fetch_pending(conn: sqlite3.Connection, limit: int | None = None) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id, source, parent_title, brand_hint, place_city, place_county, text
           FROM raw_mentions
           WHERE is_candidate = 1 AND analysis_status = 'pending'
           ORDER BY created_at, id LIMIT ?""",
        (-1 if limit is None else limit,),
    ).fetchall()
    return [dict(r) for r in rows]


class _Runner:
    """Budget check -> one logged call -> validation -> retry/split. `save` and `on_failed` decide where the
    results go: the extraction writes `analyses`/`opinions`; the gold evaluation (analysis/gold_eval.py)
    overrides both to write only `eval_predictions`, with `purpose = "eval"`."""

    purpose = PURPOSE

    def __init__(self, conn: sqlite3.Connection, client: Any, model: str, budget_usd: float) -> None:
        self.conn = conn
        self.client = client
        self.model = model
        self.budget_usd = budget_usd
        self.report = ExtractionReport(model=model)
        self.reserved_usd = 0.0
        self.cache_warm = False
        self.consecutive_transient = 0

    # one API call, logged ------------------------------------------------------
    async def call(self, batch: Sequence[dict[str, Any]]) -> dict[str, MentionAnalysis]:
        if self.report.stopped:
            raise _Stopped()
        chars = sum(len(m["text"]) + len(m.get("parent_title") or "") for m in batch)
        reserve = estimate_batch_cost(self.model, chars, len(batch), cache_hit=self.cache_warm)
        spent = db.llm_spend_usd(self.conn, ANALYSIS_PURPOSES)
        if spent + self.reserved_usd + reserve > self.budget_usd:
            self.report.stopped = "budget"
            logger.warning(
                "budget stop: spent %.4f + in flight %.4f + next %.4f > ANALYSIS_BUDGET_USD %.2f",
                spent, self.reserved_usd, reserve, self.budget_usd,
            )  # fmt: skip
            raise BudgetExhausted()

        refs = {f"m{i + 1}": m for i, m in enumerate(batch)}
        payloads = [prompt.mention_payload(ref, m) for ref, m in refs.items()]
        self.reserved_usd += reserve
        try:
            response = await self.client.messages.create(**build_request(self.model, payloads))
        except anthropic.APIStatusError as exc:
            status = getattr(exc, "status_code", None)
            msg = f"HTTP {status}: {getattr(exc, 'message', exc)}"
            if status == 429 or (status is not None and status >= 500):
                raise _Transient(msg) from exc
            self.report.stopped = f"fatal: {msg}"
            raise FatalAPIError(msg) from exc
        except anthropic.APIConnectionError as exc:
            raise _Transient(f"connection: {exc}") from exc
        finally:
            self.reserved_usd -= reserve

        self.report.calls += 1
        self.consecutive_transient = 0
        tokens_in, tokens_out, cache_read, cache_write = _usage_counts(response)
        cost = db.log_llm_usage(
            self.conn, model=self.model, purpose=self.purpose, input_tokens=tokens_in, output_tokens=tokens_out,
            cache_read_tokens=cache_read, cache_write_tokens=cache_write,
        )  # fmt: skip
        self.report.cost_usd += cost
        self.cache_warm = True
        logger.info(
            "call: %d mentions, in=%d out=%d cache_read=%d cache_write=%d cost=$%.4f stop=%s",
            len(batch), tokens_in, tokens_out, cache_read, cache_write, cost, getattr(response, "stop_reason", None),
        )  # fmt: skip

        parsed = parse_response(response)  # may raise InvalidOutput (usage already logged)
        by_ref: dict[str, MentionAnalysis] = {}
        seen: set[str] = set()
        for item in parsed.analyses:
            if item.id in seen:
                by_ref.pop(item.id, None)  # duplicated id: trust neither copy
                continue
            seen.add(item.id)
            if item.id in refs:
                by_ref[item.id] = item
        share_in = (tokens_in + cache_read + cache_write) // max(1, len(batch))
        share_out = tokens_out // max(1, len(batch))
        return self.save(refs, by_ref, share_in, share_out)

    def save(
        self,
        refs: dict[str, dict[str, Any]],
        by_ref: dict[str, MentionAnalysis],
        share_in: int,
        share_out: int,
    ) -> dict[str, MentionAnalysis]:
        """Apply the code rules and store the validated analyses; returns them keyed by mention id."""
        saved: dict[str, MentionAnalysis] = {}
        for ref, item in by_ref.items():
            mention = refs[ref]
            cleaned = apply_rules(item, mention)
            county = resolve_county(mention.get("place_county"), cleaned.analysis.location_mentioned, mention["text"])
            db.save_analysis(
                self.conn, cleaned.analysis, model=self.model, prompt_version=prompt.PROMPT_VERSION,
                county=county, input_tokens=share_in, output_tokens=share_out,
            )  # fmt: skip
            self.report.done += 1
            self.report.opinions_saved += len(cleaned.analysis.opinions)
            self.report.opinions_dropped += cleaned.opinions_dropped
            self.report.locations_dropped += int(cleaned.location_dropped)
            self.report.with_county += int(county is not None)
            saved[mention["id"]] = cleaned.analysis
        self.conn.commit()
        return saved

    # retry / split ----------------------------------------------------------------
    async def process(self, batch: list[dict[str, Any]]) -> None:
        pending = list(batch)
        for _attempt in range(2):
            try:
                saved = await self.call(pending)
            except InvalidOutput as exc:
                self.report.invalid_responses += 1
                logger.warning("invalid output for %d mentions: %s", len(pending), exc)
                continue
            pending = [m for m in pending if m["id"] not in saved]
            if not pending:
                return
            self.report.invalid_responses += 1
            logger.warning("model omitted %d of the mentions; retrying them", len(pending))
        if len(pending) > 1:
            half = len(pending) // 2
            await self.process(pending[:half])
            await self.process(pending[half:])
            return
        self.on_failed(pending)

    def on_failed(self, pending: list[dict[str, Any]]) -> None:
        """A single mention still invalid after retries and splits."""
        db.mark_analysis_failed(self.conn, [m["id"] for m in pending])
        self.conn.commit()
        self.report.failed += len(pending)
        logger.warning("mention %s marked failed after retries", pending[0]["id"])

    async def process_top(self, batch: list[dict[str, Any]], sem: asyncio.Semaphore) -> None:
        async with sem:
            if self.report.stopped:
                return
            try:
                await self.process(batch)
            except (BudgetExhausted, _Stopped):
                return
            except FatalAPIError as exc:
                self.report.errors.append(str(exc))
            except _Transient as exc:
                self.consecutive_transient += 1
                self.report.errors.append(str(exc))
                logger.warning("API error, %d mentions stay pending: %s", len(batch), exc)
                if self.consecutive_transient >= MAX_CONSECUTIVE_TRANSIENT_ERRORS and not self.report.stopped:
                    self.report.stopped = f"transient: {self.consecutive_transient} consecutive API errors"


class _Transient(Exception):
    """429 / 5xx / connection error that survived the SDK's own retries (exponential backoff)."""


class _Stopped(Exception):
    """The run was already stopped (budget, fatal or repeated API errors); leave the rest pending."""


def make_client() -> anthropic.AsyncAnthropic:
    """Async client; the SDK retries 408/409/429/5xx and connection errors with exponential backoff.

    The base URL is passed explicitly: without it the SDK reads ANTHROPIC_BASE_URL from the environment,
    and a managed shell can export that for its own tools (docs/RISKS.md R-46)."""
    return anthropic.AsyncAnthropic(
        api_key=settings.require("anthropic_api_key"), base_url=settings.claude_api_base_url, max_retries=4
    )


async def run_extraction(
    conn: sqlite3.Connection,
    *,
    client: Any | None = None,
    model: str | None = None,
    batch_size: int = 20,
    limit: int | None = None,
    concurrency: int = 5,
    budget_usd: float | None = None,
) -> ExtractionReport:
    """Analyze up to `limit` pending candidates. Stops cleanly at the budget; returns a report."""
    if batch_size < 1 or concurrency < 1:
        raise ValueError("batch_size and concurrency must be >= 1")
    model = model or settings.require("extract_model")
    settings.cost_usd(model, 0, 0)  # fail before any paid call if a price for this model is missing
    client = client or make_client()
    runner = _Runner(conn, client, model, settings.analysis_budget_usd if budget_usd is None else budget_usd)
    return await run_batches(runner, fetch_pending(conn, limit), batch_size=batch_size, concurrency=concurrency)


async def run_batches(
    runner: _Runner, mentions: list[dict[str, Any]], *, batch_size: int, concurrency: int
) -> ExtractionReport:
    """Split `mentions` into batches and process them with at most `concurrency` calls in flight."""
    runner.report.selected = len(mentions)
    batches = [mentions[i : i + batch_size] for i in range(0, len(mentions), batch_size)]
    if not batches:
        return runner.report
    sem = asyncio.Semaphore(concurrency)
    if concurrency > 1 and len(batches) > 1:
        # Warm the prompt cache with one call before fanning out, so the parallel calls read it.
        await runner.process_top(batches[0], sem)
        batches = batches[1:]
    await asyncio.gather(*(runner.process_top(b, sem) for b in batches))
    return runner.report


def run_pending(*, update_index: bool = True, **kwargs: Any) -> ExtractionReport:
    """Synchronous entry point for the worker / scripts: opens the DB, runs, closes. When mentions were analysed
    (and `update_index`), the semantic-search index is updated incrementally (`rag.update_index`, never
    raises), so the new mentions are searchable by „Întreabă datele"."""
    conn = db.connect()
    try:
        report = asyncio.run(run_extraction(conn, **kwargs))
    finally:
        conn.close()
    if update_index and report.done:
        try:
            from . import rag

            index = rag.update_index()
            report.indexed = index.embedded if index is not None else None
        except Exception as exc:  # noqa: BLE001 - the analysis is saved; the index catches up at the next run
            logger.warning("search index not updated: %s: %s", type(exc).__name__, settings.redact(exc))
    return report
