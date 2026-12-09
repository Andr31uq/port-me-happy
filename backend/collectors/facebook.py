"""Facebook collector (Tier 1): comments on the operators' official pages, through Apify actors only.

How it works (two stages, split between brands, personal data): `collectors/meta.py`.

Actors (Apify Store prices read and all but the last one run live on a FREE account on 2026-12-09):
* posts:    `alfalfa/facebook-posts-scraper` ($2 per 1,000), fallback `apify/facebook-posts-scraper` ($5; same
            input and field names, and the same posts and comment counts in the probes). The date filter is not
            used: the official actor bills it per post, and the window is checked here for free.
* comments: `thedoor/facebook-comment-scraper` ($0.25 per 1,000), fallback `apify/facebook-comments-scraper`
            ($2.50 per 1,000, not run live). Only top-level comments: many replies are the operator's, and a
            reply starts with the name of the person it answers, which would end up in the `text` column.
"""

from __future__ import annotations

import re
from typing import Any

from collectors.apify import ActorSpec, ApifyRunner, ScrubbedItem, as_int, make_runner, parse_time
from collectors.meta import MetaCollector, first, price

POSTS_ACTOR = "alfalfa/facebook-posts-scraper"
POSTS_FALLBACK = "apify/facebook-posts-scraper"
MAIN_ACTOR = "thedoor/facebook-comment-scraper"
FALLBACK_ACTOR = "apify/facebook-comments-scraper"

RAW_KEYS = frozenset({
    "id", "commentId", "post_url", "facebookUrl", "comment_url", "commentUrl", "timestamp", "comment_time", "date",
    "reactions_count", "reaction_types", "likesCount", "replies_count", "commentsCount", "is_reply", "depth",
    "threadingDepth",
})
_COMMENT_ID = re.compile(r"[?&](reply_comment_id|comment_id)=(\d+)")


def _page_private(item: dict[str, Any]) -> dict[str, Any]:
    """Ids of the page that posted (not a person): used to drop the operator's own comments."""
    owner = item.get("user") if isinstance(item.get("user"), dict) else {}
    return {"page_ids": [owner.get("id"), item.get("facebookId")]}


def _author_private(item: dict[str, Any]) -> dict[str, Any]:
    """The commenter's id (hash input only) and the keys that may match an official page."""
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    profile = first(item, "author_profile_url", "profileUrl") or author.get("url")
    author_id = first(item, "author_id", "profileId") or author.get("id") or (profile if isinstance(profile, str) else None)
    return {
        "author_id": str(author_id) if author_id else None,
        "author_keys": [author_id, MetaCollector.handle_of(profile) if isinstance(profile, str) else None],
    }


def _comment_id(url: Any, own_id: Any) -> str | None:
    """Facebook's numeric comment id. Both actors have it in the link; only one also as `id`."""
    ids = dict(_COMMENT_ID.findall(str(url or "")))
    return ids.get("reply_comment_id") or ids.get("comment_id") or (str(own_id) if own_id else None)


class FacebookCollector(MetaCollector):
    source = "facebook"
    raw_keys = RAW_KEYS

    def _spec(self, actor: str, build_input, private_fields) -> ActorSpec:
        return ActorSpec(
            actor=actor,
            build_input=build_input,
            start_fee_usd=price(self.config, actor, "start_usd"),
            unit_prices_usd=(price(self.config, actor, "per_result_usd"),),
            private_fields=private_fields,
        )

    def posts_spec(self, actor: str, pages: list[dict[str, Any]], per_page: int) -> ActorSpec:
        return self._spec(
            actor,
            lambda _max: {"startUrls": [{"url": p["url"]} for p in pages], "resultsLimit": per_page, "captionText": False},
            _page_private,
        )

    def comments_spec(self, actor: str, urls: list[str], per_post: int) -> ActorSpec:
        # the two actors take different inputs, so the input follows the actor name of sources.yaml
        if actor == FALLBACK_ACTOR:
            actor_input: dict[str, Any] = {
                "startUrls": [{"url": u} for u in urls],
                "resultsLimit": per_post,
                "includeNestedComments": False,
                "viewOption": "RANKED_UNFILTERED",
            }
        else:
            actor_input = {
                "postUrls": urls,
                "targetComments": per_post,
                "orderingMode": "ALL",
                "includeReplies": False,
                "includeReactions": True,
            }
        return self._spec(actor, lambda _max: actor_input, _author_private)

    def read_post(self, item: ScrubbedItem) -> dict[str, Any]:
        data = item.data
        return {
            "url": first(data, "topLevelUrl", "url"),
            "text": str(data.get("text") or ""),
            "created": parse_time(first(data, "time", "timestamp")),
            # the official actor leaves the field out when there are none (live probe: 7 such posts, all empty)
            "comments": as_int(data.get("comments")) or 0,
            "handles": [data.get("inputUrl"), data.get("facebookUrl"), data.get("pageName")],
        }

    def read_comment(self, item: ScrubbedItem) -> dict[str, Any]:
        data = item.data
        url = first(data, "comment_url", "commentUrl")
        likes = first(data, "reactions_count", "likesCount")
        return {
            "external_id": _comment_id(url, data.get("id")),
            "text": data.get("text"),
            "created": parse_time(first(data, "comment_time", "date", "timestamp")),
            "url": url,
            "post_url": first(data, "post_url", "facebookUrl"),
            "likes": int(likes) if isinstance(likes, str) and likes.isdigit() else as_int(likes),
            "replies": as_int(first(data, "replies_count", "commentsCount")),
        }


def build(config: dict[str, Any], client: Any | None = None, spent_usd=None) -> FacebookCollector:
    runner: ApifyRunner = make_runner(config, client=client, spent_usd=spent_usd)
    return FacebookCollector(config, runner)
