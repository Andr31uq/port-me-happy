"""Gold set: export a sample to label, import the labels, compare models on it (docs/ARHITECTURE.md §5, §7.4).

    python scripts/gold_eval.py --export-sample 150                      # -> data/gold/gold_sample.csv (+ legend)
    python scripts/gold_eval.py --import-labels data/gold/gold_sample.csv  # labeled CSV -> gold_labels (all or nothing)
    python scripts/gold_eval.py --models MODEL_A,MODEL_B --estimate      # cost per model, no API call
    python scripts/gold_eval.py --models MODEL_A,MODEL_B --limit 5       # first live test, then the report
    python scripts/gold_eval.py --report [--json out.json]               # accuracy, cost, confusion matrices

Model ids come only from --models (the ids are in CLAUDE.md, "Comenzi"). Evaluation calls are logged in
llm_usage with purpose "eval" and count against ANALYSIS_BUDGET_USD; predictions go to eval_predictions only.
"""

import _bootstrap  # noqa: F401

import argparse
import asyncio
import json
import sys
from pathlib import Path

from analysis import extract, gold, gold_eval, prompt
from collectors import base as collectors_base
from db import db
from settings import MissingSettingError, settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sample = parser.add_argument_group("export a sample to label")
    sample.add_argument("--export-sample", type=int, metavar="N", help="write a stratified sample of N mentions to label")
    sample.add_argument("--out", type=Path, help="output CSV for --export-sample (default: data/gold/gold_sample.csv)")
    sample.add_argument("--seed", type=int, default=20261210, help="random seed for the sample")

    labels = parser.add_argument_group("import labels")
    labels.add_argument("--import-labels", type=Path, metavar="CSV",
                        help="labeled CSV (BOM or not; ',' ';' or tab; UTF-8, UTF-16 or cp1250) -> gold_labels")

    run = parser.add_argument_group("run models on the gold set")
    run.add_argument("--models", help="comma-separated model ids (the only place model ids come from)")
    run.add_argument("--limit", type=int, metavar="N", help="only the first N gold mentions (by id)")
    run.add_argument("--batch-size", type=int, default=20, help="mentions per Claude call (production default: 20)")
    run.add_argument("--concurrency", type=int, default=2, help="parallel Claude calls (default: 2)")
    run.add_argument("--estimate", action="store_true", help="print mentions and estimated cost per model; no API call")
    run.add_argument("--rerun", action="store_true",
                     help="redo mentions that already have a prediction for (model, prompt version)")

    rep = parser.add_argument_group("report (also printed after --models)")
    rep.add_argument("--report", action="store_true", help="print accuracy per model and field, cost, confusion matrices")
    rep.add_argument("--prompt-version", help="report only this prompt version (default: every version, separately)")
    rep.add_argument("--json", type=Path, metavar="PATH", help="also write the report as JSON")
    return parser


def export_sample(args: argparse.Namespace) -> int:
    if args.export_sample < 1:
        print("--export-sample must be >= 1", file=sys.stderr)
        return 2
    out: Path = args.out or settings.data_dir / "gold" / "gold_sample.csv"
    if out.exists():
        print(f"{out} already exists; it may hold labels. Choose another --out or move it first.", file=sys.stderr)
        return 1
    if not settings.db_path.exists():
        print(f"No database at {settings.db_path}", file=sys.stderr)
        return 1
    conn = db.connect(settings.db_path, read_only=True)
    try:
        # the CSV is committed, so texts from a paused source stay out of it (docs/RISKS.md R-43)
        paused = collectors_base.paused_sources()
        rows = gold.sample_gold(conn, args.export_sample, args.seed, exclude_sources=paused)
    finally:
        conn.close()
    if paused:
        print(f"left out (paused in sources.yaml): {', '.join(paused)}")
    if not rows:
        print("No candidate mentions in the database yet; nothing to export.")
        return 0
    gold.write_gold_csv(rows, out)
    legend_path = out.with_name(out.stem + "_legend.txt")
    legend_path.write_text(gold.legend() + "\n", encoding="utf-8")
    strata: dict[str, int] = {}
    for r in rows:
        key = f"{r['source']}|{r['brand_detected']}"
        strata[key] = strata.get(key, 0) + 1
    print(f"wrote {len(rows)} mentions (asked {args.export_sample}) to {out}")
    print(f"allowed values: {legend_path}")
    for key in sorted(strata):
        print(f"  {key}: {strata[key]}")
    return 0


def import_labels(args: argparse.Namespace) -> int:
    path: Path = args.import_labels
    if not path.is_file():
        print(f"No such file: {path}", file=sys.stderr)
        return 1
    if not settings.db_path.exists():
        print(f"No database at {settings.db_path}", file=sys.stderr)
        return 1
    db.init_db(settings.db_path)
    conn = db.connect(settings.db_path)
    try:
        report = gold_eval.import_labels(conn, path)
    finally:
        conn.close()
    delim = {"\t": "tab"}.get(report.delimiter, report.delimiter)
    print(f"{path}: encoding {report.encoding or '?'}, separator {delim or '?'}")
    if report.errors:
        print(f"NOT IMPORTED: {len(report.errors)} error(s); nothing was saved (all or nothing).", file=sys.stderr)
        for err in report.errors:
            print(f"  {err}", file=sys.stderr)
        return 1
    print(f"imported {report.imported} (of which not relevant: {report.not_relevant}) · "
          f"skipped unlabeled {report.skipped_unlabeled} · blank rows {report.blank_rows} · errors 0")
    if report.ignored_on_not_relevant:
        lines = ", ".join(map(str, report.ignored_on_not_relevant[:20]))
        print(f"note: is_relevant=0 rows keep only that label; other fields ignored on line(s) {lines}")
    return 0


