"""Run the Claude extraction on pending candidate mentions.

    python scripts/analyze.py --pending --batch-size 20
    python scripts/analyze.py --pending --limit 5 --concurrency 1     # first live test
    python scripts/analyze.py --pending --estimate                    # cost estimate only, no API calls

The model comes from EXTRACT_MODEL, prices from PRICE_*_PER_MTOK_*, the cap from ANALYSIS_BUDGET_USD.
"""

import _bootstrap  # noqa: F401

import argparse
import sys

from analysis import extract
from db import db
from settings import MissingSettingError, settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pending", action="store_true", required=True, help="analyze candidates with status 'pending'")
    parser.add_argument("--batch-size", type=int, default=20, help="mentions per Claude call")
    parser.add_argument("--limit", type=int, help="stop after this many mentions")
    parser.add_argument("--concurrency", type=int, default=5, help="parallel Claude calls")
    parser.add_argument("--estimate", action="store_true", help="print the estimated cost against ANALYSIS_BUDGET_USD and exit")
    parser.add_argument("--no-index", action="store_true",
                        help="do not update the semantic-search index afterwards (scripts/build_index.py does it later)")
    return parser


def print_estimate(args: argparse.Namespace) -> int:
    missing = settings.missing("extract_model")
    if missing:
        print(f"Cannot estimate: {', '.join(missing)} is not set (see .env.example).", file=sys.stderr)
        return 1
    model = settings.extract_model
    assert model is not None
    if not settings.db_path.exists():
        print(f"No database yet at {settings.db_path}: 0 pending candidates, estimated cost $0.00.")
        return 0
    conn = db.connect(settings.db_path, read_only=True)
    try:
        est = extract.estimate(
            conn, model=model, batch_size=args.batch_size, concurrency=args.concurrency, limit=args.limit
        )
    except MissingSettingError as exc:
        print(f"Cannot estimate: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    print("ESTIMATE ONLY - no API call was made; real costs are logged in llm_usage after each call.")
    print(f"  model: {est.model}   pending candidates: {est.pending}   batches of {args.batch_size}: {est.batches}")
    if est.pending:
        print(f"  text: {est.text_chars:,} characters -> ~{est.input_tokens:,} input tokens "
              f"({extract.CHARS_PER_TOKEN} chars/token + {extract.PER_MENTION_OVERHEAD_TOKENS} tokens/mention envelope)")
        print(f"  system prompt + schema: ~{est.system_tokens:,} tokens per call; "
              f"cache writes ~{est.cache_write_tokens:,}, cache reads ~{est.cache_read_tokens:,} "
              f"(one warm-up call writes the cache, the other calls read it within the 5-minute TTL)")
        print(f"  output: ~{est.output_tokens:,} tokens ({extract.EST_OUTPUT_TOKENS_PER_MENTION}/mention, "
              f"assumption until measured live)")
        print(f"  + {extract.RETRY_CONTINGENCY:.0%} for retries")
    print(f"  estimated cost: ${est.cost_usd:.2f}")
    print(f"  ANALYSIS_BUDGET_USD: ${est.budget_usd:.2f}   already spent (extract+eval): ${est.spent_usd:.2f}   "
          f"remaining: ${est.remaining_usd:.2f}")
    if est.cost_usd > est.remaining_usd:
        print("  -> the estimate EXCEEDS the remaining budget; the run would stop at the budget.")
    else:
        print(f"  -> fits in the remaining budget ({est.cost_usd / est.remaining_usd:.1%} of it)." if est.remaining_usd > 0
              else "  -> no budget left.")
    return 0


def main() -> int:
    args = build_parser().parse_args()
    if args.batch_size < 1 or args.concurrency < 1 or (args.limit is not None and args.limit < 1):
        print("--batch-size, --concurrency and --limit must be >= 1", file=sys.stderr)
        return 2
    if args.estimate:
        return print_estimate(args)

    missing = settings.missing("anthropic_api_key", "extract_model")
    if missing:
        print(f"Cannot analyze: {', '.join(missing)} is not set (see .env.example). "
              "Use --estimate to see the cost without calling the API.", file=sys.stderr)
        return 1

    db.init_db()
    try:
        report = extract.run_pending(batch_size=args.batch_size, limit=args.limit, concurrency=args.concurrency,
                                     update_index=not args.no_index)
    except MissingSettingError as exc:
        print(f"Cannot analyze: {exc}", file=sys.stderr)
        return 1

    print(f"model {report.model} · prompt {extract.prompt.PROMPT_VERSION}")
    print(f"selected {report.selected} · done {report.done} · failed {report.failed} · "
          f"still pending {report.still_pending}")
    print(f"calls {report.calls} · invalid responses {report.invalid_responses} · cost ${report.cost_usd:.4f} "
          f"(logged in llm_usage)")
    print(f"opinions saved {report.opinions_saved} · dropped for missing evidence {report.opinions_dropped} · "
          f"locations not found in text {report.locations_dropped} · mentions with county {report.with_county}")
    if report.done and not args.no_index:
        print(f"search index: {report.indexed} vectors written" if report.indexed is not None
              else "search index: not updated (see the log; run scripts/build_index.py)")
    if report.stopped:
        print(settings.redact(f"STOPPED: {report.stopped}"))
    for err in report.errors[:10]:
        print(settings.redact(f"  error: {err}"), file=sys.stderr)
    return 1 if report.stopped and report.stopped.startswith("fatal") else 0


if __name__ == "__main__":
    sys.exit(main())
