"""Google Maps collector (Tier 1): reviews of Orange, Digi and Vodafone shops, through Apify actors only.

Main actor `memo23/google-maps-reviews-scraper`, fallback `compass/Google-Maps-Reviews-Scraper`
(input and output schemas read from the Apify Store 2026-12-09, confirmed on one live probe).

How the shops are found: ONE actor run per county (41 counties + Bucharest, from `config/geo_ro.yaml`),
each run with one text search per operator ("magazin Orange Cluj", "magazin Digi Cluj", ...), so no list of
place URLs has to be maintained and the start fee is paid 42 times (about $0.21), not 126 times. The
run cap `max_items` (county share of `--limit`) is split evenly over the places the searches may expand to
(`places_per_query` per query), so every operator gets a share in every county.

What is kept per review: the shop's operator as `brand_hint` (read from the PLACE TITLE; a place whose
title names no operator, e.g. a fruit shop matched by "Orange", is skipped), `place_county` and
`place_city` (derived from the shop address / state), the star rating and the date. The reviewer is never
stored: `personalData: false` is sent, every author/profile/photo key is scrubbed before `raw_json`, and
only the reviewer id (when the actor returns one) travels as `author_id` to be hashed by the runner.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

import yaml

from collectors.apify import (
    ActorSpec,
    ApifyCollector,
    ApifyRunner,
    ScrubbedItem,
    make_runner,
    parse_time,
)
from collectors.prefilter import brands_in
from db.db import normalize_text
from db.models import RawMention
from settings import CONFIG_DIR

logger = logging.getLogger("collectors.google_maps")

MAIN_ACTOR = "memo23/google-maps-reviews-scraper"
FALLBACK_ACTOR = "compass/Google-Maps-Reviews-Scraper"

# Operators whose shops are collected. YOXO is sold in Orange shops, Telekom shops are not searched.
OPERATORS = {"orange": "Orange", "digi": "Digi", "vodafone": "Vodafone"}
SHOP_BRANDS = frozenset({"orange", "yoxo", "digi", "vodafone"})
DEFAULT_QUERY = "magazin {operator} {county}"


# `raw_json` keeps only these keys of an item (a whitelist on top of the shared scrub): the actor repeats the
# review text four times and adds reviewer-profile counters (`isLocalGuide`, ...) that are not needed.
RAW_KEYS = frozenset({
    "review_id", "reviewId", "review_url", "reviewUrl", "publishAt", "publishedAtDate", "time_published",
    "time_last_edited", "published_at_precision", "stars", "originalLanguage", "review_language",
    "review_is_edited", "review_origin", "likes_count", "source", "scrapedAt", "searchString", "placeId",
    "placeName", "place_address", "place_city", "place_state", "state", "place_postal_code", "countryCode",
    "location", "categoryName", "totalScore", "reviewsCount", "url",
})


def _price(config: dict[str, Any], actor: str, key: str, default: float) -> float:
    return float(((config.get("pricing") or {}).get(actor) or {}).get(key, default))


# --- geography ---------------------------------------------------------------


@lru_cache(maxsize=1)
def _geo() -> tuple[dict[str, str], dict[str, str], dict[str, set[str]], dict[str, str]]:
    data = yaml.safe_load((CONFIG_DIR / "geo_ro.yaml").read_text(encoding="utf-8"))
    by_variant: dict[str, str] = {}
    names: dict[str, str] = {}
    for c in data["counties"]:
        names[c["code"]] = c["name"]
        for v in [c["name"], *c.get("variants", [])]:
            by_variant[normalize_text(v)] = c["code"]
    cities: dict[str, set[str]] = {}
    display: dict[str, str] = {}
    for c in data["cities"]:
        for v in [c["name"], *c.get("variants", [])]:
            cities.setdefault(normalize_text(v), set()).add(c["county"])
            display.setdefault(normalize_text(v), c["name"])
    return by_variant, names, cities, display


_COUNTY_WORDS = re.compile(r"\b(?:judetul|jud\.?|county|municipiul|mun\.?|orasul|comuna)\b")
_SECTOR = re.compile(r"\bsector(?:ul)?\s*[1-6]\b")


def _clean(part: str) -> str:
    text = normalize_text(part)
    text = re.sub(r"\d+", " ", text)  # house numbers and postal codes
    text = _COUNTY_WORDS.sub(" ", text)
    return re.sub(r"[^a-z\- ]+", " ", text).replace("  ", " ").strip(" -")


def county_name(code: str) -> str:
    return _geo()[1][code]


def resolve_county(state: Any, address: Any, city: Any) -> str | None:
    """County code from the shop's state, address parts and city; None when it cannot be told.

    Never guesses: a city name shared by two counties stays unresolved."""
    by_variant, _, cities, _ = _geo()
    if isinstance(state, str) and state.strip():
        code = by_variant.get(_clean(state))
        if code:
            return code
    parts = [p for p in re.split(r"[,;]", str(address or "")) if p.strip()]
    texts = [str(address or "")] + parts
    if any(_SECTOR.search(normalize_text(t)) for t in texts) or any(_clean(p) == "bucuresti" for p in parts):
        return "B"
    for part in reversed(parts):  # the county is usually after the city: "..., Cluj-Napoca, Cluj, Romania"
        code = by_variant.get(_clean(part))
        if code and _clean(part) not in cities:
            return code
    for candidate in [str(city or ""), *reversed(parts)]:
        counties = cities.get(_clean(candidate))
        if counties and len(counties) == 1:
            return next(iter(counties))
    for part in reversed(parts):  # a county named like a city ("Alba", "Arad")
        code = by_variant.get(_clean(part))
        if code:
            return code
    return None


# --- dates -------------------------------------------------------------------

_UNITS = {
    "secunda": "seconds", "secunde": "seconds", "minut": "minutes", "minute": "minutes", "ora": "hours", "ore": "hours",
    "zi": "days", "zile": "days", "saptamana": "weeks", "saptamani": "weeks", "luna": "months", "luni": "months",
    "an": "years", "ani": "years",
    "second": "seconds", "seconds": "seconds", "minutes": "minutes", "hour": "hours", "hours": "hours",
    "day": "days", "days": "days", "week": "weeks", "weeks": "weeks", "month": "months", "months": "months",
    "year": "years", "years": "years",
}
_ONE = {"un", "o", "a", "an"}
_RELATIVE = re.compile(r"(?:acum\s+)?(\d+|un|o|a|an)\s+([a-z]+)(?:\s+ago)?")


def relative_to_datetime(label: Any, now: datetime) -> datetime | None:
    """"acum 3 luni", "acum o luna", "2 months ago" -> approximate datetime (months = 30 days)."""
    if not isinstance(label, str):
        return None
    m = _RELATIVE.fullmatch(normalize_text(label).replace("edited", "").strip())
    if not m or m.group(2) not in _UNITS:
        return None
    amount = 1 if m.group(1) in _ONE else int(m.group(1))
    unit = _UNITS[m.group(2)]
    if unit == "months":
        return now - timedelta(days=30 * amount)
    if unit == "years":
        return now - timedelta(days=365 * amount)
    return now - timedelta(**{unit: amount})


def _first(item: dict[str, Any], *names: str) -> Any:
    return next((item[n] for n in names if item.get(n) not in (None, "", [])), None)


def _private(item: dict[str, Any]) -> dict[str, Any]:
    """The reviewer id (hash input only). Empty when `personalData` is honoured."""
    author = _first(item, "author_id", "reviewerId")
    return {"author_id": str(author) if author is not None else None}


# --- actor specs -------------------------------------------------------------


def queries_for(config: dict[str, Any], county: str) -> list[str]:
    template = config.get("query_template", DEFAULT_QUERY)
    return [template.format(operator=op, county=county) for op in config.get("operators") or OPERATORS.values()]


def main_spec(config: dict[str, Any], since: datetime, county: str) -> ActorSpec:
    queries = queries_for(config, county)
    per_query = int(config.get("places_per_query", 2))

    def build_input(max_items: int) -> dict[str, Any]:
        return {
            "searchQueries": queries,
            "maxPlacesPerQuery": per_query,
            "maxItems": max(1, max_items // (len(queries) * per_query)),  # reviews per place
            "language": "ro",
            "region": "RO",
            "reviewsOrigin": "google",
            "sort": "newest",
            "dateNewerThan": since.date().isoformat(),
            "onlyWithText": True,  # star-only ratings have no text to analyse and are billed
            "includePlaceDetails": True,
            "includeAuthorDetails": False,  # +$0.0005 per author, and personal data
            "resolveEditedDates": False,
            "countAllReviews": False,  # +$0.08 per place
            "downloadImages": False,
            "excludeEmptyFields": True,
        }

    return ActorSpec(
        actor=MAIN_ACTOR,
        build_input=build_input,
        start_fee_usd=_price(config, MAIN_ACTOR, "start_usd", 0.005),
        unit_prices_usd=(_price(config, MAIN_ACTOR, "per_review_usd", 0.0005),),
        private_fields=_private,
    )


def fallback_spec(config: dict[str, Any], since: datetime, county: str) -> ActorSpec:
    queries = queries_for(config, county)
    per_query = int(config.get("places_per_query", 2))

    def build_input(max_items: int) -> dict[str, Any]:
        return {
            "startUrls": [{"url": "https://www.google.com/maps/search/" + q.replace(" ", "+") + "?hl=ro"} for q in queries],
            "maxReviews": max(1, max_items // (len(queries) * per_query)),
            "reviewsSort": "newest",
            "reviewsStartDate": since.date().isoformat(),
            "language": "ro",
            "reviewsOrigin": "google",
        }

    return ActorSpec(
        actor=FALLBACK_ACTOR,
        build_input=build_input,
        start_fee_usd=_price(config, FALLBACK_ACTOR, "start_usd", 0.00005),
        unit_prices_usd=(_price(config, FALLBACK_ACTOR, "per_review_usd", 0.0006),),
        private_fields=_private,
    )


def spec_for(actor: str, config: dict[str, Any], since: datetime, county: str) -> ActorSpec:
    """The input of each actor is different, so the spec follows the actor NAME given in the config.

    `actor` / `fallback_actor` in sources.yaml can therefore be swapped: memo23 limits non-paying Apify
    accounts to 30 items and one search per run (seen live on 2026-12-09), compass does not.
    """
    build = fallback_spec if actor == FALLBACK_ACTOR else main_spec
    return build(config, since, county)


class GoogleMapsCollector(ApifyCollector):
    source = "google_maps"

    def counties(self) -> list[str]:
        codes = self.config.get("only_counties") or list(_geo()[1])
        return [c for c in codes if c in _geo()[1]]

    def plan(self, since: datetime, max_items: int):
        counties = self.counties()
        per_county = max(1, max_items // len(counties))
        main = self.config.get("actor", MAIN_ACTOR)
        fallback = self.config.get("fallback_actor")
        plan = []
        for code in counties:
            name = county_name(code)
            plan.append((
                spec_for(main, self.config, since, name),
                spec_for(fallback, self.config, since, name) if fallback else None,
                per_county,
                code,
            ))
        return plan

    def map_item(self, spec: ActorSpec, item: ScrubbedItem, since: datetime, context: Any) -> RawMention | None:
        data = item.data
        if data.get("place_found") is False or data.get("placeStatus"):
            return None
        review_id = _first(data, "review_id", "reviewId")
        text = re.sub(r"\s*<br\s*/?>\s*", "\n", str(_first(data, "text", "review_text") or "")).strip()
        if review_id is None or not text:
            return None
        title = str(_first(data, "placeName", "title") or "")
        brands = brands_in(title) & SHOP_BRANDS
        if len(brands) != 1:  # not an operator shop (or an ambiguous multi-brand name)
            return None
        brand = next(iter(brands))

        country = _first(data, "countryCode")
        if isinstance(country, str) and country.upper() != "RO":
            return None
        address = _first(data, "place_address", "address")
        state = _first(data, "place_state", "state")
        city = _first(data, "place_city", "city")
        county = resolve_county(state, address, city)
        if county is None and isinstance(context, str):
            # The address did not resolve (seen live: city "IuliusMall"). Every run searches one county,
            # so the shop is taken to be in the county that was searched.
            county = context

        now = parse_time(_first(data, "scrapedAt")) or datetime.now(timezone.utc)
        created = parse_time(_first(data, "publishedAtDate"))
        estimated = False
        if created is None:  # only the relative label ("acum 3 luni"): approximate, flagged
            created = relative_to_datetime(_first(data, "publishAt"), now)
            estimated = True
        elif data.get("published_at_precision") not in (None, "exact"):
            estimated = True  # edited review: the date is the edit's, not the original post's
        if created is None:
            return None
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        if created < since:
            return None

        stars = _first(data, "stars", "review_stars")
        likes = _first(data, "likes_count", "likesCount")
        return RawMention(
            source="google_maps",
            external_id=str(review_id),
            text=text,
            created_at=created,
            created_at_estimated=estimated,
            url=_first(data, "review_url", "reviewUrl"),
            parent_url=_first(data, "url"),
            parent_title=title or None,
            author_id=item.private.get("author_id"),
            rating=float(stars) if isinstance(stars, (int, float)) and not isinstance(stars, bool) else None,
            likes=int(likes) if isinstance(likes, (int, float)) and not isinstance(likes, bool) else None,
            place_county=county,
            place_city=str(city).strip() if isinstance(city, str) and city.strip() else None,
            brand_hint=brand,
            query=_first(data, "searchString"),
            raw={k: v for k, v in data.items() if k in RAW_KEYS},
        )


def build(config: dict[str, Any], client: Any | None = None, spent_usd=None) -> GoogleMapsCollector:
    runner: ApifyRunner = make_runner(config, client=client, spent_usd=spent_usd)
    return GoogleMapsCollector(config, runner)
