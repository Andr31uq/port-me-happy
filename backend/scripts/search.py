"""Semantic search over the relevant mentions (analysis/rag.py), for checking the index by hand.

    python scripts/search.py "ce spun oamenii despre eSIM?"
    python scripts/search.py "instalare fibra" -k 10 --brand digi --from 2026-11-01
    python scripts/search.py "roaming" --no-hybrid --json

Reads the database the API reads (the snapshot in DEMO_MODE), read-only. Prints score, source, date and
the first 160 characters of each hit.
"""

import _bootstrap  # noqa: F401

import argparse
import json
import sys
import time
from pathlib import Path

from analysis import rag


def _csv(value: str | None) -> list[str] | None:
    return [v for v in (value or "").split(",") if v.strip()] or None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("query")
    parser.add_argument("-k", type=int, default=10, help="hits to return (1..100, default 10)")
    parser.add_argument("--brand", help="comma-separated brand keys (orange,yoxo,digi,vodafone,telekom,other)")
    parser.add_argument("--category", help="comma-separated category keys (taxonomy.yaml)")
    parser.add_argument("--source", help="comma-separated source ids")
    parser.add_argument("--from", dest="date_from", help="YYYY-MM-DD (UTC, inclusive)")
    parser.add_argument("--to", dest="date_to", help="YYYY-MM-DD (UTC, inclusive)")
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--no-hybrid", action="store_true", help="vector score only, no lexical boost")
    parser.add_argument("--db", type=Path, help="database file (default: the one the API reads)")
    parser.add_argument("--json", action="store_true", help="print the hits as JSON")
    args = parser.parse_args()

    started = time.perf_counter()
    try:
        hits = rag.search(
            args.query, k=args.k, brands=_csv(args.brand), categories=_csv(args.category), sources=_csv(args.source),
            date_from=args.date_from, date_to=args.date_to, min_score=args.min_score, db_path=args.db,
            hybrid=not args.no_hybrid,
        )  # fmt: skip
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    elapsed = time.perf_counter() - started
    if args.json:
        print(json.dumps([h.as_dict() for h in hits], ensure_ascii=False, indent=2))
        return 0
    if not hits:
        print("no hits (empty index? run scripts/build_index.py --status)")
    for h in hits:
        text = " ".join(h.text.split())[:160]
        brands = ",".join(h.brands) or "-"
        print(f"{h.score:.3f}  {h.source:<10} {h.created_at[:10]}  [{brands}]  {text}")
    print(f"({len(hits)} hits in {elapsed * 1000:.0f} ms, model load included on the first call)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
