"""Command-line logic of scripts/collect.py (kept in the package so it can be tested)."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from db.models import SOURCES

USAGE = """Collect mentions from one source, or from all enabled sources, into raw_mentions.

    python scripts/collect.py --source softpedia --limit 50
    python scripts/collect.py --source youtube --limit 500
    python scripts/collect.py --all
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=USAGE, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--source", choices=SOURCES)
    target.add_argument("--all", action="store_true", help="every source enabled in config/sources.yaml")
    parser.add_argument("--limit", type=int, default=500, help="max items per source (maxItems for Apify runs)")
    parser.add_argument("--since", help="ISO date (UTC); default: the window from config/sources.yaml")
    return parser


def parse_since(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    # Heavy imports after argument parsing so `--help` stays instant.
    from collectors.base import (
        CollectorUnavailable,
        enabled_sources,
        get_collector,
        source_config,
    )
    from collectors.runner import run_collector
    from db import db
    from settings import MissingSettingError, settings

    if args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return 2
    since_override = None
    if args.since:
        try:
            since_override = parse_since(args.since)
        except ValueError:
            print(f"--since must be an ISO date, e.g. 2026-11-01 (got {args.since!r})", file=sys.stderr)
            return 2

    names = enabled_sources() if args.all else [args.source]
    if not names:
        print("no source is enabled in config/sources.yaml", file=sys.stderr)
        return 1
    if settings.missing("author_hash_salt"):
        print("AUTHOR_HASH_SALT is not set (see .env.example)", file=sys.stderr)
        return 1

    db.init_db()
    conn = db.connect()
    summaries = []
    unavailable = []
    try:
        for name in names:
            try:
                config = source_config(name)
                collector = get_collector(name, config)
            except (CollectorUnavailable, MissingSettingError) as exc:
                print(f"[{name}] cannot run: {exc}", file=sys.stderr)
                unavailable.append(name)
                continue
            since = since_override or (
                datetime.now(timezone.utc) - timedelta(days=int(config.get("since_days", 365)))
            )
            print(f"[{name}] collecting since {since:%Y-%m-%d}, limit {args.limit} ...", flush=True)
            summaries.append(run_collector(conn, collector, since, args.limit))
    finally:
        conn.close()

    print("\n=== summary ===")
    for summary in summaries:
        print(summary.line())
    if unavailable:
        print(f"not run: {', '.join(unavailable)}")
    if not summaries:
        return 1
    return 1 if any(s.error for s in summaries) else 0
