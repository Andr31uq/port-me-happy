"""Gold set evaluation: import the hand labels, run models on the gold mentions, measure accuracy and cost.

PRD §7 (accuracy thresholds), PRD §9 (gold set + model comparison), docs/ARHITECTURE.md §5 ("Gold set"), §7.4.
The CLI is scripts/gold_eval.py; `accuracy_report` is meant to be reused by the API (/quality).

1. `import_labels(conn, path)` - the CSV written by `gold.write_gold_csv`, filled in by hand (often re-saved
   by Excel on Windows: BOM or not, `,` / `;` / tab separator, UTF-8 / cp1250 / UTF-16, stray spaces, any
   letter case, blank rows, extra columns). Values are validated strictly against the vocabularies of the
   extraction schema (`db.models`) and of `gold.legend()`. All or nothing: one error and nothing is saved.

   Canonical stored form (one `gold_labels` row per field):
     relevant row     -> all six GOLD_FIELDS; is_relevant "1", brand/category lower case, driver upper case,
                         sentiment neg|neu|pos, migration "none" or "from>to" (a side may be "unknown").
     not relevant row -> only is_relevant = "0". Anything typed in the other five columns is ignored (the
                         line numbers are reported), because those fields are measured on relevant mentions only.

2. `run_models(conn, models, ...)` - for each model id (from the command line only, CLAUDE.md rule 8) and each
   gold mention: exactly the production request (`extract.build_request`: same prompt, schema, effort, batch
   format) through the production runner (budget check, usage logging, stop_reason checks, one retry, split),
   then the production code rules (`extract.apply_rules`). Predictions go ONLY to `eval_predictions`; nothing is
   written to `analyses` / `opinions` and `raw_mentions.analysis_status` is never touched. Every call is logged in
   `llm_usage` with purpose "eval", inside ANALYSIS_BUDGET_USD (`extract.ANALYSIS_PURPOSES`). A mention that
   fails gets no prediction (nothing is invented). Existing predictions for (mention, model, prompt_version)
   are skipped unless `rerun=True`.

3. `prediction_values(analysis, gold)` reduces a predicted analysis to the six gold fields (the main-opinion
   matching rule is documented there) and `accuracy_report(conn)` compares them with the labels.
"""

from __future__ import annotations

import codecs
import csv
import io
import logging
import re
import sqlite3
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from db import db
from db.models import BRANDS, CATEGORIES, DRIVERS, GOLD_FIELDS, MentionAnalysis, Opinion, sentiment_class
from settings import settings

from . import extract, prompt
from .gold import (
    MIGRATION_NONE,
    MIGRATION_SEP,
    MIGRATION_UNKNOWN_SIDE,
    RELEVANT_VALUES,
    SENTIMENT_CLASSES,
)

logger = logging.getLogger("analysis.gold_eval")

EVAL_PURPOSE = "eval"
assert EVAL_PURPOSE in extract.ANALYSIS_PURPOSES  # eval spend counts against ANALYSIS_BUDGET_USD

# PRD §7 "Acuratețe pe gold set". is_relevant and migration are reported without a threshold.
THRESHOLDS: dict[str, float] = {"brand": 0.90, "sentiment": 0.80, "category": 0.70, "driver": 0.70}
OPINION_FIELDS: tuple[str, ...] = tuple(f for f in GOLD_FIELDS if f != "is_relevant")
CONFUSION_FIELDS = ("driver", "sentiment")
NO_VALUE = ""  # stored prediction when the model gave no opinion / marked the mention not relevant
MISSING_LABEL = "<missing>"  # confusion-matrix column: no prediction at all for that mention
EMPTY_LABEL = "<none>"  # confusion-matrix column: prediction without a value for the field

DENOMINATORS = {
    "is_relevant": "all gold mentions",
    **{f: "gold mentions labeled relevant (is_relevant=1)" for f in OPINION_FIELDS},
}


# =============================================================================
# 1. Label import
# =============================================================================


