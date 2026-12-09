"""Anomalies in negative opinions -> `alerts` (docs/ARHITECTURE.md §8, PRD §6.6).

    python scripts/anomalies.py --detect                                   # last 6 h window vs the 7 days before
    python scripts/anomalies.py --detect --window-hours 24 --baseline-days 14 --no-summary
    python scripts/anomalies.py --backtest --from 2026-01-01 --to 2026-12-09 --window-hours 24 72 168
    python scripts/anomalies.py --backtest --from 2026-01-01 --to 2026-12-09 --window-hours 72 --write

--backtest only prints, unless --write (one window size only) writes the alerts it finds; --summarize then
asks Claude for at most --max-summaries summaries (CHAT_BUDGET_USD applies). Without --baseline-days a
backtest uses, per window size, max(7 days, 8 windows). The model comes from CHAT_MODEL.
"""

import _bootstrap  # noqa: F401

import argparse
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from analysis import anomalies
from db import db
from settings import settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--detect", action="store_true", help="evaluate the last complete window and write its alerts")
    mode.add_argument("--backtest", action="store_true", help="evaluate every window between --from and --to")
    parser.add_argument("--window-hours", type=int, nargs="+", help="window length in hours (backtest: one or more)")
    parser.add_argument("--baseline-days", type=int, help="reference period before the window, in days")
    parser.add_argument("--z", type=float, default=anomalies.DEFAULT_Z_THRESHOLD, help="z-score threshold")
    parser.add_argument("--min-count", type=int, default=anomalies.DEFAULT_MIN_COUNT,
                        help="minimum negative mentions in the window")  # fmt: skip
    parser.add_argument("--min-threads", type=int, default=1,
                        help="minimum distinct threads (videos / posts / review pages) behind an alert")  # fmt: skip
    parser.add_argument("--now", help="detect: ISO time the window ends at or before (default: now, UTC)")
    parser.add_argument("--no-summary", action="store_true", help="detect: write alerts without a Claude summary")
    parser.add_argument("--from", dest="date_from", help="backtest: first day, YYYY-MM-DD (UTC)")
    parser.add_argument("--to", dest="date_to", help="backtest: last day, YYYY-MM-DD (UTC, inclusive)")
    parser.add_argument("--write", action="store_true", help="backtest: write the alerts found (idempotent)")
    parser.add_argument("--summarize", action="store_true", help="backtest --write: add Claude summaries")
    parser.add_argument("--max-summaries", type=int, default=5, help="backtest --summarize: cap on Claude calls")
    parser.add_argument("--show", type=int, default=15, help="alerts to print per window size")
    parser.add_argument("--db", type=Path, help="database (default: DB_PATH)")
    return parser


def _key(a: anomalies.Anomaly) -> str:
    return f"{a.brand} · {a.category}" if a.category is not None else f"{a.brand} · județ {a.county}"


def _print_alerts(items: list[anomalies.Anomaly], show: int) -> None:
    for a in items[:show]:
        mark = {"written": " [written]", "already_present": " [already in alerts]"}.get(a.status, "")
        print(f"    z={a.z:6.2f}  x={a.neg_count:3d}  mu={a.baseline_mean:5.2f}  sigma={a.baseline_std:4.2f}  "
              f"threads={a.threads:2d}  {a.window_start[:16]}..{a.window_end[:16]}  {_key(a)}{mark}")  # fmt: skip
        if a.summary:
            print(f"        rezumat: {a.summary}")
    if len(items) > show:
        print(f"    ... and {len(items) - show} more")


def _print_writing(report) -> None:  # AnomalyReport | BacktestReport
    print(f"  written {report.written} · already present {report.already_present} · summaries {report.summaries} "
          f"({report.summary_calls} Claude calls, ${report.cost_usd:.4f})"
          + (f" · summaries off: {report.summary_off}" if report.summary_off else ""))  # fmt: skip


