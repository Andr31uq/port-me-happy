"""Gold set sample export (docs/ARHITECTURE.md §5 "Gold set", §7.4; PRD: 150 mentions labeled by the team).

The sample is stratified by source x brand mentioned (brand found by alias in the text, else
`brand_hint`), with a small floor per stratum so rare sources/brands are represented, and the rest
allocated proportionally (largest remainder). Deterministic for a given seed and database.

The team fills one row per mention, describing the mention's MAIN opinion (the GOLD_FIELDS in
db/models.py). Importing the labels into `gold_labels` and the model comparison are in gold_eval.py.
"""

from __future__ import annotations

import csv
import random
import re
import sqlite3
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import yaml

from db.db import normalize_text
from db.models import BRANDS, CATEGORIES, DRIVERS, GOLD_FIELDS
from settings import CONFIG_DIR

LABEL_COLUMNS = (*GOLD_FIELDS, "labeler", "notes")
INFO_COLUMNS = ("mention_id", "source", "brand_detected", "url", "parent_title", "text")
MIN_PER_STRATUM = 2

# Label vocabularies (besides BRANDS / CATEGORIES / DRIVERS from the contract). The import (gold_eval.py)
# validates against these and legend() prints them, so the two can never disagree.
RELEVANT_VALUES = ("1", "0")
SENTIMENT_CLASSES = ("neg", "neu", "pos")  # db.models.sentiment_class() on the -1..1 opinion sentiment
MIGRATION_NONE = "none"
MIGRATION_SEP = ">"
MIGRATION_UNKNOWN_SIDE = "unknown"  # one side not named by the author, e.g. "am trecut la digi" -> unknown>digi


@lru_cache
def _alias_patterns() -> dict[str, re.Pattern[str]]:
    with open(CONFIG_DIR / "brands.yaml", encoding="utf-8") as fh:
        brands = yaml.safe_load(fh)["brands"]
    patterns = {}
    for key, b in brands.items():
        alts = "|".join(re.escape(normalize_text(a)) for a in sorted(b["aliases"], key=len, reverse=True))
        patterns[key] = re.compile(rf"(?<![a-z0-9])(?:{alts})(?![a-z0-9])")
    return patterns


def detect_brand(text: str, brand_hint: str | None) -> str:
    """Brand stratum: the single brand named in the text, 'multi' if several, else brand_hint, else 'none'."""
    norm = normalize_text(text)
    found = sorted(k for k, p in _alias_patterns().items() if p.search(norm))
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        return "multi"
    return brand_hint or "none"


def _allocate(sizes: dict[str, int], n: int) -> dict[str, int]:
    total = sum(sizes.values())
    n = min(n, total)
    alloc = {k: min(v, MIN_PER_STRATUM) for k, v in sizes.items()}
    if sum(alloc.values()) >= n:  # more strata than room: keep the floor for the largest strata only
        alloc = dict.fromkeys(sizes, 0)
        for k in sorted(sizes, key=lambda k: (-sizes[k], k)):
            if sum(alloc.values()) >= n:
                break
            alloc[k] = min(sizes[k], MIN_PER_STRATUM, n - sum(alloc.values()))
        return alloc
    left = n - sum(alloc.values())
    room = {k: sizes[k] - alloc[k] for k in sizes}
    room_total = sum(room.values())
    quotas = {k: left * room[k] / room_total for k in sizes}
    extra = {k: min(room[k], int(quotas[k])) for k in sizes}
    rest = left - sum(extra.values())
    for k in sorted(sizes, key=lambda k: (-(quotas[k] - int(quotas[k])), k)):
        if rest <= 0:
            break
        if extra[k] < room[k]:
            extra[k] += 1
            rest -= 1
    for k in sorted(sizes, key=lambda k: (-room[k], k)):  # leftovers from capped strata
        while rest > 0 and extra[k] < room[k]:
            extra[k] += 1
            rest -= 1
    return {k: alloc[k] + extra[k] for k in sizes}


def sample_gold(
    conn: sqlite3.Connection, n: int = 150, seed: int = 20261210, exclude_sources: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Stratified sample of candidate mentions (pending or analyzed; not skipped/duplicates).

    `exclude_sources`: sources whose texts must not leave the local database (the CSV is committed)."""
    excluded = list(exclude_sources)
    rows = conn.execute(
        f"""SELECT id, source, url, parent_title, text, brand_hint FROM raw_mentions
           WHERE is_candidate = 1 AND analysis_status IN ('pending', 'done', 'failed')
             AND source NOT IN ({",".join("?" * len(excluded)) or "''"})
           ORDER BY id""",
        excluded,
    ).fetchall()
    strata: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        item = dict(r)
        item["brand_detected"] = detect_brand(item["text"], item["brand_hint"])
        strata[f"{item['source']}|{item['brand_detected']}"].append(item)
    alloc = _allocate({k: len(v) for k, v in strata.items()}, n)
    rng = random.Random(seed)
    picked: list[dict[str, Any]] = []
    for key in sorted(strata):
        picked.extend(rng.sample(strata[key], alloc[key]))
    rng.shuffle(picked)  # labelers should not see the strata in blocks
    return picked


def write_gold_csv(rows: list[dict[str, Any]], path: Path) -> None:
    """CSV in UTF-8 with BOM (opens correctly in Excel); label columns empty, for the team to fill."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([*INFO_COLUMNS, *LABEL_COLUMNS])
        for r in rows:
            values = {**r, "mention_id": r["id"]}
            writer.writerow([values.get(c) or "" for c in INFO_COLUMNS] + [""] * len(LABEL_COLUMNS))


def legend() -> str:
    """Allowed values per label column (written next to the CSV)."""
    return "\n".join([
        "Gold set - one row per mention, describing its MAIN opinion (ARHITECTURE §5).",
        f"is_relevant: {' | '.join(RELEVANT_VALUES)}   "
        "(0 = not about a Romanian telecom operator, or not in Romanian; leave the rest empty)",
        f"brand: {' | '.join(BRANDS)}",
        f"category: {' | '.join(CATEGORIES)}",
        f"sentiment: {' | '.join(SENTIMENT_CLASSES)}   (neg < -0.3 < neu < 0.3 < pos)",
        f"driver: {' | '.join(DRIVERS)}",
        f"migration: from{MIGRATION_SEP}to (e.g. vodafone{MIGRATION_SEP}digi) only if the author states it "
        f"explicitly, else {MIGRATION_NONE}; write {MIGRATION_UNKNOWN_SIDE} for a side the author does not name "
        f"(e.g. {MIGRATION_UNKNOWN_SIDE}{MIGRATION_SEP}digi)",
        "All six fields are required on a relevant row; a row with all six empty is skipped (not labeled yet).",
        "labeler: your initials · notes: optional",
        "Do not label age; segment/life stage are not part of the gold set.",
    ])  # fmt: skip
