"""Run the Claude extraction on pending candidate mentions.

    python scripts/analyze.py --pending --batch-size 20
    python scripts/analyze.py --pending --estimate        # cost estimate only, no API calls
"""

import _bootstrap  # noqa: F401

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pending", action="store_true", required=True, help="analyze candidates with status 'pending'")
    parser.add_argument("--batch-size", type=int, default=20, help="mentions per Claude call")
    parser.add_argument("--limit", type=int, help="stop after this many mentions")
    parser.add_argument("--concurrency", type=int, default=5, help="parallel Claude calls")
    parser.add_argument("--estimate", action="store_true", help="print the estimated cost against ANALYSIS_BUDGET_USD and exit")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    # Lane 2 wires analysis.extract in here.
    print(f"analyze is not implemented yet (Lane 2); arguments: {vars(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
