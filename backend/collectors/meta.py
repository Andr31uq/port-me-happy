"""Shared by the Facebook and Instagram collectors: public comments under the recent posts of the operators'
official pages, through Apify actors only (no own account, CLAUDE.md rule 5).

Two stages, both billed and both logged in `collection_runs` (the runner sums every actor run):
1. ONE run lists the recent posts of all official pages (`posts_per_page` each). Posts are not mentions.
2. ONE run per brand reads the comments of the posts worth paying for: inside the time window, with
   comments, not a contest (RISKS R-04). `--limit` is split evenly between brands by the number of comments
   their posts really have, so a quiet page leaves its share to the others.

Every comment takes the brand of the page it was written on (`brand_hint`). Comments written by the pages
themselves are dropped: they are the operator's voice, not the customer's.

Personal data: the author id travels only to be hashed, `raw_json` keeps a whitelist of keys, and the text
itself is masked (phone, e-mail, profile link, @handle), because people leave such things under these posts
and, unlike `raw_json`, the text does reach the snapshot.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from collectors.apify import ActorSpec, ApifyCollector, ScrubbedItem
from collectors.prefilter import mentions_brand
from db.db import normalize_text
from db.models import RawMention

logger = logging.getLogger("collectors.meta")

TITLE_CHARS = 150

_CONTEST = re.compile(
    r"\b(?:concurs\w*|castig[ai]\w*|premi(?:u|ul|i|ile|ilor)|tombol[ae]\w*|giveaway|tragere la sorti|extragere\w*)\b"
)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PROFILE_LINK = re.compile(r"(?:https?://)?(?:[\w-]+\.)?(?:facebook|fb|instagram|messenger)\.(?:com|me)/\S+", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:(?:\+|00)?40|0)[\s.\-]?[237]\d(?:[\s.\-]?\d){7}(?!\d)")
_INVISIBLE = re.compile("[​⁠﻿]")  # zero-width characters, they hide duplicates from the text hash
_HANDLE = re.compile(r"(?<!\w)@([A-Za-z0-9._]+)")
# The only handles kept in a text: the operators' own (a comparison often names one). An exact list, because a
# person's handle can contain a brand word ("@digital_dan").
_OPERATOR_HANDLES = frozenset({
    "orange", "orangeromania", "yoxo", "yoxomobile", "digi", "digi.romania", "digipunctro", "vodafone",
    "vodafone.romania", "vodafonero", "telekom", "telekomromania",
})


def first(item: dict[str, Any], *names: str) -> Any:
    return next((item[n] for n in names if item.get(n) not in (None, "", [])), None)


def price(config: dict[str, Any], actor: str, key: str) -> float:
    """Price from `pricing` in sources.yaml; a missing one is a configuration error, never a silent 0."""
    try:
        return float(config["pricing"][actor][key])
    except (KeyError, TypeError) as exc:
        raise ValueError(f"sources.yaml: no pricing.{actor}.{key}") from exc


def mask_personal(text: str) -> str:
    """The comment without phone numbers, e-mails, profile links and handles of people."""
    text = _PROFILE_LINK.sub("[link]", _EMAIL.sub("[email]", text))
    text = _PHONE.sub("[telefon]", text)
    return _HANDLE.sub(_mask_handle, text)


def _mask_handle(match: re.Match[str]) -> str:
    handle = match.group(1).rstrip(".")  # "@digi.romania." ends a sentence
    return match.group(0) if handle.lower() in _OPERATOR_HANDLES else "@utilizator" + match.group(1)[len(handle):]


def is_only_tags(text: str) -> bool:
    """True when the comment only tags people: "@utilizator", or the name Facebook leaves in place of a tag
    ("Prenume Nume"). It has no opinion, and the name would be personal data in the `text` column."""
    words = text.replace("@utilizator", " ").split()
    if not words:
        return True
    if not 2 <= len(words) <= 4 or mentions_brand(text):
        return False
    return all(p[:1].isupper() and p[1:].islower() for w in words for p in w.strip(".,!").split("-"))


def is_contest(text: str) -> bool:
    return _CONTEST.search(normalize_text(text)) is not None


def water_level(sizes: list[int], total: int) -> int:
    """The largest cap T with sum(min(size, T)) <= total: an even split where small ones leave their rest."""
    level, left, rest = 0, total, sorted(sizes)
    while rest:
        step = (rest[0] - level) * len(rest)
        if step > left:
            return level + left // len(rest)
        left -= step
        level = rest.pop(0)
    return level


@dataclass(frozen=True)
class Post:
    url: str
    brand: str
    text: str
    comments: int  # how many comments may be read from it (its own count, capped)


@dataclass(frozen=True)
class CommentRun:
    """What `map_item` needs to know about the run a comment came from."""

    brand: str
    posts: dict[str, Post] = field(default_factory=dict)  # post key -> post
    own_ids: frozenset[str] = frozenset()  # ids and handles of the official pages


class MetaCollector(ApifyCollector):
    """Subclasses say how their actors are called (`posts_spec`, `comments_spec`) and read (`read_*`)."""

    raw_keys: frozenset[str] = frozenset()  # the only keys kept in raw_json

    # -- per source --
    def posts_spec(self, actor: str, pages: list[dict[str, Any]], per_page: int) -> ActorSpec:
        raise NotImplementedError

    def comments_spec(self, actor: str, urls: list[str], per_post: int) -> ActorSpec:
        raise NotImplementedError

    def read_post(self, item: ScrubbedItem) -> dict[str, Any]:
        """`url`, `text`, `created` (datetime or None), `comments` (int), `handles` (candidates)."""
        raise NotImplementedError

    def read_comment(self, item: ScrubbedItem) -> dict[str, Any]:
        """`external_id`, `text`, `created`, `url`, `post_url`, `likes`, `replies`."""
        raise NotImplementedError

    def post_key(self, url: str) -> str:
        return url.split("#")[0].rstrip("/")

    # -- shared --
    def pages(self) -> list[dict[str, Any]]:
        pages = self.config.get("pages") or []
        if not pages:
            raise ValueError(f"{self.source}: `pages` must not be empty in sources.yaml")
        return pages

    @staticmethod
    def handle_of(url: Any) -> str:
        """Last path part of a page URL, lower-case: the page's handle."""
        return str(url or "").split("?")[0].rstrip("/").rsplit("/", 1)[-1].lower()

    def plan(self, since: datetime, max_items: int):
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        posts, own_ids = self._list_posts(since, max_items)
        per_brand: dict[str, list[Post]] = {}
        for post in posts:
            per_brand.setdefault(post.brand, []).append(post)
        available = {brand: sum(p.comments for p in group) for brand, group in per_brand.items()}
        level = max(1, water_level(list(available.values()), max_items))

        main, fallback = self.config["actor"], self.config.get("fallback_actor")
        runs = []
        for brand, group in per_brand.items():
            share = min(available[brand], level)
            chosen = sorted(group, key=lambda p: p.comments, reverse=True)[:share]
            per_post = max(1, water_level([p.comments for p in chosen], share))
            urls = [p.url for p in chosen]
            context = CommentRun(brand, {self.post_key(p.url): p for p in chosen}, own_ids)
            self.logger.info("[%s] %s: %d posts, at most %d comments (%d per post)",
                             self.source, brand, len(urls), share, per_post)
            runs.append((
                self.comments_spec(main, urls, per_post),
                self.comments_spec(fallback, urls, per_post) if fallback else None,
                share,
                context,
            ))
        if not runs:
            self.logger.warning("[%s] no post with comments in the window, nothing to read", self.source)
        return runs

    def _list_posts(self, since: datetime, max_items: int) -> tuple[list[Post], frozenset[str]]:
        """Stage 1: the posts worth reading, plus the ids of the pages themselves."""
        pages = self.pages()
        # a small probe must not pay for a full list of posts
        per_page = min(int(self.config.get("posts_per_page", 30)), max(3, max_items // (3 * len(pages))))
        per_post_cap = int(self.config.get("comments_per_post", 200))
        main, fallback = self.config["posts_actor"], self.config.get("posts_fallback_actor")
        _, items = self.runner.run(
            self.posts_spec(main, pages, per_page),
            self.posts_spec(fallback, pages, per_page) if fallback else None,
            per_page * len(pages),
        )
        brands = {self.handle_of(p["url"]): p["brand_hint"] for p in pages}
        own_ids = set(brands)
        posts: dict[str, Post] = {}
        dropped = {"old": 0, "contest": 0, "no_comments": 0, "unknown_page": 0}
        for item in items:
            own_ids.update(str(v).lower() for v in item.private.get("page_ids", ()) if v)
            data = self.read_post(item)
            brand = next((brands[h] for h in map(self.handle_of, data["handles"]) if h in brands), None)
            if brand is None or not data["url"]:
                dropped["unknown_page"] += 1
            elif data["created"] is not None and data["created"] < since:
                dropped["old"] += 1
            elif not data["comments"]:
                dropped["no_comments"] += 1
            elif self.config.get("skip_contest_posts", True) and is_contest(data["text"]):
                dropped["contest"] += 1
            else:
                posts.setdefault(self.post_key(data["url"]),
                                 Post(data["url"], brand, data["text"], min(data["comments"], per_post_cap)))
        self.logger.info("[%s] %d posts listed, %d kept, dropped %s", self.source, len(items), len(posts), dropped)
        return list(posts.values()), frozenset(own_ids)

    def map_item(self, spec: ActorSpec, item: ScrubbedItem, since: datetime, context: Any) -> RawMention | None:
        data, run = self.read_comment(item), context
        if {str(v).lower() for v in item.private.get("author_keys", ()) if v} & run.own_ids:
            return None
        created = data["created"]
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
        text = mask_personal(_INVISIBLE.sub("", str(data["text"] or "")).strip())
        if not data["external_id"] or not text or is_only_tags(text) or created is None or created < since:
            return None
        post = run.posts.get(self.post_key(data["post_url"])) if data["post_url"] else None
        title = " ".join(mask_personal(post.text).split())[:TITLE_CHARS] if post else ""
        return RawMention(
            source=self.source,
            external_id=str(data["external_id"]),
            text=text,
            created_at=created,
            url=data["url"],
            parent_url=post.url if post else data["post_url"],
            parent_title=title or None,
            author_id=item.private.get("author_id"),
            likes=data["likes"],
            replies=data["replies"],
            brand_hint=run.brand,
            raw={k: v for k, v in item.data.items() if k in self.raw_keys},
        )
