"""Export a committable snapshot of the database into data/snapshots/ (docs/ARHITECTURE.md §12).

    python scripts/snapshot.py --export

The snapshot is a copy of voc.db without `raw_json`, in journal_mode=DELETE, plus
data/snapshots/latest.json = {"file": "<snapshot file name>"} (read by db.latest_snapshot_path()).
"""

import _bootstrap  # noqa: F401

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--export", action="store_true", required=True, help="write a new snapshot")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    # Lane 1 implements the export here.
    print(f"snapshot is not implemented yet (Lane 1); arguments: {vars(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
