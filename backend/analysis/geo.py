"""County resolution for a mention (docs/ARHITECTURE.md §3 "Geografie", RISKS §4).

Priority:
1. `raw_mentions.place_county` (Google Maps store address), when it is a valid county code;
2. `location_mentioned` extracted by the LLM, but only if it really appears in the mention text,
   normalized through `config/geo_ro.yaml`;
3. otherwise NULL. We never guess.

Ambiguous cases stay NULL: a city name shared by several counties (Ștefănești: AG and BT) unless the
text also names the county; city names that are common words or first names (Roman, Victoria, Brad...)
unless the text uses them after a place cue ("in Roman", "din Brad").
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

import yaml

from db.db import normalize_text
from settings import CONFIG_DIR

# City names that are also ordinary words or first names; they need a place cue in the text.
COMMON_WORD_PLACES = frozenset({
    "roman", "victoria", "vulcan", "brad", "deva", "amara", "sacele", "frasin", "santana", "balan",
    "ovidiu", "corabia", "potcoava", "caracal", "titu", "alexandria", "voluntari", "pantelimon",
    "nucet", "flamanzi", "murfatlar", "negru voda", "baneasa", "insuratei", "ianca", "bals",
})  # fmt: skip

_PLACE_CUES = r"(?:in|din|la|langa|prin|spre|catre|de la|pana la|pe la|orasul|municipiul|zona|comuna)"
_COUNTY_PREFIX = re.compile(r"\bjud(?:etul|\.)?\s*")
_CITY_PREFIX = re.compile(r"^(?:municipiul|orasul|oras|mun\.?|comuna|com\.?)\s+")
_SECTOR = re.compile(r"\bsector(?:ul)?\s*[1-6]\b")
_SPLIT = re.compile(r"[,;/()]+")
_NON_WORD = re.compile(r"[^a-z0-9\- ]+")


@dataclass(frozen=True)
class GeoIndex:
    county_codes: frozenset[str]
    county_by_variant: dict[str, str]
    counties_by_city_variant: dict[str, frozenset[str]]


@lru_cache
def geo_index() -> GeoIndex:
    with open(CONFIG_DIR / "geo_ro.yaml", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    county_by_variant: dict[str, str] = {}
    for c in data["counties"]:
        for v in [c["name"], *c.get("variants", [])]:
            county_by_variant[_clean(v)] = c["code"]
    cities: dict[str, set[str]] = defaultdict(set)
    for c in data["cities"]:
        for v in [c["name"], *c.get("variants", [])]:
            cities[_clean(v)].add(c["county"])
    return GeoIndex(
        county_codes=frozenset(c["code"] for c in data["counties"]),
        county_by_variant=county_by_variant,
        counties_by_city_variant={k: frozenset(v) for k, v in cities.items()},
    )


def _clean(value: str) -> str:
    """normalize_text + drop punctuation (keep letters, digits, hyphen, space)."""
    text = _NON_WORD.sub(" ", normalize_text(value))
    return re.sub(r"\s+", " ", text).strip()


def _appears(fragment: str, text_clean: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(fragment)}(?![a-z0-9])", text_clean) is not None


def _with_place_cue(name: str, text_clean: str) -> bool:
    return re.search(rf"\b{_PLACE_CUES}\s+{re.escape(name)}(?![a-z0-9])", text_clean) is not None


def _part_candidates(part: str, text_clean: str, idx: GeoIndex) -> frozenset[str] | None:
    """Possible county codes for one piece of a location string; None if the piece is not a known place."""
    if _SECTOR.search(part):
        return frozenset({"B"})
    if _COUNTY_PREFIX.search(part):
        name = _COUNTY_PREFIX.sub("", part).strip()
        code = idx.county_by_variant.get(name)
        return frozenset({code}) if code else None
    name = _CITY_PREFIX.sub("", part).strip()
    if name in COMMON_WORD_PLACES and not _with_place_cue(name, text_clean):
        return None
    codes: set[str] = set()
    if name in idx.county_by_variant:
        codes.add(idx.county_by_variant[name])
    codes |= idx.counties_by_city_variant.get(name, frozenset())
    return frozenset(codes) if codes else None


def location_in_text(location: str | None, text: str) -> bool:
    """True when every piece of `location` occurs in the text (diacritics/case-insensitive, whole words)."""
    if not location:
        return False
    text_clean = _clean(text)
    parts = [p for p in (_clean(x) for x in _SPLIT.split(location)) if p]
    return bool(parts) and all(_appears(p, text_clean) for p in parts)


def county_from_location(location: str | None, text: str) -> str | None:
    """County code for a location the LLM extracted, or None when absent, not in the text, unknown or ambiguous."""
    if not location or not location_in_text(location, text):
        return None
    idx = geo_index()
    text_clean = _clean(text)
    candidates: frozenset[str] | None = None
    for raw_part in _SPLIT.split(location):
        part = _clean(raw_part)
        if not part:
            continue
        codes = _part_candidates(part, text_clean, idx)
        if codes is None:
            continue
        candidates = codes if candidates is None else candidates & codes
    if candidates is not None and len(candidates) == 1:
        return next(iter(candidates))
    return None


def resolve_county(place_county: str | None, location: str | None, text: str) -> str | None:
    """Final `analyses.county` for a mention (priority: store address, then explicit locality, then NULL)."""
    if place_county:
        code = place_county.strip().upper()
        if code in geo_index().county_codes:
            return code
    return county_from_location(location, text)
