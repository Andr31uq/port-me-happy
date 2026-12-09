"""Pre-filter (docs/ARHITECTURE.md §4): decides which mentions are worth sending to Claude.

A mention is a candidate when (1) a brand alias occurs in the text or the collector set `brand_hint`,
(2) the language is Romanian, (3) the text has at least 15 characters. Everything else is `skipped`
with a reason, so `pending` always means "to be analysed".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import yaml
from langdetect import DetectorFactory, detect_langs
from langdetect.lang_detect_exception import LangDetectException

from db.db import normalize_text
from settings import CONFIG_DIR

MIN_CHARS = 15
# langdetect is non-deterministic unless seeded; it also gets confused by Romanian written
# without diacritics (very common on forums), so Romanian is accepted when it is among the likely
# languages, not only the top one.
DetectorFactory.seed = 0
RO_MIN_PROB = 0.25

_URL = re.compile(r"https?://\S+")


@lru_cache(maxsize=1)
def _alias_map() -> dict[str, str]:
    """Normalised alias -> brand key (orange, yoxo, digi, vodafone, telekom)."""
    brands = yaml.safe_load((CONFIG_DIR / "brands.yaml").read_text(encoding="utf-8"))["brands"]
    return {normalize_text(a): key for key, b in brands.items() for a in b["aliases"]}


@lru_cache(maxsize=1)
def _brand_regex() -> re.Pattern[str]:
    # longest first, word boundaries on both sides, on diacritics-free lowercase text
    alternation = "|".join(re.escape(a) for a in sorted(_alias_map(), key=len, reverse=True))
    return re.compile(rf"(?<![a-z0-9])(?:{alternation})(?![a-z0-9])")


def brands_in(text: str) -> set[str]:
    """Brand keys whose alias occurs in the text."""
    aliases = _alias_map()
    return {aliases[m.group(0)] for m in _brand_regex().finditer(normalize_text(text))}


def mentions_brand(text: str) -> bool:
    return _brand_regex().search(normalize_text(text)) is not None


def detect_language(text: str) -> str | None:
    """Language code used for the Romanian check, or None when it cannot be determined.

    Returns 'ro' whenever Romanian is a likely reading of the text, otherwise the top guess.
    """
    cleaned = _URL.sub(" ", text)
    try:
        ranked = detect_langs(cleaned)
    except LangDetectException:
        return None
    if not ranked:
        return None
    for guess in ranked:
        if guess.lang == "ro" and guess.prob >= RO_MIN_PROB:
            return "ro"
    # Short, diacritic-less Romanian ("La fel si la mine, doar in browser.") is often read as it/tl/es.
    if _looks_romanian(cleaned):
        return "ro"
    return ranked[0].lang


# Common Romanian words that are not common in English/Italian/Spanish/French once diacritics are stripped.
_RO_WORDS = frozenset(
    """si sa nu cu pe din sunt fie acum doar foarte mine tine nici deja daca cand cum unde imi iti fost fara
    dupa ieri azi multumesc salut buna mersi abonament factura fel fii sanatos astept eu asa tot toate toti
    ceva nimic multe mult putin inca iar sau apoi atunci aici acolo acesta aceasta asta vreau poti poate
    trebuie merge merg lucreaza functioneaza problema probleme semnal retea pentru care este am ai prost saptamana saptamani zile luna deloc bun buni oferta oferte clienti client
    telefon cartela portare preturi pret scump ieftin""".split()
)
_WORD = re.compile(r"[a-z0-9-]+")


def _looks_romanian(text: str) -> bool:
    tokens = _WORD.findall(normalize_text(text))
    if not tokens:
        return False
    hits = sum(1 for t in tokens if t in _RO_WORDS)
    return hits >= 2 and hits / len(tokens) >= 0.2


@dataclass(frozen=True)
class PrefilterResult:
    lang: str | None
    is_candidate: bool
    skip_reason: str | None  # too_short | not_romanian | no_brand (duplicate is decided by the runner)


def evaluate(text: str, brand_hint: str | None = None) -> PrefilterResult:
    """Apply the three conditions. Order of reasons: too_short, not_romanian, no_brand."""
    long_enough = len(text.strip()) >= MIN_CHARS
    lang = detect_language(text) if long_enough else None
    if not long_enough:
        return PrefilterResult(lang, False, "too_short")
    if lang != "ro":
        return PrefilterResult(lang, False, "not_romanian")
    if not (brand_hint or mentions_brand(text)):
        return PrefilterResult(lang, False, "no_brand")
    return PrefilterResult(lang, True, None)