@dataclass(frozen=True)
class LabelError:
    line: int  # physical line in the file where the row starts (header = 1); 0 = whole file
    column: str
    value: str
    message: str

    def __str__(self) -> str:
        where = f"line {self.line}" if self.line else "file"
        return f"{where}, column {self.column!r}, value {self.value!r}: {self.message}"


@dataclass
class LabeledRow:
    line: int
    mention_id: str
    labels: dict[str, str]
    labeler: str | None


@dataclass
class ImportReport:
    imported: int = 0
    skipped_unlabeled: int = 0  # rows with a mention_id and all six gold fields empty
    blank_rows: int = 0
    not_relevant: int = 0
    ignored_on_not_relevant: list[int] = field(default_factory=list)  # lines: fields typed on is_relevant=0 rows
    errors: list[LabelError] = field(default_factory=list)
    encoding: str = ""
    delimiter: str = ""

    @property
    def ok(self) -> bool:
        return not self.errors


def _decode(raw: bytes) -> tuple[str, str]:
    """Text and encoding name. UTF-16 and UTF-8 by BOM, else UTF-8, else cp1250 (Excel on Romanian Windows)."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(codecs.BOM_UTF8):
        return raw[len(codecs.BOM_UTF8) :].decode("utf-8"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("cp1250"), "cp1250"


def _detect_delimiter(text: str) -> str:
    """The separator used in the header line: `,` (our export), `;` (Excel, Romanian locale) or tab."""
    header = next((line for line in text.splitlines() if line.strip()), "")
    counts = {d: header.count(d) for d in (",", ";", "\t")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def parse_migration(value: str) -> str | None:
    """Canonical migration label, or None when the value is not in the vocabulary.
    'none' | 'from>to' with from/to in BRANDS or 'unknown' (not both unknown, not the same brand)."""
    v = re.sub(r"\s+", "", value).lower()
    if v == MIGRATION_NONE:
        return v
    parts = v.split(MIGRATION_SEP)
    if len(parts) != 2:
        return None
    sides = (*BRANDS, MIGRATION_UNKNOWN_SIDE)
    src, dst = parts
    if src not in sides or dst not in sides or src == dst:
        return None
    return f"{src}{MIGRATION_SEP}{dst}"


def normalize_label(field_name: str, value: str) -> str | None:
    """Canonical form of one label value, or None if it is not in the field's vocabulary."""
    v = value.strip()
    if field_name == "is_relevant":
        return v if v in RELEVANT_VALUES else None
    if field_name == "brand":
        return v.lower() if v.lower() in BRANDS else None
    if field_name == "category":
        return v.lower() if v.lower() in CATEGORIES else None
    if field_name == "sentiment":
        return v.lower() if v.lower() in SENTIMENT_CLASSES else None
    if field_name == "driver":
        return v.upper() if v.upper() in DRIVERS else None
    if field_name == "migration":
        return parse_migration(v)
    raise ValueError(f"not a gold field: {field_name}")


def allowed_values(field_name: str) -> str:
    vocab = {
        "is_relevant": RELEVANT_VALUES,
        "brand": BRANDS,
        "category": CATEGORIES,
        "sentiment": SENTIMENT_CLASSES,
        "driver": DRIVERS,
    }
    if field_name == "migration":
        return (
            f"{MIGRATION_NONE} or from{MIGRATION_SEP}to with from/to in "
            f"{' | '.join((*BRANDS, MIGRATION_UNKNOWN_SIDE))}"
        )
    return " | ".join(vocab[field_name])


