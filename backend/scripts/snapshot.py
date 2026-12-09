"""Export or import a committable snapshot of the database (docs/ARHITECTURE.md §12).

    python scripts/snapshot.py --export [--keep 2]
    python scripts/snapshot.py --import [--file voc_<timestamp>.db] [--force]

--export writes data/snapshots/voc_<UTC timestamp>.db: a copy of voc.db with raw_json and author_hash
emptied and without the sources marked `paused` in sources.yaml, in journal_mode=DELETE, plus
data/snapshots/latest.json = {"file": "<name>", ...} (read by db.latest_snapshot_path()).
The live database is not changed.

--import installs the latest (or the given) snapshot as voc.db, as a starting point on a new machine.
It refuses to replace a database that has mentions unless --force is given; the old one is then kept
as data/voc.bak-<timestamp>.db.
"""

import _bootstrap  # noqa: F401

import argparse
import sys

from settings import settings
from worker import snapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--export", action="store_true", help="write a new snapshot")
    mode.add_argument("--import", dest="do_import", action="store_true", help="install a snapshot as the live database")
    parser.add_argument("--keep", type=int, default=2, help="export: snapshots to keep in data/snapshots (default 2)")
    parser.add_argument("--file", help="import: snapshot file name (default: the one in latest.json)")
    parser.add_argument("--force", action="store_true", help="import: replace an existing database that has mentions")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.export:
            if args.keep < 1:
                print("--keep must be at least 1", file=sys.stderr)
                return 2
            result = snapshot.export_snapshot(settings.db_path, settings.snapshots_dir, keep=args.keep)
            counts = ", ".join(f"{t}={n}" for t, n in result.counts.items())
            print(f"snapshot written: {result.path}\n  rows: {counts}")
            for source, n in result.excluded.items():
                print(f"  left out (paused in sources.yaml): {source}, {n} mentions")
            for old in result.removed:
                print(f"  removed old snapshot: {old.name}")
        else:
            backup = snapshot.import_snapshot(settings.db_path, settings.snapshots_dir, file=args.file, force=args.force)
            print(f"snapshot installed as {settings.db_path}")
            if backup is not None:
                print(f"  previous database kept as {backup}")
    except snapshot.SnapshotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {type(exc).__name__}: {exc} (is the worker or the API still running?)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
