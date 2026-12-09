"""Instagram collector (Tier 1): comments on the operators' official accounts, through Apify actors only.

How it works (two stages, split between brands, personal data): `collectors/meta.py`.

Actors (Apify Store prices read, the main ones run live on a FREE account on 2026-12-09):
* posts:    `apify/instagram-post-scraper` (basic data, $1.70 per 1,000), fallback `apify/instagram-scraper`.
            Posts shared with an influencer belong to the influencer's account and are left out.
* comments: `automly/instagram-comments-scraper` ($0.40 per 1,000), fallback `apify/instagram-comment-scraper`
            ($2.60 per 1,000; the official actors give a free account one page, about 15 comments, per post).
            `scrapesmith/instagram-comments-scraper` was rejected: 10 results per run on a free account.
"""

from __future__ import annotations

import re
from typing import Any

from collectors.apify import ActorSpec, ApifyRunner, ScrubbedItem, as_int, make_runner, parse_time
from collectors.meta import MetaCollector, first, price

POSTS_ACTOR = "apify/instagram-post-scraper"
POSTS_FALLBACK = "apify/instagram-scraper"
MAIN_ACTOR = "automly/instagram-comments-scraper"
FALLBACK_ACTOR = "apify/instagram-comment-scraper"

RAW_KEYS = frozenset({
    "id", "postUrl", "postShortCode", "postId", "createdAt", "timestamp", "likes", "likesCount", "repliesCount",
    "commentUrl",
})
_SHORTCODE = re.compile(r"/(?:p|reel|reels|tv)/([\w-]+)")


def _page_private(item: dict[str, Any]) -> dict[str, Any]:
    """Handle and id of the account that posted (the operator): the scrub removes every `owner*` key."""
    return {"handle": item.get("ownerUsername"), "page_ids": [item.get("ownerId"), item.get("ownerUsername")]}


def _author_private(item: dict[str, Any]) -> dict[str, Any]:
    """The commenter's id (hash input only) and the keys that may match an official account."""
    owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    handle = item.get("ownerUsername") or owner.get("username")
    author_id = item.get("ownerId") or owner.get("id") or handle
    return {"author_id": str(author_id) if author_id else None, "author_keys": [author_id, handle]}


class InstagramCollector(MetaCollector):
    source = "instagram"
    raw_keys = RAW_KEYS

    def post_key(self, url: str) -> str:
        match = _SHORTCODE.search(url)  # /p/<code>/ and /reel/<code>/ are the same post
        return match.group(1) if match else super().post_key(url)

    def _spec(self, actor: str, actor_input: dict[str, Any], private_fields) -> ActorSpec:
        return ActorSpec(
            actor=actor,
            build_input=lambda _max: actor_input,
            start_fee_usd=price(self.config, actor, "start_usd"),
            unit_prices_usd=(price(self.config, actor, "per_result_usd"),),
            private_fields=private_fields,
        )

    def posts_spec(self, actor: str, pages: list[dict[str, Any]], per_page: int) -> ActorSpec:
        urls = [p["url"] for p in pages]
        if actor == POSTS_FALLBACK:
            actor_input: dict[str, Any] = {"directUrls": urls, "resultsType": "posts", "resultsLimit": per_page}
        else:
            actor_input = {"username": urls, "resultsLimit": per_page, "skipPinnedPosts": False,
                           "dataDetailLevel": "basicData"}
        return self._spec(actor, actor_input, _page_private)

    def comments_spec(self, actor: str, urls: list[str], per_post: int) -> ActorSpec:
        if actor == FALLBACK_ACTOR:
            actor_input: dict[str, Any] = {"directUrls": urls, "resultsLimit": per_post}
        else:
            actor_input = {"postUrls": urls, "resultsPerPost": per_post, "includeCommenterProfiles": False}
        return self._spec(actor, actor_input, _author_private)

    def read_post(self, item: ScrubbedItem) -> dict[str, Any]:
        data = item.data
        return {
            "url": data.get("url"),
            "text": str(data.get("caption") or ""),
            "created": parse_time(data.get("timestamp")),
            "comments": as_int(data.get("commentsCount")) or 0,
            "handles": [data.get("inputUrl"), item.private.get("handle")],
        }

    def read_comment(self, item: ScrubbedItem) -> dict[str, Any]:
        data = item.data
        post_url, comment_id = data.get("postUrl"), data.get("id")
        match = _SHORTCODE.search(str(post_url or ""))
        url = f"https://www.instagram.com/p/{match.group(1)}/c/{comment_id}/" if match and comment_id else post_url
        return {
            "external_id": comment_id,
            "text": data.get("text"),
            "created": parse_time(first(data, "createdAt", "timestamp")),
            "url": url,
            "post_url": post_url,
            "likes": as_int(first(data, "likes", "likesCount")),
            "replies": as_int(data.get("repliesCount")),
        }


def build(config: dict[str, Any], client: Any | None = None, spent_usd=None) -> InstagramCollector:
    runner: ApifyRunner = make_runner(config, client=client, spent_usd=spent_usd)
    return InstagramCollector(config, runner)
