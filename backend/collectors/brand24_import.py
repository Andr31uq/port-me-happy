"""Brand24 import (Tier 1, manual): turns a Brand24 export file into `raw_mentions` (docs/ARHITECTURE.md §3).

    python -m collectors.brand24_import --file ../data/imports/brand24/<export>.xlsx        (from backend/)
    docker compose run --rm worker python -m collectors.brand24_import --file data/imports/brand24/<export>.xlsx

Format verified on the real export `orange_romania_report_2026-12-09_18.22.xlsx`: sheet "Mentions", a title
row, then the header row (first column empty) `ID, Date, Hrs, Title, Content, Source, Domain, Category,
Sentiment, Tags`; the other sheets are aggregates and are ignored. `Date` and `Hrs` are text (`2026-12-09`,
`09:08`), read as Romanian local time (the export has no zone). Content is truncated by Brand24 at ~350
characters, and a sizeable part of the rows are news articles and YouTube videos, not customer voices: the
pre-filter (language, brand, length) and the dedup on `text_norm_hash` (syndicated articles share the same
text) decide what reaches the analysis, exactly as for every other source.

Rules: there is no author column in the export (nothing to hash); Brand24's own sentiment is NOT ours, it is
kept only in `raw_json` as `brand24_sentiment`; emoji and diacritics are kept as they come. The file is read
by explicit request of the user, so `--since` / `since_days` do not apply. `.xlsx` and `.csv` are accepted.
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
from collections import Counter
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from db.models import RawMention

logger = logging.getLogger("collectors.brand24")

SHEET = "Mentions"
REQUIRED = ("id", "content")
COLUMNS = ("id", "date", "hrs", "title", "content", "source", "domain", "category", "sentiment", "tags")

try:  # the slim Docker image may lack tzdata: then a fixed winter/summer offset is used
    from zoneinfo import ZoneInfo

    _RO = ZoneInfo("Europe/Bucharest")
except Exception:  # pragma: no cover - depends on the image
    _RO = None


def _local_to_utc(day: date, at: time) -> datetime:
    naive = datetime.combine(day, at)
    if _RO is not None:
        return naive.replace(tzinfo=_RO).astimezone(timezone.utc)
    return (naive - timedelta(hours=2)).replace(tzinfo=timezone.utc)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _find_header(rows: list[list[Any]]) -> int:
    for i, row in enumerate(rows[:15]):
        names = {_text(c).lower() for c in row}
        if all(name in names for name in REQUIRED):
            return i
    raise ValueError("no header row with the columns ID and Content in the first 15 rows: not a Brand24 export?")


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Mention rows of the export as dicts keyed by the lowercase column names."""
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheet = wb[SHEET] if SHEET in wb.sheetnames else wb[wb.sheetnames[0]]
        rows = [list(r) for r in sheet.iter_rows(values_only=True)]
        wb.close()
    elif suffix in (".csv", ".txt"):
        raw = path.read_text(encoding="utf-8-sig")
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t") if raw.strip() else csv.excel
        rows = [list(r) for r in csv.reader(raw.splitlines(), dialect)]
    else:
        raise ValueError(f"unsupported file type {suffix!r}: use .xlsx or .csv")
    header_at = _find_header(rows)
    names = [_text(c).lower() for c in rows[header_at]]
    return [
        {name: cell for name, cell in zip(names, row) if name}
        for row in rows[header_at + 1 :]
        if any(_text(c) for c in row)
    ]


def parse_when(date_cell: Any, hrs_cell: Any) -> datetime | None:
    if isinstance(date_cell, datetime):
        day, at = date_cell.date(), date_cell.time()
    elif isinstance(date_cell, date):
        day, at = date_cell, time(0, 0)
    else:
        try:
            day = date.fromisoformat(_text(date_cell)[:10])
        except ValueError:
            return None
        at = time(0, 0)
    if isinstance(hrs_cell, time):
        at = hrs_cell
    elif _text(hrs_cell):
        try:
            at = time.fromisoformat(_text(hrs_cell))
        except ValueError:
            pass
    if isinstance(date_cell, datetime) and not isinstance(hrs_cell, time) and not _text(hrs_cell):
        at = date_cell.time()
    return _local_to_utc(day, at)


class Brand24Collector:
    source = "brand24"
    est_cost_usd = 0.0

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.stats: Counter = Counter()

    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]:  # `since` does not apply to a file
        for row in read_rows(self.path):
            self.stats["rows"] += 1
            external_id = _text(row.get("id"))
            title, content = _text(row.get("title")), _text(row.get("content"))
            if not content:
                text = title
            elif not title or content.lower().startswith(title.lower()[:60]):
                text = content  # Brand24 often repeats the title at the start of the content
            else:
                text = f"{title}\n{content}"
            created = parse_when(row.get("date"), row.get("hrs"))
            if not external_id.isdigit() or not text or created is None:  # also drops the "trial version" footer row
                self.stats["unusable_row"] += 1
                logger.info("brand24: row without id, text or date skipped (id=%r)", external_id)
                continue
            source = _text(row.get("source"))
            yield RawMention(
                source="brand24",
                external_id=external_id,
                text=text,
                created_at=created,
                url=source if source.lower().startswith(("http://", "https://")) else None,
                parent_title=_text(row.get("domain")) or None,
                raw={
                    "category": _text(row.get("category")) or None,
                    "domain": _text(row.get("domain")) or None,
                    "title": title or None,
                    "source": source or None,
                    "tags": _text(row.get("tags")) or None,
                    "brand24_sentiment": _text(row.get("sentiment")) or None,  # Brand24's label, not our sentiment
                    "content_truncated_by_brand24": len(content) >= 340,
                },
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a Brand24 export (.xlsx or .csv) into raw_mentions.")
    parser.add_argument("--file", required=True, help="path of the export file (kept in data/imports/, never committed)")
    args = parser.parse_args(argv)
    path = Path(args.file)
    if not path.is_file():
        print(f"file not found: {path}", file=sys.stderr)
        return 2

    from collectors.runner import run_collector
    from db import db
    from settings import settings

    if settings.missing("author_hash_salt"):
        print("AUTHOR_HASH_SALT is not set (see .env.example)", file=sys.stderr)
        return 1
    collector = Brand24Collector(path)
    db.init_db()
    conn = db.connect()
    try:
        summary = run_collector(conn, collector, datetime(1970, 1, 1, tzinfo=timezone.utc), 1_000_000)
    finally:
        conn.close()
    print(summary.line())
    print(
        f"file rows read={collector.stats['rows']} unusable={collector.stats['unusable_row']} | "
        f"stored={summary.collected} new={summary.new} candidates={summary.candidates} "
        f"skipped={dict(summary.skipped) or '-'}"
    )
    return 1 if summary.error else 0


if __name__ == "__main__":
    sys.exit(main())