def run_detect(args: argparse.Namespace, path: Path) -> int:
    if args.window_hours and len(args.window_hours) > 1:
        print("--detect takes a single --window-hours", file=sys.stderr)
        return 2
    now = None
    if args.now:
        now = datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    report = anomalies.detect(
        now=now,
        window_hours=args.window_hours[0] if args.window_hours else anomalies.DEFAULT_WINDOW_HOURS,
        baseline_days=args.baseline_days or anomalies.DEFAULT_BASELINE_DAYS,
        z_threshold=args.z, min_count=args.min_count, summarize=not args.no_summary, db_path=path,
        min_threads=args.min_threads,
    )  # fmt: skip
    print(f"window {report.window_start} .. {report.window_end} ({report.window_hours} h), reference "
          f"{report.baseline_days} days = {report.baseline_windows} windows; thresholds z >= {report.z_threshold}, "
          f"x >= {report.min_count}")  # fmt: skip
    if report.skipped:
        print(f"  skipped: {report.skipped} (the reference period starts before the first dated mention)")
        return 0
    print(f"  keys with negative mentions in the window: {report.keys_checked} · alerts: {len(report.alerts)}")
    _print_alerts(report.alerts, args.show)
    _print_writing(report)
    return 0


def default_baseline_days(window_hours: int) -> int:
    return max(anomalies.DEFAULT_BASELINE_DAYS, math.ceil(8 * window_hours / 24))


def run_backtest(args: argparse.Namespace, path: Path) -> int:
    if not args.date_from or not args.date_to:
        print("--backtest needs --from and --to (YYYY-MM-DD)", file=sys.stderr)
        return 2
    sizes = args.window_hours or [24, 72, 168]
    if args.write and len(sizes) > 1:
        print("--write takes a single --window-hours (alerts of several sizes would overlap)", file=sys.stderr)
        return 2
    if args.summarize and not args.write:
        print("--summarize needs --write", file=sys.stderr)
        return 2
    if not args.write:
        print("PRINT ONLY - nothing is written (add --write with one --window-hours to store the alerts).")
    for size in sizes:
        baseline_days = args.baseline_days or default_baseline_days(size)
        report = anomalies.backtest(
            date_from=args.date_from, date_to=args.date_to, window_hours=size, baseline_days=baseline_days,
            z_threshold=args.z, min_count=args.min_count, write=args.write, summarize=args.summarize,
            max_summaries=args.max_summaries, db_path=path, min_threads=args.min_threads,
        )  # fmt: skip
        print(f"\n== window {size} h, reference {baseline_days} days ({report.baseline_windows} windows), "
              f"z >= {report.z_threshold}, x >= {report.min_count}, threads >= {args.min_threads}")  # fmt: skip
        print(f"  data: first dated relevant mention {report.first_observation or '-'}; "
              f"{report.negative_mentions} mentions with a negative opinion; "
              f"{report.estimated_excluded} negative opinions left out (estimated date)")  # fmt: skip
        print(f"  windows: {report.windows_total} in range, {report.windows_evaluated} evaluated, "
              f"{report.windows_no_history} without enough history before them")  # fmt: skip
        print(f"  alerts: {len(report.alerts)} "
              f"({sum(a.category is not None for a in report.alerts)} brand x category, "
              f"{sum(a.county is not None for a in report.alerts)} brand x county)")  # fmt: skip
        _print_alerts(report.alerts, args.show)
        grid = "  ".join(f"z>={z:g},x>={m}: {n}" for (z, m), n in report.threshold_grid.items())
        print(f"  other thresholds: {grid}")
        if report.top:
            print("  strongest evaluations (whether or not they alert):")
            _print_alerts(report.top[:5], 5)
        if args.write:
            _print_writing(report)
    return 0


def main() -> int:
    args = build_parser().parse_args()
    path = args.db or settings.db_path
    if args.detect:
        db.init_db(path)
        runner = run_detect
    else:
        if not Path(path).exists():
            print(f"No database at {path}.", file=sys.stderr)
            return 1
        if args.write:
            db.init_db(path)
        runner = run_backtest
    try:
        return runner(args, path)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
