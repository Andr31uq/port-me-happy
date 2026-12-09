"""Shared Apify actor runner (docs/ARHITECTURE.md §3-§4, RISKS R-01, R-02, R-30).

Every Apify run of every collector (Reddit, Trustpilot, later Google Maps, Facebook, Instagram) goes
through `ApifyRunner.run`, which enforces in one place:

* `max_items` is mandatory (refused before any network call) and applied three times: in the actor
  input (the actor's own limit fields, built by `ActorSpec.build_input`), as platform run options
  (`max_items` and `max_total_charge_usd`) and while reading the dataset;
* `personalData: false` in every input, and a scrub of author/profile fields from each item before it
  leaves this module (the author id travels separately, only to be hashed by the runner);
* the estimated cost of every run (also of failed ones) is accumulated in `cost_usd`;
* a stop before any run that could push the total above `APIFY_BUDGET_USD`;
* one retry on the fallback actor when the main one fails (zero results is not a failure);
* complete dataset pagination (not only the first 1,000 rows);
* a wait timeout; the token is only sent in the `Authorization` header by `apify-client` and is
  redacted from every message logged here.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from collectors.base import CollectorUnavailable
from db.models import RawMention
from settings import MissingSettingError, settings

logger = logging.getLogger("collectors.apify")

PAGE_SIZE = 1000
DEFAULT_WAIT_SECONDS = 900

# Keys never kept, at any depth (matched case-insensitively against the key name): author and profile
# data (CLAUDE.md rule 4) plus bulky markup/media that the analysis never uses.
_SCRUB_KEY = re.compile(
    r"author|user|avatar|profile|flair|bio$|reviewer|consumer|displayname|fullname|nickname|"
    r"picture|photo|image|thumbnail|preview|media|gallery|video|html|mcp|aianalysis|"
    r"(^|_)name$|creator|poster|submitter|owner|sender|replyto|modnote|moderator|distinguished|"
    r"(created|approved|removed|edited|banned|reported|posted|written|sent)by$|^by$",
    re.IGNORECASE,
)
# Keys that look like author data but are plain content or business fields.
_SCRUB_KEEP = frozenset({"reviewurl", "reviewid"})


class ApifyError(RuntimeError):
    """An Apify run failed (also raised when the main and the fallback actor both fail)."""


class BudgetExceeded(ApifyError):
    """The next run could exceed `APIFY_BUDGET_USD`; nothing was started."""


@dataclass(frozen=True)
class ActorSpec:
    """How to run and read one actor."""

    actor: str
    build_input: Callable[[int], dict[str, Any]]  # max_items -> actor input (without personalData)
    start_fee_usd: float
    unit_prices_usd: tuple[float, ...]  # one price per kind of result item; the highest bounds the cost
    private_fields: Callable[[dict[str, Any]], dict[str, Any]] = lambda item: {}
    price_of: Callable[[dict[str, Any]], float] | None = None  # price of one item, default: the highest

    @property
    def max_unit_price(self) -> float:
        return max(self.unit_prices_usd)

    def max_run_cost(self, max_items: int) -> float:
        return self.start_fee_usd + max_items * self.max_unit_price

    def estimate(self, items: list[dict[str, Any]]) -> float:
        price = self.price_of or (lambda _item: self.max_unit_price)
        return self.start_fee_usd + sum(price(item) for item in items)


@dataclass
class ScrubbedItem:
    """A dataset item without author data, plus the few private values the mapper needs."""

    data: dict[str, Any]
    private: dict[str, Any] = field(default_factory=dict)


def scrub(value: Any) -> Any:
    """Copy of `value` without author/profile/media keys, at any depth."""
    if isinstance(value, dict):
        return {
            k: scrub(v)
            for k, v in value.items()
            if str(k).lower() in _SCRUB_KEEP or not _SCRUB_KEY.search(str(k))
        }
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def db_spend_usd() -> float:
    """Total estimated collection cost already logged in the live database (0 if there is none)."""
    from db import db

    path = Path(settings.db_path)
    if not path.exists():
        return 0.0
    conn = db.connect(path, read_only=True)
    try:
        return db.collection_spend_usd(conn)
    finally:
        conn.close()


class ApifyRunner:
    """Runs actors through an `apify_client.ApifyClient`-shaped object (injectable for tests)."""

    def __init__(
        self,
        client: Any,
        *,
        budget_usd: float,
        spent_usd: Callable[[], float] = db_spend_usd,
        wait_seconds: int = DEFAULT_WAIT_SECONDS,
        page_size: int = PAGE_SIZE,
        secrets: tuple[str, ...] = (),
    ) -> None:
        self.client = client
        self.budget_usd = budget_usd
        self._spent_usd = spent_usd
        self.wait_seconds = wait_seconds
        self.page_size = page_size
        self._secrets = tuple(s for s in secrets if s)
        self.cost_usd = 0.0  # estimated cost of the runs made by this runner (this collection)

    # -- helpers --
    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def _check_budget(self, spec: ActorSpec, max_items: int) -> None:
        spent_before = float(self._spent_usd())
        worst = spec.max_run_cost(max_items)
        if spent_before + self.cost_usd + worst > self.budget_usd + 1e-9:
            raise BudgetExceeded(
                f"Apify budget would be exceeded, run not started: spent ${spent_before + self.cost_usd:.4f}, "
                f"max cost of this run ${worst:.4f} ({spec.actor}, max_items={max_items}), "
                f"cap ${self.budget_usd:.2f}"
            )

    # -- one actor --
    def _run_once(self, spec: ActorSpec, max_items: int) -> list[ScrubbedItem]:
        self._check_budget(spec, max_items)
        run_input = {**spec.build_input(max_items), "personalData": False}
        max_charge = Decimal(str(round(spec.max_run_cost(max_items), 6)))
        run = None
        try:
            run = self.client.actor(spec.actor).call(
                run_input=run_input,
                max_items=max_items,
                max_total_charge_usd=max_charge,
                run_timeout=timedelta(seconds=self.wait_seconds),
                wait_duration=timedelta(seconds=self.wait_seconds),
                logger=None,
            )
        except Exception as exc:
            # We cannot tell whether the run started: count at least the start fee.
            self.cost_usd += spec.start_fee_usd
            raise ApifyError(f"{spec.actor}: run call failed: {self._redact(f'{type(exc).__name__}: {exc}')}") from exc

        status = _get(run, "status")
        if run is None or status != "SUCCEEDED":
            self.cost_usd += self._real_cost(run) or spec.start_fee_usd
            self._abort(run)
            raise ApifyError(f"{spec.actor}: run ended with status {status!r}")

        try:
            raw_items = self._read_dataset(_get(run, "default_dataset_id", "defaultDatasetId"), max_items)
        except Exception as exc:
            self.cost_usd += self._real_cost(run) or spec.start_fee_usd
            raise ApifyError(f"{spec.actor}: reading the dataset failed: {self._redact(f'{type(exc).__name__}: {exc}')}") from exc

        # The platform's figure can still be growing when the run returns (first live probe: $0.0242 read
        # here, $0.0295 a minute later, exactly the estimate), so the higher of the two is logged.
        real, estimated = self._real_cost(run), spec.estimate(raw_items)
        cost = max(real, estimated)
        self.cost_usd += cost
        logger.info(
            "[apify] %s: %d items, cost $%.4f (%s; platform reported $%.4f, estimate $%.4f)",
            spec.actor, len(raw_items), cost, "real" if real >= estimated else "estimated", real, estimated,
        )
        return [ScrubbedItem(data=scrub(item), private=spec.private_fields(item)) for item in raw_items]

    def _real_cost(self, run: Any) -> float:
        """Cost reported by the platform for this run (`usageTotalUsd`), 0 when absent."""
        value = _get(run, "usage_total_usd", "usageTotalUsd")
        return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0

    def _abort(self, run: Any) -> None:
        run_id = _get(run, "id")
        if run is None or not run_id or _get(run, "status") in ("FAILED", "ABORTED", "TIMED-OUT"):
            return
        try:  # a run that outlived our wait would keep costing money
            self.client.run(run_id).abort()
        except Exception as exc:
            logger.warning("[apify] could not abort run %s: %s", run_id, self._redact(str(exc)))

    def _read_dataset(self, dataset_id: Any, max_items: int) -> list[dict[str, Any]]:
        if not dataset_id:
            raise ApifyError("the run has no default dataset")
        dataset = self.client.dataset(dataset_id)
        items: list[dict[str, Any]] = []
        offset = 0
        while len(items) < max_items:
            page = dataset.list_items(offset=offset, limit=min(self.page_size, max_items - len(items)))
            batch = list(getattr(page, "items", None) or [])
            if not batch:
                break
            items.extend(batch[: max_items - len(items)])
            offset += len(batch)
            total = getattr(page, "total", None)
            if isinstance(total, int) and offset >= total:
                break
        return items

    # -- main + fallback --
    def run(self, primary: ActorSpec, fallback: ActorSpec | None, max_items: int) -> tuple[ActorSpec, list[ScrubbedItem]]:
        """Run `primary`; if it fails, run `fallback` once. Returns the spec that produced the items."""
        if not isinstance(max_items, int) or isinstance(max_items, bool) or max_items < 1:
            raise ValueError("max_items must be a positive integer for every Apify run")
        try:
            return primary, self._run_once(primary, max_items)
        except BudgetExceeded:
            raise
        except ApifyError as exc:
            if fallback is None:
                raise
            logger.warning("[apify] %s failed (%s); trying fallback %s", primary.actor, exc, fallback.actor)
        return fallback, self._run_once(fallback, max_items)


def _get(obj: Any, *names: str) -> Any:
    """Attribute or key `names[0]`, `names[1]`... of an apify-client model or a plain dict."""
    if obj is None:
        return None
    for name in names:
        value = obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)
        if value is not None:
            return value
    return None


class ApifyCollector:
    """Base of the Apify-based collectors. Subclasses provide `plan` and `map_item`.

    `plan(since, max_items)` -> list of (primary spec, fallback spec or None, items cap), one actor run each.
    `map_item(spec, item, since, context)` -> `RawMention` or `None` (skipped).
    """

    source = ""

    def __init__(self, config: dict[str, Any], runner: ApifyRunner) -> None:
        self.config = config
        self.runner = runner
        self.logger = logging.getLogger(f"collectors.{self.source}")
        self.max_items_cap = int(config.get("max_items_cap", 500))

    @property
    def est_cost_usd(self) -> float:
        return round(self.runner.cost_usd, 6)

    def plan(self, since: datetime, max_items: int) -> list[tuple[ActorSpec, ActorSpec | None, int, Any]]:
        raise NotImplementedError

    def map_item(self, spec: ActorSpec, item: ScrubbedItem, since: datetime, context: Any) -> RawMention | None:
        raise NotImplementedError

    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]:
        max_items = max(1, min(int(limit), self.max_items_cap))
        self.runner.cost_usd = 0.0
        produced = 0
        failures: list[ApifyError] = []
        runs = 0
        for primary, fallback, cap, context in self.plan(since, max_items):
            runs += 1
            if produced >= limit:
                return
            try:
                spec, items = self.runner.run(primary, fallback, cap)
            except BudgetExceeded:
                raise
            except ApifyError as exc:  # one failed run (e.g. one company page) must not stop the others
                failures.append(exc)
                self.logger.warning("[%s] run failed, continuing with the next one: %s", self.source, exc)
                continue
            skipped = 0
            for item in items:
                try:
                    mention = self.map_item(spec, item, since, context)
                except Exception as exc:  # one odd item must not lose the rest (the cost is already recorded)
                    self.logger.warning("[%s] could not map one item: %s: %s", self.source, type(exc).__name__, exc)
                    mention = None
                if mention is None:
                    skipped += 1
                    continue
                yield mention
                produced += 1
                if produced >= limit:
                    return
            self.logger.info("[%s] %s: %d items read, %d skipped", self.source, spec.actor, len(items), skipped)
        if failures and len(failures) == runs:  # nothing worked: the runner marks the source failed
            raise failures[0]


def make_runner(config: dict[str, Any], client: Any | None = None, spent_usd: Callable[[], float] | None = None) -> ApifyRunner:
    """Runner from `settings` (token required). `client` and `spent_usd` are injected in tests."""
    try:
        token = settings.require("apify_token")
    except MissingSettingError as exc:
        raise CollectorUnavailable(str(exc)) from exc
    if client is None:
        from apify_client import ApifyClient  # lazy: only real runs need it

        client = ApifyClient(token)
    return ApifyRunner(
        client,
        budget_usd=settings.apify_budget_usd,
        spent_usd=spent_usd or db_spend_usd,
        wait_seconds=int(config.get("wait_seconds", DEFAULT_WAIT_SECONDS)),
        secrets=(token,),
    )


# --- small helpers shared by the mappers -------------------------------------


def parse_time(value: Any) -> datetime | None:
    """ISO string (or epoch seconds) -> aware UTC datetime; None when unparseable."""
    from datetime import timezone

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def as_int(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
