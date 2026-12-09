"""Gold set: export a stratified sample to label, then compare models on it (docs/ARHITECTURE.md §5, §7.4).

    python scripts/gold_eval.py --export-sample 150                 # -> data/gold/gold_sample.csv (+ legend)
    python scripts/gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5   # not implemented yet
"""

import _bootstrap  # noqa: F401

import argparse
import sys
from pathlib import Path

from analysis import gold
from db import db
from settings import settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", help="comma-separated model ids")
    parser.add_argument("--gold", help="path to the labeled gold set; default: the one in data/")
    parser.add_argument("--export-sample", type=int, metavar="N", help="write a stratified sample of N mentions to label")
    parser.add_argument("--out", type=Path, help="output CSV for --export-sample (default: data/gold/gold_sample.csv)")
    parser.add_argument("--seed", type=int, default=20261210, help="random seed for the sample")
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
        rows = gold.sample_gold(conn, args.export_sample, args.seed)
    finally:
        conn.close()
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


def main() -> int:
    args = build_parser().parse_args()
    if args.export_sample is not None:
        return export_sample(args)
    if not args.models:
        print("give --models (evaluation) or --export-sample N", file=sys.stderr)
        return 2
    # Lane 2: model comparison on gold_labels comes next.
    print(f"gold_eval --models is not implemented yet (Lane 2); arguments: {vars(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
