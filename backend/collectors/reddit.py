"""Reddit collector (Tier 1) through Apify actors only (no own Reddit account, RISKS R-01).

Main actor `automation-lab/reddit-scraper`, fallback `harshmaur/reddit-scraper`. One actor run per
collection: the search URLs (one per query and subreddit) go in `urls` / `startUrls`, so the start fee
is paid once. A post is one mention (title + body) and so is every comment.

Output shapes (Apify Store schemas, read 2026-12-09):
* main:     one row per post/comment with `type` (post|comment|target-status|...), `author` (username),
            `title`, `body`, `score`, `numComments`, `postTitle`, `createdAt`, `url`; no record id,
            so it is derived from `url` (`.../comments/<post>/<slug>/<comment>/`).
* fallback: `dataType` (post|comment|community|user_profile), `id` (`t3_...` for posts, plain for
            comments), `postUrl`/`url`, `title`, `body`, `authorName`, `authorId`, `upVotes`/`score`,
            `commentsCount`, `createdAt`/`commentCreatedAt`, `postTitle`, `over18`, `removalStatus`.
External ids are normalised to `t3_<id>` (post) and `t1_<id>` (comment) so both actors give the same id.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus

from collectors import prefilter
from collectors.apify import (
    ActorSpec,
    ApifyCollector,
    ApifyRunner,
    ScrubbedItem,
    as_int,
    make_runner,
    parse_time,
)
from db.models import RawMention

logger = logging.getLogger("collectors.reddit")

MAIN_ACTOR = "automation-lab/reddit-scraper"
FALLBACK_ACTOR = "harshmaur/reddit-scraper"
_REMOVED_BODIES = {"[deleted]", "[removed]"}
_BOTS = {"automoderator"}
_COMMENT_URL = re.compile(r"/comments/(?P<post>[a-z0-9]+)(?:/(?P<slug>[^/?#]*))?(?:/(?P<comment>[a-z0-9]+))?", re.IGNORECASE)


def _price(config: dict[str, Any], actor: str, key: str, default: float) -> float:
    return float(((config.get("pricing") or {}).get(actor) or {}).get(key, default))


def search_urls(config: dict[str, Any]) -> list[str]:
    """One Reddit search URL per query and subreddit (queries outermost, so a small cap still spreads)."""
    time_filter = config.get("time_filter", "year")
    return [
        f"https://www.reddit.com/r/{sub}/search/?q={quote_plus(query)}&restrict_sr=1&sort=new&t={time_filter}"
        for query in config.get("queries") or []
        for sub in config.get("subreddits") or []
    ]


def per_url_limits(config: dict[str, Any], max_items: int) -> tuple[int, int]:
    """(posts per URL, comments per post) so that all URLs together stay within `max_items` rows.

    Without this, the first search URL could fill the whole cap and later brands would be missing.
    """
    urls = max(1, len(search_urls(config)))
    per_url = max(1, max_items // urls)
    posts = max(1, min(int(config.get("posts_per_query", 25)), per_url // 4 or 1))
    wanted = int(config.get("comments_per_post", 30)) if config.get("include_comments", True) else 0
    comments = max(0, min(wanted, per_url // posts - 1))
    return posts, comments


def _real_author(value: Any) -> str | None:
    """Author handle to hash, or None for deleted/unknown authors (they must not collapse into one author)."""
    if not isinstance(value, str) or value.strip().lower() in ("", "[deleted]", "[removed]", "deleted", "none"):
        return None
    return value


def _main_private(item: dict[str, Any]) -> dict[str, Any]:
    author = item.get("author")
    return {"author_id": _real_author(author)}


def _fallback_private(item: dict[str, Any]) -> dict[str, Any]:
    author = item.get("authorId") or item.get("authorName")
    name = item.get("authorName") or item.get("authorId") or ""
    return {"author_id": _real_author(author), "author_name": name}


def main_spec(config: dict[str, Any], since: datetime) -> ActorSpec:
    post, comment = (
        _price(config, MAIN_ACTOR, "per_post_usd", 0.00115),
        _price(config, MAIN_ACTOR, "per_comment_usd", 0.00075),
    )

    def build_input(max_items: int) -> dict[str, Any]:
        posts, comments = per_url_limits(config, max_items)
        return {
            "urls": search_urls(config),
            "sort": config.get("sort", "new"),
            "timeFilter": config.get("time_filter", "year"),
            "maxPostsPerSource": posts,
            # with no room for comments the switch goes off: a 0 limit could mean "unlimited" to the actor
            "includeComments": bool(config.get("include_comments", True)) and comments > 0,
            "maxCommentsPerPost": comments,
            "commentDepth": int(config.get("comment_depth", 2)),
            "postedAfter": since.date().isoformat(),
            "includeNsfw": False,
            "deduplicatePosts": True,
            "outputFormat": "default",
        }

    return ActorSpec(
        actor=config.get("actor", MAIN_ACTOR),
        build_input=build_input,
        start_fee_usd=_price(config, MAIN_ACTOR, "start_usd", 0.003),
        unit_prices_usd=(post, comment),
        private_fields=_main_private,
        price_of=lambda item: comment if item.get("type") == "comment" else post,
    )


def fallback_spec(config: dict[str, Any], since: datetime) -> ActorSpec:
    result = _price(config, FALLBACK_ACTOR, "per_result_usd", 0.002)

    def build_input(max_items: int) -> dict[str, Any]:
        posts, comments = per_url_limits(config, max_items)
        return {
            "startUrls": [{"url": url} for url in search_urls(config)],
            "searchPosts": True,
            "searchComments": False,
            "searchCommunities": False,
            "searchSort": config.get("sort", "new"),
            "searchTime": config.get("time_filter", "year"),
            "crawlCommentsPerPost": bool(config.get("include_comments", True)) and comments > 0,
            "maxPostsCount": posts,
            "maxCommentsPerPost": comments,
            "maxCommentsCount": max_items,
            "postedAfter": since.date().isoformat(),
            "includeNSFW": False,
        }

    return ActorSpec(
        actor=config.get("fallback_actor", FALLBACK_ACTOR),
        build_input=build_input,
        start_fee_usd=_price(config, FALLBACK_ACTOR, "start_usd", 0.02),
        unit_prices_usd=(result,),
        private_fields=_fallback_private,
    )


def _is_removed(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        return bool(v) and not v.startswith(("not", "un", "none")) and ("remov" in v or "delet" in v)
    return False


def _clean_body(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    body = value.strip()
    return "" if body.lower() in _REMOVED_BODIES else body


def _url_ids(url: str | None) -> tuple[str | None, str | None, str | None]:
    """(post id, comment id, post URL) from a Reddit permalink; Nones when it is not one."""
    match = _COMMENT_URL.search(url or "")
    if not match or not url:
        return None, None, None
    base = url[: match.end("post")]
    # `/comments/<post>/comment/<id>/` is the permalink form without a title slug: "comment" is not a slug
    if match["slug"] and not (match["slug"].lower() == "comment" and match["comment"]):
        base = url[: match.end("slug")]
    return match["post"], match["comment"], base.rstrip("/") + "/"


def _hint(title: str | None) -> str | None:
    brands = prefilter.brands_in(title or "")
    return next(iter(brands)) if len(brands) == 1 else None


def _flag(item: dict[str, Any], *names: str) -> bool:
    return any(item.get(n) is True for n in names)


class RedditCollector(ApifyCollector):
    source = "reddit"

    def plan(self, since: datetime, max_items: int):
        if not search_urls(self.config):
            raise ValueError("reddit: `queries` and `subreddits` must not be empty in sources.yaml")
        fallback = fallback_spec(self.config, since) if self.config.get("fallback_actor") else None
        return [(main_spec(self.config, since), fallback, max_items, None)]

    def map_item(self, spec: ActorSpec, item: ScrubbedItem, since: datetime, context: Any) -> RawMention | None:
        data = item.data
        if "dataType" in data or spec.actor == self.config.get("fallback_actor", FALLBACK_ACTOR):
            return self._map_fallback(data, item.private, since)
        return self._map_main(data, item.private, since)

    # -- main actor --
    def _map_main(self, data: dict[str, Any], private: dict[str, Any], since: datetime) -> RawMention | None:
        kind = data.get("type")
        if kind not in ("post", "comment"):  # target-status, community, user ...
            return None
        if _flag(data, "over18", "isNsfw", "isNSFW", "nsfw", "over_18"):
            return None
        author_id = private.get("author_id")
        if isinstance(author_id, str) and author_id.lower() in _BOTS:
            return None
        # Live output (probe of 2026-12-09): posts carry `permalink` = `url` = `link` and the body in
        # `selfText`; comments carry only `permalink` (no `url`), plus their own `id` and `postId`.
        # For a link post `url` can be the linked page, so the permalink is read first.
        url = data.get("permalink") or data.get("url") or data.get("link")
        post_id, comment_id, post_url = _url_ids(url)
        own_id = str(data.get("id") or "").strip()
        if kind == "post":
            post_id = post_id or own_id.removeprefix("t3_") or None
            body = _clean_body(data.get("body") or data.get("selfText") or data.get("selftext") or data.get("text"))
            title = (data.get("title") or "").strip()
            text = "\n\n".join(part for part in (title, body) if part)
            stable = f"t3_{post_id}" if post_id else None
            parent_url, parent_title, hint = None, None, None
            likes, replies = as_int(data.get("score")), as_int(data.get("numComments"))
        else:
            text = _clean_body(data.get("body") or data.get("text"))
            comment_id = own_id.removeprefix("t1_") or comment_id
            stable = f"t1_{comment_id}" if comment_id else None
            parent_url, parent_title = post_url, data.get("postTitle") or None
            hint = _hint(parent_title)
            likes, replies = as_int(data.get("score")), None
        return self._build(stable, text, data.get("createdAt"), since, url, parent_url, parent_title,
                           author_id, likes, replies, hint, data)

    # -- fallback actor --
    def _map_fallback(self, data: dict[str, Any], private: dict[str, Any], since: datetime) -> RawMention | None:
        kind = data.get("dataType")
        if kind not in ("post", "comment"):
            return None
        if _flag(data, "over18", "isNsfw", "nsfw") or _is_removed(data.get("removalStatus")):
            return None
        if str(private.get("author_name") or "").lower() in _BOTS:
            return None
        raw_id = str(data.get("parsedId") or data.get("id") or "")
        if kind == "post":
            body = _clean_body(data.get("body"))
            title = (data.get("title") or "").strip()
            text = "\n\n".join(part for part in (title, body) if part)
            stable = f"t3_{raw_id.removeprefix('t3_')}" if raw_id else None
            url = data.get("postUrl") or data.get("url")
            parent_url, parent_title, hint = None, None, None
            likes = as_int(data.get("score") if data.get("score") is not None else data.get("upVotes"))
            replies = as_int(data.get("commentsCount"))
            created = data.get("createdAt")
        else:
            text = _clean_body(data.get("body"))
            stable = f"t1_{raw_id.removeprefix('t1_')}" if raw_id else None
            url = data.get("url")
            parent_url = _url_ids(url)[2]
            parent_title = data.get("postTitle") or None
            hint = _hint(parent_title)
            likes = next((as_int(data[k]) for k in ("score", "commentUpVotes", "upVotes") if data.get(k) is not None), None)
            replies = None
            created = data.get("commentCreatedAt") or data.get("createdAt")
        return self._build(stable, text, created, since, url, parent_url, parent_title,
                           private.get("author_id"), likes, replies, hint, data, query=data.get("searchTerm"))

    def _build(self, stable, text, created_raw, since, url, parent_url, parent_title, author_id, likes, replies,
               hint, data, query=None) -> RawMention | None:
        if not stable or not text:
            if not stable:
                logger.info("reddit: item without a stable id skipped (%s)", url)
            return None
        created = parse_time(created_raw)
        if created is not None and since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        if created is None or created < since:
            return None
        return RawMention(
            source="reddit",
            external_id=stable,
            text=text,
            created_at=created,
            url=url,
            parent_url=parent_url,
            parent_title=parent_title,
            author_id=author_id,
            likes=likes,
            replies=replies,
            brand_hint=hint,
            query=query if isinstance(query, str) else None,
            raw=data,
        )


def build(config: dict[str, Any], client: Any | None = None, spent_usd=None) -> RedditCollector:
    runner: ApifyRunner = make_runner(config, client=client, spent_usd=spent_usd)
    return RedditCollector(config, runner)
