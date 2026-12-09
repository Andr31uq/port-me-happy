"""Compare models against the hand-labeled gold set (docs/ARHITECTURE.md §7.4).

    python scripts/gold_eval.py --models claude-haiku-5-5,claude-sonnet-5-5
"""

import _bootstrap  # noqa: F401

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", required=True, help="comma-separated model ids")
    parser.add_argument("--gold", help="path to the labeled gold set; default: the one in data/")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    # Lane 2 wires analysis.gold_eval in here.
    print(f"gold_eval is not implemented yet (Lane 2); arguments: {vars(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