def print_estimate(conn, models: list[str], args: argparse.Namespace) -> int:
    try:
        estimates = gold_eval.estimate_models(conn, models, batch_size=args.batch_size, limit=args.limit, rerun=args.rerun)
    except MissingSettingError as exc:
        print(f"Cannot estimate: {exc}", file=sys.stderr)
        return 1
    spent = db.llm_spend_usd(conn, extract.ANALYSIS_PURPOSES)
    budget = settings.analysis_budget_usd
    total = sum(e.cost.cost_usd for e in estimates)
    print("ESTIMATE ONLY - no API call was made; real costs are logged in llm_usage (purpose=eval) after each call.")
    print(f"  prompt {prompt.PROMPT_VERSION} · same request, batching and cost formula as analyze.py --estimate")
    for e in estimates:
        print(f"  model {e.model}: gold mentions {e.gold_selected} · already predicted (skipped) {e.already_predicted} · "
              f"to run {e.to_run} · batches of {args.batch_size}: {e.cost.batches}")
        if e.to_run:
            print(f"    ~{e.cost.input_tokens:,} input tokens ({e.text_chars:,} characters) · system prompt + schema "
                  f"~{e.cost.system_tokens:,} tokens (cache write {e.cost.cache_write_tokens:,}, read "
                  f"{e.cost.cache_read_tokens:,}) · output ~{e.cost.output_tokens:,} · "
                  f"+{extract.RETRY_CONTINGENCY:.0%} for retries")
        print(f"    estimated cost: ${e.cost.cost_usd:.4f}")
    remaining = budget - spent
    print(f"  total estimated: ${total:.4f}")
    print(f"  ANALYSIS_BUDGET_USD: ${budget:.2f}   already spent (extract+eval): ${spent:.2f}   remaining: ${remaining:.2f}")
    print("  -> the estimate EXCEEDS the remaining budget; the run would stop at the budget." if total > remaining
          else "  -> fits in the remaining budget.")
    return 0


def print_report(conn, args: argparse.Namespace) -> None:
    report = gold_eval.accuracy_report(conn, args.prompt_version)
    print(gold_eval.format_report(report))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"report written to {args.json}")


def run_models(args: argparse.Namespace) -> int:
    models = gold_eval.parse_models(args.models)
    if not models:
        print("--models needs at least one model id (comma-separated)", file=sys.stderr)
        return 2
    if not settings.db_path.exists():
        print(f"No database at {settings.db_path}", file=sys.stderr)
        return 1
    if args.estimate:
        conn = db.connect(settings.db_path, read_only=True)
        try:
            if not gold_eval.gold_labels(conn):
                print("No gold labels yet: import them first with --import-labels.", file=sys.stderr)
                return 1
            return print_estimate(conn, models, args)
        finally:
            conn.close()

    missing = settings.missing("anthropic_api_key")
    if missing:
        print(f"Cannot evaluate: {', '.join(missing)} is not set (see .env.example). "
              "Use --estimate to see the cost without calling the API.", file=sys.stderr)
        return 1
    db.init_db(settings.db_path)
    conn = db.connect(settings.db_path)
    try:
        if not gold_eval.gold_labels(conn):
            print("No gold labels yet: import them first with --import-labels.", file=sys.stderr)
            return 1
        try:
            runs = asyncio.run(gold_eval.run_models(
                conn, models, batch_size=args.batch_size, concurrency=args.concurrency, limit=args.limit,
                rerun=args.rerun,
            ))
        except MissingSettingError as exc:
            print(f"Cannot evaluate: {exc}", file=sys.stderr)
            return 1
        fatal = False
        for run in runs:
            r = run.report
            print(f"model {run.model} · prompt {run.prompt_version} · gold mentions {run.gold_selected} · "
                  f"already predicted (skipped) {run.already_predicted}")
            print(f"  ran {r.selected} · predicted {r.done} · failed (no prediction) {r.failed} · "
                  f"not reached {r.still_pending} · calls {r.calls} · invalid responses {r.invalid_responses} · "
                  f"cost ${r.cost_usd:.4f}")
            if r.stopped:
                print(settings.redact(f"  STOPPED: {r.stopped}") + f" ({r.still_pending} mentions left for this model; rerun to resume)")
                fatal = fatal or r.stopped.startswith("fatal")
            for err in r.errors[:10]:
                print(settings.redact(f"  error: {err}"), file=sys.stderr)
        print()
        print_report(conn, args)
        return 1 if fatal else 0
    finally:
        conn.close()


def report_only(args: argparse.Namespace) -> int:
    if not settings.db_path.exists():
        print(f"No database at {settings.db_path}", file=sys.stderr)
        return 1
    conn = db.connect(settings.db_path, read_only=True)
    try:
        print_report(conn, args)
    finally:
        conn.close()
    return 0


def main() -> int:
    args = build_parser().parse_args()
    if args.batch_size < 1 or args.concurrency < 1 or (args.limit is not None and args.limit < 1):
        print("--batch-size, --concurrency and --limit must be >= 1", file=sys.stderr)
        return 2
    if args.export_sample is not None:
        return export_sample(args)
    if args.import_labels is not None:
        return import_labels(args)
    if args.models is not None:
        return run_models(args)
    if args.report or args.json:
        return report_only(args)
    print("give --export-sample N, --import-labels CSV, --models a,b or --report", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
