"""Collect mentions from one source, or from all enabled sources, into raw_mentions.

    python scripts/collect.py --source softpedia --limit 50
    python scripts/collect.py --source youtube --limit 500
    python scripts/collect.py --all
"""

import _bootstrap  # noqa: F401

import sys

from collectors.cli import main

if __name__ == "__main__":
    sys.exit(main())
