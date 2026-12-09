"""Trustpilot collector (Tier 1) through Apify actors only.

Main actor `automation-lab/trustpilot`, fallback `blackfalcondata/trustpilot-reviews-scraper`.
One actor run per verified company page, so every review gets the brand of the page it came from
(`brand_hint`): reviews rarely name the operator (docs/ARHITECTURE.md §4) and the items carry no
reliable company field. Company pages marked `verified: false` in `sources.yaml` are skipped.

Only Romanian reviews of Romanian reviewers: `languages: ["ro"]`, plus the reviewer country is
checked here (`RO`) when the item has one.

Output shapes:
* main (schema read 2026-12-09): `reviewId`, `authorName`, `rating`, `title`, `text`, `publishedDate`,
  `country`, `language`, `verificationLevel`, `reviewUrl`.
* fallback (output schema not declared in the Store): mapped tolerantly (`id`/`reviewId`,
  `date`/`publishedDate`, nested `reviewer`/`consumer`, `rating`/`stars` ...); confirm on the first live probe.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from collectors.apify import (
    ActorSpec,
    ApifyCollector,
    ApifyRunner,
    ScrubbedItem,
    make_runner,
    parse_time,
)
from collectors.base import CollectorUnavailable
from db.models import RawMention

logger = logging.getLogger("collectors.trustpilot")

MAIN_ACTOR = "automation-lab/trustpilot"
FALLBACK_ACTOR = "blackfalcondata/trustpilot-reviews-scraper"


def _price(config: dict[str, Any], actor: str, key: str, default: float) -> float:
    return float(((config.get("pricing") or {}).get(actor) or {}).get(key, default))


def active_companies(config: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in config.get("companies") or [] if c.get("verified") is True and c.get("domain")]


_RO_COUNTRY = {"RO", "ROU", "ROMANIA", "ROMÂNIA"}
_RO_LANGUAGE = {"ro", "ron", "rum", "romanian", "română", "romana", "ro-ro"}


def _company_url(company: dict[str, Any]) -> str:
    return company.get("url") or f"https://www.trustpilot.com/review/{company['domain']}"


def _first(item: dict[str, Any], *names: str) -> Any:
    return next((item[n] for n in names if item.get(n) not in (None, "")), None)


def _nested(item: dict[str, Any], *parents: str) -> dict[str, Any]:
    for name in parents:
        if isinstance(item.get(name), dict):
            return item[name]
    return {}


def _private(item: dict[str, Any]) -> dict[str, Any]:
    """Author id (hash input only) and reviewer country, read before the item is scrubbed."""
    person = _nested(item, "reviewer", "consumer", "author")
    author = _first(item, "consumerId", "reviewerId", "authorId") or _first(person, "id", "consumerId") \
        or _first(item, "authorName", "reviewerName") or _first(person, "name", "displayName")
    country = _first(item, "country", "reviewerCountry", "countryOfReviewer") or _first(person, "countryCode", "country")
    return {"author_id": str(author) if author is not None else None, "country": country}


def main_spec(config: dict[str, Any], since: datetime, company: dict[str, Any]) -> ActorSpec:
    def build_input(max_items: int) -> dict[str, Any]:
        return {
            "companyUrls": [_company_url(company)],
            "maxReviewsPerCompany": max_items,
            "languages": ["ro"],
            "sort": "recency",
            "publishedAfter": (since - timedelta(days=1)).date().isoformat(),  # the actor's bound is strict
            "includeCompanyInfo": False,
            "incremental": False,
            "withReplies": False,
        }

    return ActorSpec(
        actor=config.get("actor", MAIN_ACTOR),
        build_input=build_input,
        start_fee_usd=_price(config, MAIN_ACTOR, "start_usd", 0.005),
        unit_prices_usd=(_price(config, MAIN_ACTOR, "per_review_usd", 0.000575),),
        private_fields=_private,
    )


def fallback_spec(config: dict[str, Any], since: datetime, company: dict[str, Any]) -> ActorSpec:
    def build_input(max_items: int) -> dict[str, Any]:
        days = max(1, (datetime.now(timezone.utc) - since).days + 1)
        return {
            "mode": "reviews",
            "companyDomains": [company["domain"]],
            "maxResults": max_items,
            "languages": ["ro"],
            "countryOfReviewer": "RO",
            "sort": "recency",
            "lookbackDays": days,
            "includeCompanyInfo": False,
            "compact": True,
            "incrementalMode": False,
        }

    return ActorSpec(
        actor=config.get("fallback_actor", FALLBACK_ACTOR),
        build_input=build_input,
        start_fee_usd=_price(config, FALLBACK_ACTOR, "start_usd", 0.005),
        unit_prices_usd=(_price(config, FALLBACK_ACTOR, "per_result_usd", 0.00025),),
        private_fields=_private,
    )


class TrustpilotCollector(ApifyCollector):
    source = "trustpilot"

    def plan(self, since: datetime, max_items: int):
        companies = active_companies(self.config)
        per_company = max(1, max_items // len(companies))
        fallback = bool(self.config.get("fallback_actor"))
        return [
            (
                main_spec(self.config, since, c),
                fallback_spec(self.config, since, c) if fallback else None,
                per_company,
                c,
            )
            for c in companies
        ]

    def map_item(self, spec: ActorSpec, item: ScrubbedItem, since: datetime, context: Any) -> RawMention | None:
        data, company = item.data, context
        review_id = _first(data, "reviewId", "id", "review_id")
        if review_id is None:
            logger.info("trustpilot: review without an id skipped")
            return None
        country = item.private.get("country")
        if isinstance(country, str) and country.strip() and country.strip().upper() not in _RO_COUNTRY:
            return None
        language = data.get("language")
        if isinstance(language, str) and language.strip() and language.strip().lower() not in _RO_LANGUAGE:
            return None
        title, body = (data.get("title") or "").strip(), (data.get("text") or data.get("content") or "").strip()
        text = "\n".join(part for part in (title, body) if part)
        created = parse_time(
            _first(data, "publishedDate", "date", "createdAt", "publishedAt")
            or _first(_nested(data, "dates"), "publishedDate", "publishedAt")
        )
        if created is not None and since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        if not text or created is None or created < since:
            return None
        rating = _first(data, "rating", "stars")
        return RawMention(
            source="trustpilot",
            external_id=str(review_id),
            text=text,
            created_at=created,
            url=_first(data, "reviewUrl", "url"),
            parent_url=_company_url(company),
            parent_title=company.get("name") or company["domain"],
            author_id=item.private.get("author_id"),
            rating=float(rating) if isinstance(rating, (int, float)) and not isinstance(rating, bool) else None,
            brand_hint=company.get("brand_hint"),
            raw=data,
        )


def build(config: dict[str, Any], client: Any | None = None, spent_usd=None) -> TrustpilotCollector:
    runner: ApifyRunner = make_runner(config, client=client, spent_usd=spent_usd)
    if not active_companies(config):
        raise CollectorUnavailable("trustpilot: no company page with `verified: true` in config/sources.yaml")
    return TrustpilotCollector(config, runner)