def read_labels(path: Path) -> tuple[list[LabeledRow], ImportReport]:
    """Parse and validate the CSV (no database access). Rows with errors are reported, not returned."""
    report = ImportReport()
    try:
        text, report.encoding = _decode(Path(path).read_bytes())
    except (OSError, UnicodeDecodeError) as exc:
        report.errors.append(LabelError(0, "", "", f"cannot read the file as UTF-8, UTF-16 or cp1250: {exc}"))
        return [], report
    report.delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=report.delimiter)

    header_line = 1
    header: list[str] | None = None
    while header is None:
        start = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            report.errors.append(LabelError(0, "", "", "the file is empty"))
            return [], report
        if any(c.strip() for c in row):
            header, header_line = [c.strip().lstrip("﻿").strip().lower() for c in row], start
    missing = [c for c in ("mention_id", *GOLD_FIELDS) if c not in header]
    for col in missing:
        report.errors.append(LabelError(header_line, col, "", "required column missing from the header"))
    if missing:
        return [], report
    index = {name: header.index(name) for name in ("mention_id", *GOLD_FIELDS, "labeler") if name in header}

    rows: list[LabeledRow] = []
    seen: dict[str, int] = {}
    while True:
        line = reader.line_num + 1
        try:
            row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            report.errors.append(LabelError(line, "", "", f"malformed CSV: {exc}"))
            break

        def cell(name: str, row: list[str] = row) -> str:
            i = index.get(name)
            return row[i].strip() if i is not None and i < len(row) else ""

        if not any(c.strip() for c in row):
            report.blank_rows += 1
            continue
        mention = cell("mention_id").lower()
        raw = {f: cell(f) for f in GOLD_FIELDS}
        if not any(raw.values()):
            if mention:
                report.skipped_unlabeled += 1
            else:
                report.blank_rows += 1
            continue
        if not mention:
            report.errors.append(LabelError(line, "mention_id", "", "labeled row without a mention_id"))
            continue
        if mention in seen:
            report.errors.append(
                LabelError(line, "mention_id", mention, f"duplicate: already labeled on line {seen[mention]}")
            )
            continue
        seen[mention] = line

        row_errors: list[LabelError] = []
        relevant = normalize_label("is_relevant", raw["is_relevant"])
        if relevant is None:
            msg = "missing" if not raw["is_relevant"] else "unknown value"
            row_errors.append(
                LabelError(line, "is_relevant", raw["is_relevant"], f"{msg}; allowed: {allowed_values('is_relevant')}")
            )
        elif relevant == "0":
            if any(raw[f] for f in OPINION_FIELDS):
                report.ignored_on_not_relevant.append(line)
            labels = {"is_relevant": "0"}
        else:
            labels = {"is_relevant": "1"}
            for f in OPINION_FIELDS:
                if not raw[f]:
                    row_errors.append(
                        LabelError(line, f, "", "missing: a relevant row needs all six gold fields (partial label)")
                    )
                    continue
                value = normalize_label(f, raw[f])
                if value is None:
                    row_errors.append(LabelError(line, f, raw[f], f"unknown value; allowed: {allowed_values(f)}"))
                else:
                    labels[f] = value
        if row_errors:
            report.errors.extend(row_errors)
            continue
        if labels["is_relevant"] == "0":
            report.not_relevant += 1
        rows.append(LabeledRow(line, mention, labels, cell("labeler") or None))
    return rows, report


def import_labels(conn: sqlite3.Connection, path: Path) -> ImportReport:
    """Validate the whole file, check every mention_id against raw_mentions, then save all rows or none.
    Commits on success; rolls back if a write fails."""
    rows, report = read_labels(path)
    for r in rows:
        if conn.execute("SELECT 1 FROM raw_mentions WHERE id = ?", (r.mention_id,)).fetchone() is None:
            report.errors.append(LabelError(r.line, "mention_id", r.mention_id, "no such mention in raw_mentions"))
    if report.errors:
        report.errors.sort(key=lambda e: e.line)  # file order, whichever check found the error
        return report
    try:
        for r in rows:
            db.save_gold_labels(conn, r.mention_id, r.labels, labeler=r.labeler)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    report.imported = len(rows)
    return report


# =============================================================================
# 2. Matching a predicted analysis to the gold fields
# =============================================================================


