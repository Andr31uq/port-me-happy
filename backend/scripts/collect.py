"""Collect mentions from one source, or from all enabled sources, into raw_mentions.

    python scripts/collect.py --source youtube --limit 500
    python scripts/collect.py --all
"""

import _bootstrap  # noqa: F401

import argparse
import sys

from db.models import SOURCES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--source", choices=SOURCES)
    target.add_argument("--all", action="store_true", help="every source enabled in config/sources.yaml")
    parser.add_argument("--limit", type=int, default=500, help="max items per source (maxItems for Apify runs)")
    parser.add_argument("--since", help="ISO date (UTC); default: the window from config/sources.yaml")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    # Lane 1 wires the collectors in here.
    print(f"collect is not implemented yet (Lane 1); arguments: {vars(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
