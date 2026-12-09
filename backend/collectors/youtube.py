"""YouTube collector (Tier 1): official Data API v3, search -> videos -> comment threads.

Quota (10,000 units/day): `search.list` costs 100 units, `commentThreads.list` costs 1. The number of
queries and pages comes from `config/sources.yaml`; the collector also stops by itself before it would
spend the last `quota_reserve_units` of the day (counted per run, it cannot see usage from other runs).

Romania only: `regionCode=RO`, `relevanceLanguage=ro`. The comment author is passed as `author_id`
(the channel id, hashed by the runner); name, avatar and channel URL are removed from `raw`.
"""

from __future__ import annotations

import html
import json
import logging
import re
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

from collectors import prefilter
from collectors.base import CollectorUnavailable
from db.models import RawMention
from settings import MissingSettingError, settings

logger = logging.getLogger("collectors.youtube")

SEARCH_COST = 100
COMMENTS_COST = 1
# Author fields never stored, not even in raw_json (CLAUDE.md rule 4).
_AUTHOR_FIELDS = ("authorDisplayName", "authorProfileImageUrl", "authorChannelUrl", "authorChannelId")


# Letters of scripts that are not used for Romanian (Cyrillic, Hebrew, Arabic, Indic, Thai, CJK, Hangul).
_FOREIGN_SCRIPT = re.compile(
    "[\u0400-\u052F\u0590-\u08FF\u0900-\u0DFF\u0E00-\u0E7F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]"
)
# A reply starts with the handle of the person it answers ("@name text", sometimes glued: "@name123Text").
_INVISIBLE = "\u200b-\u200d\ufeff"  # zero-width space / joiners, BOM
_LEADING_HANDLES = re.compile(rf"^(?:[\s{_INVISIBLE}]*@\S+)+[\s{_INVISIBLE}]*")
_ZERO_WIDTH = re.compile(f"[{_INVISIBLE}]")


def is_foreign_title(title: str) -> bool:
    """True for a video titled in a non-Latin script: its comments are not Romanian.

    The search is restricted to region RO and language ro, yet "yoxo orange" also returns Orange Morocco
    (first live run: 240 of 500 comments were Arabic). Skipping the video saves its quota and its share of
    the limit; the language pre-filter still decides on every comment that is collected.
    """
    return len(_FOREIGN_SCRIPT.findall(title or "")) >= 2


def clean_comment_text(text: str) -> str:
    """Comment text without the leading @handle(s) of the people it replies to, and without zero-width marks.

    Handles are user names (CLAUDE.md rule 4). When YouTube glues the handle to the first word, that word goes
    with it: there is no way to tell where the handle ends. Handles of people in the middle of the text, phone
    numbers, e-mails and profile links are masked the same way as for Facebook and Instagram.
    """
    from collectors.meta import mask_personal  # here, not at the top: meta pulls in the Apify client

    return mask_personal(_ZERO_WIDTH.sub("", _LEADING_HANDLES.sub("", text or "")).strip())


class QuotaExhausted(Exception):
    """Local quota budget used up, or YouTube answered quotaExceeded."""


def _error_reason(exc: Exception) -> str:
    """`reason` of a googleapiclient HttpError (e.g. commentsDisabled, quotaExceeded), '' if unknown."""
    content = getattr(exc, "content", b"")
    try:
        payload = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content)
        return str(payload["error"]["errors"][0]["reason"])
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return ""


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