def main_opinion(opinions: Sequence[Opinion], gold_brand: str | None, gold_category: str | None) -> Opinion | None:
    """The predicted opinion that stands for the mention's MAIN opinion (the one the gold row describes).

    1. the opinions about the gold brand; among them, those with the gold category if any;
       among those, the one with the largest |sentiment| (the first one on a tie);
    2. no opinion about the gold brand (or no gold brand): the first predicted opinion;
    3. no opinions: None.
    """
    if not opinions:
        return None
    same_brand = [o for o in opinions if gold_brand is not None and o.brand == gold_brand]
    if not same_brand:
        return opinions[0]
    same_category = [o for o in same_brand if o.category == gold_category] or same_brand
    return max(same_category, key=lambda o: abs(o.sentiment))  # max() keeps the first of equal keys


def migration_value(analysis: MentionAnalysis) -> str:
    mig = analysis.migration
    if mig.status == "none" or (mig.from_brand is None and mig.to_brand is None):
        return MIGRATION_NONE
    return f"{mig.from_brand or MIGRATION_UNKNOWN_SIDE}{MIGRATION_SEP}{mig.to_brand or MIGRATION_UNKNOWN_SIDE}"


def prediction_values(analysis: MentionAnalysis | None, gold: Mapping[str, str]) -> dict[str, str] | None:
    """Reduce one predicted analysis (after `extract.apply_rules`) to the six GOLD_FIELDS. Pure function.

    - `analysis` None (no valid answer for the mention) -> None: nothing is stored; the report counts every
      field of that mention as wrong (it stays in the denominators).
    - predicted not relevant -> is_relevant "0" and "" for the other five fields: as on the dashboard, a mention
      the model dropped contributes nothing, so against a relevant gold row all five fields are wrong.
    - relevant -> brand/category/driver of `main_opinion` (matched with the gold brand and category),
      sentiment as `sentiment_class` (neg < -0.3 <= neu <= 0.3 < pos, the gold scale), migration "none" or
      "from>to" ("unknown" for a side the model left null). No opinion left -> "" for the four opinion fields.
    """
    if analysis is None:
        return None
    if not analysis.is_relevant:
        return {"is_relevant": "0", **dict.fromkeys(OPINION_FIELDS, NO_VALUE)}
    values = {"is_relevant": "1", "migration": migration_value(analysis)}
    op = main_opinion(analysis.opinions, gold.get("brand"), gold.get("category"))
    if op is None:
        values.update(brand=NO_VALUE, category=NO_VALUE, sentiment=NO_VALUE, driver=NO_VALUE)
    else:
        values.update(brand=op.brand, category=op.category, sentiment=sentiment_class(op.sentiment), driver=op.driver)
    return {f: values[f] for f in GOLD_FIELDS}


# =============================================================================
# 3. Running the models
# =============================================================================


