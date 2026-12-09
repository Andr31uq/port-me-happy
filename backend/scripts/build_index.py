"""Vector index of the relevant mentions, for the semantic search of „Întreabă datele" (analysis/rag.py).

    python scripts/build_index.py                # embed what is missing or changed (idempotent)
    python scripts/build_index.py --limit 200    # at most 200 mentions in this run (newest first)
    python scripts/build_index.py --rebuild      # re-embed everything (after changing EMBED_MODEL)
    python scripts/build_index.py --status       # counts only, no model load

Writes `mention_embeddings` in the live database (DB_PATH); refused in DEMO_MODE. The model is
EMBED_MODEL (local, CPU, no API key); in the Docker image it is baked in and runs offline.
"""

import _bootstrap  # noqa: F401

import argparse
import json
import sys
from pathlib import Path

from analysis import rag


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true", help="print coverage of the index and exit")
    parser.add_argument("--limit", type=int, metavar="N", help="embed at most N mentions in this run")
    parser.add_argument("--rebuild", action="store_true", help="re-embed every eligible mention")
    parser.add_argument("--batch-size", type=int, default=rag.DEFAULT_BATCH_SIZE,
                        help=f"texts per model call (default {rag.DEFAULT_BATCH_SIZE}; bigger = more memory)")
    parser.add_argument("--db", type=Path, help="database file (default: DB_PATH; --status: the one the API reads)")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(rag.index_status(args.db).as_dict(), ensure_ascii=False, indent=2))
        return 0
    if args.limit is not None and args.limit < 0:
        print("--limit must be >= 0", file=sys.stderr)
        return 2
    try:
        report = rag.build_index(db_path=args.db, batch_size=args.batch_size, limit=args.limit, rebuild=args.rebuild)
    except rag.RagError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    per_1000 = report.seconds / report.embedded * 1000 if report.embedded else None
    if per_1000 is not None:
        print(f"{report.embedded} embedded in {report.seconds:.1f}s ({per_1000:.1f}s per 1,000 mentions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