class YouTubeCollector:
    source = "youtube"
    est_cost_usd = 0.0  # the API is free within quota

    def __init__(self, config: dict[str, Any], client: Any) -> None:
        self.client = client
        self.queries: list[str] = list(config.get("queries") or [])
        self.region = config.get("region_code", "RO")
        self.language = config.get("relevance_language", "ro")
        self.max_search_pages = int(config.get("max_search_pages", 1))
        self.results_per_page = int(config.get("results_per_page", 25))
        self.max_comment_pages = int(config.get("max_comment_pages_per_video", 3))
        self.max_videos = int(config.get("max_videos", 100))
        self.quota_budget = int(config.get("daily_quota_units", 10_000)) - int(config.get("quota_reserve_units", 500))
        self.units_used = 0

    # -- quota --
    def _spend(self, units: int) -> None:
        if self.units_used + units > self.quota_budget:
            raise QuotaExhausted(f"local quota budget reached ({self.units_used}/{self.quota_budget} units)")
        self.units_used += units

    # -- API calls --
    def _search(self, query: str, page_token: str | None) -> dict[str, Any]:
        self._spend(SEARCH_COST)
        request = self.client.search().list(
            part="snippet",
            q=query,
            type="video",
            regionCode=self.region,
            relevanceLanguage=self.language,
            maxResults=self.results_per_page,
            safeSearch="none",
            pageToken=page_token,
        )
        return request.execute()

    def _comments(self, video_id: str, page_token: str | None) -> dict[str, Any]:
        self._spend(COMMENTS_COST)
        request = self.client.commentThreads().list(
            part="snippet,replies",
            videoId=video_id,
            maxResults=100,
            order="time",
            textFormat="plainText",
            pageToken=page_token,
        )
        return request.execute()

    # -- collection --
    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]:
        produced = 0
        seen_videos: set[str] = set()
        try:
            for query in self.queries:
                for video in self._videos_for_query(query, seen_videos):
                    if len(seen_videos) > self.max_videos:
                        return
                    for mention in self._video_comments(video, query, since):
                        yield mention
                        produced += 1
                        if produced >= limit:
                            return
        except QuotaExhausted as exc:
            logger.warning("stopping YouTube collection: %s", exc)
        finally:
            logger.info("YouTube quota units used in this run: %s", self.units_used)

    def _videos_for_query(self, query: str, seen: set[str]) -> Iterator[dict[str, str]]:
        token: str | None = None
        for _ in range(self.max_search_pages):
            try:
                page = self._search(query, token)
            except QuotaExhausted:
                raise
            except Exception as exc:
                if _error_reason(exc) in ("quotaExceeded", "dailyLimitExceeded"):
                    raise QuotaExhausted(f"YouTube quota exceeded ({_error_reason(exc)})") from exc
                # the client's error text quotes the request URL, which carries the API key
                logger.warning("search failed for %r: %s", query, settings.redact(exc))
                return
            for item in page.get("items", []):
                video_id = (item.get("id") or {}).get("videoId")
                if not video_id or video_id in seen:
                    continue
                title = html.unescape((item.get("snippet") or {}).get("title", ""))  # search titles are HTML-escaped
                if is_foreign_title(title):
                    logger.info("video %s skipped: title in a non-Latin script", video_id)
                    continue
                seen.add(video_id)
                yield {"id": video_id, "title": title}
            token = page.get("nextPageToken")
            if not token:
                return

    def _video_comments(self, video: dict[str, str], query: str, since: datetime) -> Iterator[RawMention]:
        video_id, title = video["id"], video["title"]
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        # A video about exactly one operator gives its brand to comments that never name it.
        title_brands = prefilter.brands_in(title)
        hint = next(iter(title_brands)) if len(title_brands) == 1 else None
        token: str | None = None
        for _ in range(self.max_comment_pages):
            try:
                page = self._comments(video_id, token)
            except QuotaExhausted:
                raise
            except Exception as exc:
                reason = _error_reason(exc)
                if reason in ("quotaExceeded", "dailyLimitExceeded"):
                    raise QuotaExhausted(f"YouTube quota exceeded ({reason})") from exc
                # commentsDisabled, videoNotFound, forbidden ... : skip this video only
                logger.info("comments unavailable for %s (%s)", video_id, reason or type(exc).__name__)
                return
            reached_old = False
            for thread in page.get("items", []):
                top = (thread.get("snippet") or {}).get("topLevelComment") or {}
                reply_count = (thread.get("snippet") or {}).get("totalReplyCount")
                comments = [(top, reply_count)] + [
                    (c, None) for c in ((thread.get("replies") or {}).get("comments") or [])
                ]
                for comment, replies in comments:
                    mention = self._to_mention(comment, replies, video_id, video_url, title, query, hint, since)
                    if mention is None:
                        if comment is top:
                            reached_old = True  # newest-first: an old top-level comment ends the useful part
                        continue
                    yield mention
            token = page.get("nextPageToken")
            if not token or reached_old:
                return

    def _to_mention(
        self,
        comment: dict[str, Any],
        replies: int | None,
        video_id: str,
        video_url: str,
        title: str,
        query: str,
        hint: str | None,
        since: datetime,
    ) -> RawMention | None:
        snippet = comment.get("snippet") or {}
        comment_id, text, published = comment.get("id"), snippet.get("textDisplay"), snippet.get("publishedAt")
        text = clean_comment_text(text) if isinstance(text, str) else text
        if not (comment_id and text and published):
            return None
        created = _parse_time(published)
        if created < since:
            return None
        channel = snippet.get("authorChannelId") or {}
        raw = {k: v for k, v in snippet.items() if k not in _AUTHOR_FIELDS}
        raw["videoId"] = video_id
        return RawMention(
            source="youtube",
            external_id=comment_id,
            text=text,
            created_at=created,
            url=f"{video_url}&lc={comment_id}",
            parent_url=video_url,
            parent_title=title or None,
            author_id=channel.get("value") if isinstance(channel, dict) else None,
            likes=snippet.get("likeCount"),
            replies=replies,
            brand_hint=hint,
            query=query,
            raw=raw,
        )


def build(config: dict[str, Any]) -> YouTubeCollector:
    try:
        key = settings.require("youtube_api_key")
    except MissingSettingError as exc:
        raise CollectorUnavailable(str(exc)) from exc
    from googleapiclient.discovery import build as build_client

    return YouTubeCollector(config, build_client("youtube", "v3", developerKey=key, cache_discovery=False))