def gold_labels(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    labels: dict[str, dict[str, str]] = defaultdict(dict)
    for r in conn.execute("SELECT mention_id, field, value FROM gold_labels"):
        labels[r["mention_id"]][r["field"]] = r["value"]
    return dict(labels)


def gold_mentions(conn: sqlite3.Connection, limit: int | None = None) -> list[dict[str, Any]]:
    """The labeled mentions (first `limit` by id: a stable order, so a repeated --limit picks the same ones)."""
    rows = conn.execute(
        """SELECT id, source, parent_title, brand_hint, place_city, place_county, text
           FROM raw_mentions WHERE id IN (SELECT DISTINCT mention_id FROM gold_labels)
           ORDER BY id LIMIT ?""",
        (-1 if limit is None else limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def predicted_ids(conn: sqlite3.Connection, model: str, prompt_version: str) -> set[str]:
    rows = conn.execute(
        "SELECT DISTINCT mention_id FROM eval_predictions WHERE model = ? AND prompt_version = ?",
        (model, prompt_version),
    )
    return {r[0] for r in rows}


class _EvalRunner(extract._Runner):
    """The production runner, writing to `eval_predictions` only (never analyses/opinions/analysis_status)."""

    purpose = EVAL_PURPOSE

    def __init__(
        self, conn: sqlite3.Connection, client: Any, model: str, budget_usd: float, gold: dict[str, dict[str, str]]
    ) -> None:
        super().__init__(conn, client, model, budget_usd)
        self.gold = gold

    def save(
        self,
        refs: dict[str, dict[str, Any]],
        by_ref: dict[str, MentionAnalysis],
        share_in: int,
        share_out: int,
    ) -> dict[str, MentionAnalysis]:
        saved: dict[str, MentionAnalysis] = {}
        for ref, item in by_ref.items():
            mention = refs[ref]
            cleaned = extract.apply_rules(item, mention)
            values = prediction_values(cleaned.analysis, self.gold.get(mention["id"], {}))
            assert values is not None
            db.save_eval_predictions(
                self.conn, mention["id"], model=self.model, prompt_version=prompt.PROMPT_VERSION, values=values
            )
            self.report.done += 1
            self.report.opinions_saved += len(cleaned.analysis.opinions)
            self.report.opinions_dropped += cleaned.opinions_dropped
            saved[mention["id"]] = cleaned.analysis
        self.conn.commit()
        return saved

    def on_failed(self, pending: list[dict[str, Any]]) -> None:
        self.report.failed += len(pending)  # no prediction is stored: nothing is invented
        logger.warning("eval %s: mention %s has no prediction after retries", self.model, pending[0]["id"])


@dataclass
class EvalRun:
    model: str
    prompt_version: str
    gold_selected: int  # gold mentions considered (after --limit)
    already_predicted: int  # skipped: a prediction for (mention, model, prompt_version) exists
    report: extract.ExtractionReport


def parse_models(value: str | None) -> list[str]:
    """Comma-separated model ids from the command line, stripped and de-duplicated in order."""
    out: list[str] = []
    for part in (value or "").split(","):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


def check_prices(models: Sequence[str]) -> None:
    """Raise MissingSettingError before any paid call if a model has no configured price."""
    for model in models:
        settings.cost_usd(model, 0, 0)


async def run_models(
    conn: sqlite3.Connection,
    models: Sequence[str],
    *,
    client: Any | None = None,
    batch_size: int = 20,
    concurrency: int = 2,
    limit: int | None = None,
    rerun: bool = False,
    budget_usd: float | None = None,
) -> list[EvalRun]:
    """Run every model on the gold mentions, one model after the other. Stops cleanly at the budget."""
    if not models:
        raise ValueError("no model ids given")
    if batch_size < 1 or concurrency < 1:
        raise ValueError("batch_size and concurrency must be >= 1")
    check_prices(models)
    gold = gold_labels(conn)
    selected = gold_mentions(conn, limit)
    client = client or extract.make_client()
    budget = settings.analysis_budget_usd if budget_usd is None else budget_usd
    runs: list[EvalRun] = []
    for model in models:
        done = set() if rerun else predicted_ids(conn, model, prompt.PROMPT_VERSION)
        todo = [m for m in selected if m["id"] not in done]
        runner = _EvalRunner(conn, client, model, budget, gold)
        await extract.run_batches(runner, todo, batch_size=batch_size, concurrency=concurrency)
        runs.append(EvalRun(model, prompt.PROMPT_VERSION, len(selected), len(selected) - len(todo), runner.report))
    return runs


@dataclass
class ModelEstimate:
    model: str
    gold_selected: int
    already_predicted: int
    to_run: int
    text_chars: int
    cost: extract.CostEstimate


def estimate_models(
    conn: sqlite3.Connection,
    models: Sequence[str],
    *,
    batch_size: int = 20,
    limit: int | None = None,
    rerun: bool = False,
) -> list[ModelEstimate]:
    """What `run_models` would run and cost, per model (same formula as `analyze.py --estimate`). No API call."""
    selected = gold_mentions(conn, limit)
    out = []
    for model in models:
        done = set() if rerun else predicted_ids(conn, model, prompt.PROMPT_VERSION)
        todo = [m for m in selected if m["id"] not in done]
        chars = sum(len(m["text"]) + len(m.get("parent_title") or "") for m in todo)
        cost = extract.estimate_cost(model, len(todo), chars, batch_size)
        out.append(ModelEstimate(model, len(selected), len(selected) - len(todo), len(todo), chars, cost))
    return out


# =============================================================================
# 4. Accuracy report
# =============================================================================


def _eval_cost(conn: sqlite3.Connection, model: str) -> dict[str, Any]:
    row = conn.execute(
        """SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens), 0) AS input_tokens,
                  COALESCE(SUM(output_tokens), 0) AS output_tokens,
                  COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                  COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,
                  COALESCE(SUM(est_cost_usd), 0) AS usd
           FROM llm_usage WHERE purpose = ? AND model = ?""",
        (EVAL_PURPOSE, model),
    ).fetchone()
    predicted = conn.execute(
        "SELECT COUNT(*) FROM (SELECT DISTINCT mention_id, prompt_version FROM eval_predictions WHERE model = ?)",
        (model,),
    ).fetchone()[0]
    usd = float(row["usd"])
    return {
        "calls": int(row["calls"]),
        "input_tokens": int(row["input_tokens"]),
        "output_tokens": int(row["output_tokens"]),
        "cache_read_tokens": int(row["cache_read_tokens"]),
        "cache_write_tokens": int(row["cache_write_tokens"]),
        "usd": usd,
        "mentions_predicted": int(predicted),
        "per_1000_mentions_usd": (usd / predicted * 1000) if predicted else None,
    }


def _confusion(
    ids: Sequence[str], gold: Mapping[str, Mapping[str, str]], preds: Mapping[str, Mapping[str, str]], f: str
) -> dict[str, dict[str, int]]:
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for i in ids:
        if i not in preds:
            p = MISSING_LABEL
        else:
            p = preds[i].get(f) or EMPTY_LABEL
        matrix[gold[i][f]][p] += 1
    return {g: dict(row) for g, row in matrix.items()}


def _model_entry(
    conn: sqlite3.Connection,
    model: str,
    prompt_version: str | None,
    gold: Mapping[str, Mapping[str, str]],
    preds: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    all_ids = sorted(gold)
    relevant = [i for i in all_ids if gold[i].get("is_relevant") == "1"]
    fields: dict[str, dict[str, Any]] = {}
    for f in GOLD_FIELDS:
        ids = [i for i in (all_ids if f == "is_relevant" else relevant) if f in gold[i]]
        correct = sum(1 for i in ids if i in preds and preds[i].get(f) == gold[i][f])
        acc = correct / len(ids) if ids else None
        threshold = THRESHOLDS.get(f)
        fields[f] = {
            "n": len(ids),
            "correct": correct,
            "accuracy": acc,
            "threshold": threshold,
            "passes": None if threshold is None or acc is None else acc >= threshold,
            "denominator": DENOMINATORS[f],
        }
    with_pred = sum(1 for i in all_ids if i in preds)
    return {
        "model": model,
        "prompt_version": prompt_version,
        "with_prediction": with_pred,
        "without_prediction": len(all_ids) - with_pred,
        "fields": fields,
        "cost": _eval_cost(conn, model),
        "confusion": {
            f: _confusion([i for i in relevant if f in gold[i]], gold, preds, f) for f in CONFUSION_FIELDS
        },
    }


def accuracy_report(conn: sqlite3.Connection, prompt_version: str | None = None) -> dict[str, Any]:
    """Accuracy of every (model, prompt_version) in `eval_predictions` against `gold_labels`. Read-only.

    Per field: n, correct, accuracy (None when n = 0), the PRD §7 threshold and pass/fail.
    Denominators: `is_relevant` over all gold mentions; brand, category, sentiment, driver and migration over
    the gold mentions labeled relevant. A gold mention without a prediction stays in the denominators and
    counts as wrong. Exact comparison of canonical values (sentiment in the 3 gold classes).
    Cost per model: every llm_usage row with purpose "eval" for that model (retries and --rerun included;
    llm_usage has no prompt_version column, so the cost covers all prompt versions of the model); cost per
    1,000 mentions = that cost / (mention, prompt_version) pairs with a prediction.
    A model that was called (llm_usage) but never produced a prediction is listed with prompt_version None.
    """
    gold = gold_labels(conn)
    sql = "SELECT mention_id, model, prompt_version, field, value FROM eval_predictions"
    params: tuple[Any, ...] = ()
    if prompt_version is not None:
        sql += " WHERE prompt_version = ?"
        params = (prompt_version,)
    preds: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(lambda: defaultdict(dict))
    for r in conn.execute(sql, params):
        if r["mention_id"] in gold:
            preds[(r["model"], r["prompt_version"])][r["mention_id"]][r["field"]] = r["value"]
    keys = sorted(preds)
    called = [r[0] for r in conn.execute("SELECT DISTINCT model FROM llm_usage WHERE purpose = ? ORDER BY model", (EVAL_PURPOSE,))]
    with_preds = {m for m, _ in keys}
    entries = [_model_entry(conn, m, pv, gold, preds[(m, pv)]) for m, pv in keys]
    entries += [_model_entry(conn, m, None, gold, {}) for m in called if m not in with_preds]
    relevant = sum(1 for g in gold.values() if g.get("is_relevant") == "1")
    report = {
        "prompt_version": prompt_version,
        "gold": {"mentions": len(gold), "relevant": relevant, "not_relevant": len(gold) - relevant},
        "thresholds": dict(THRESHOLDS),
        "denominators": dict(DENOMINATORS),
        "models": entries,
    }
    report["recommendation"] = recommendation(report)
    return report


def _pct(value: float | None, ro: bool = False) -> str:
    text = "n/a" if value is None else f"{value * 100:.1f}%"
    return text.replace(".", ",") if ro else text


def _usd(value: float | None, ro: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{value:.4f} $".replace(".", ",") if ro else f"${value:.4f}"


def recommendation(report: Mapping[str, Any]) -> str:
    """One sentence computed from the numbers (no model name is hard-coded): the cheapest model, per 1,000
    mentions, that passes every PRD §7 threshold; otherwise the closest one and what it misses."""
    entries = list(report["models"])
    if not report["gold"]["mentions"]:
        return "Nu există etichete gold: importați setul etichetat cu --import-labels."
    if not entries:
        return "Nu există încă predicții pe setul gold: rulați --models."

    def label(e: Mapping[str, Any]) -> str:
        return e["model"] + (f" (prompt {e['prompt_version']})" if e["prompt_version"] else "")

    def detail(e: Mapping[str, Any]) -> str:
        names = {"brand": "brand", "sentiment": "sentiment", "category": "categorie", "driver": "driver"}
        return ", ".join(f"{names[f]} {_pct(e['fields'][f]['accuracy'], ro=True)}" for f in THRESHOLDS)

    def cost(e: Mapping[str, Any]) -> float:
        c = e["cost"]["per_1000_mentions_usd"]
        return float("inf") if c is None else c

    def cost_text(e: Mapping[str, Any]) -> str:
        return f"{_usd(e['cost']['per_1000_mentions_usd'], ro=True)} la 1.000 de mențiuni"

    passing = [e for e in entries if all(e["fields"][f]["passes"] for f in THRESHOLDS)]
    if passing:
        best = min(passing, key=lambda e: (cost(e), e["model"]))
        others = f", cel mai ieftin dintre cele {len(passing)} care trec" if len(passing) > 1 else ""
        sentence = f"Recomandare: {label(best)} trece toate pragurile PRD §7 ({detail(best)}) la {cost_text(best)}{others}."
    else:

        def closeness(e: Mapping[str, Any]) -> tuple[int, float]:
            passed = sum(1 for f in THRESHOLDS if e["fields"][f]["passes"])
            accs = [e["fields"][f]["accuracy"] or 0.0 for f in THRESHOLDS]
            return passed, sum(accs) / len(accs)

        best = max(entries, key=lambda e: (*closeness(e), -cost(e)))
        below = [f for f in THRESHOLDS if not best["fields"][f]["passes"]]
        sentence = (
            f"Niciun model nu trece toate pragurile PRD §7; cel mai aproape e {label(best)} "
            f"({detail(best)}; sub prag: {', '.join(below)}) la {cost_text(best)}."
        )
    missing = best["without_prediction"]
    if missing:
        sentence += f" Atenție: {missing} din {report['gold']['mentions']} mențiuni gold nu au predicție pentru acest model (numărate greșit)."
    return sentence


def _matrix_lines(matrix: Mapping[str, Mapping[str, int]], order: Sequence[str]) -> list[str]:
    rows = [g for g in order if g in matrix] + sorted(g for g in matrix if g not in order)
    cols_seen = {p for row in matrix.values() for p in row}
    cols = [c for c in order if c in cols_seen] + sorted(c for c in cols_seen if c not in order)
    if not rows:
        return ["    (no relevant gold mentions)"]
    width = max(len(c) for c in [*cols, *rows, "gold \\ predicted"]) + 2
    lines = ["    " + "gold \\ predicted".ljust(width) + "".join(c.rjust(width) for c in cols)]
    for g in rows:
        lines.append("    " + g.ljust(width) + "".join(str(matrix[g].get(c, 0)).rjust(width) for c in cols))
    return lines


def format_report(report: Mapping[str, Any]) -> str:
    """Console table for `accuracy_report`."""
    g = report["gold"]
    lines = [
        f"Gold set: {g['mentions']} mentions ({g['relevant']} relevant, {g['not_relevant']} not relevant)"
        + (f" · prompt {report['prompt_version']}" if report["prompt_version"] else ""),
        "Denominators: is_relevant = all gold mentions; the other fields = gold mentions labeled relevant. "
        "No prediction = wrong.",
        "brand and category are read from the predicted opinion that best matches the gold row, so extra "
        "opinions are not penalised (upper bound). Cost includes retries and --rerun (upper bound).",
    ]
    for e in report["models"]:
        lines.append("")
        lines.append(
            f"model {e['model']} · prompt {e['prompt_version'] or '-'} · with prediction "
            f"{e['with_prediction']}/{e['with_prediction'] + e['without_prediction']}"
        )
        lines.append(f"  {'field':<12} {'n':>5} {'correct':>8} {'accuracy':>9} {'threshold':>10}  status")
        for f, s in e["fields"].items():
            status = "" if s["passes"] is None else ("PASS" if s["passes"] else "FAIL")
            thr = "-" if s["threshold"] is None else _pct(s["threshold"])
            lines.append(f"  {f:<12} {s['n']:>5} {s['correct']:>8} {_pct(s['accuracy']):>9} {thr:>10}  {status}")
        c = e["cost"]
        lines.append(
            f"  cost (llm_usage, purpose=eval): {_usd(c['usd'])} over {c['calls']} calls "
            f"(in {c['input_tokens']:,} · out {c['output_tokens']:,} · cache read {c['cache_read_tokens']:,} · "
            f"cache write {c['cache_write_tokens']:,}) -> {_usd(c['per_1000_mentions_usd'])} per 1,000 mentions"
        )
        for f in CONFUSION_FIELDS:
            order = list(DRIVERS if f == "driver" else SENTIMENT_CLASSES) + [EMPTY_LABEL, MISSING_LABEL]
            lines.append(f"  confusion {f} (rows = gold, columns = predicted):")
            lines.extend(_matrix_lines(e["confusion"][f], order))
    lines.append("")
    lines.append(report["recommendation"])
    return "\n".join(lines)
