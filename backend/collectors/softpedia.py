"""Softpedia forum collector (Tier 2): own scraper over the public operator sub-forums.

Rules (CLAUDE.md rule 5): robots.txt is read first and obeyed, at most one request per 2 seconds,
an identifiable User-Agent. The forum runs Invision Power Board 3: topic listings are 50 topics per
page, topic pages 18 posts per page (`.../page__st__<offset>`).

Strategy: per sub-forum, walk the topic listing (most recent activity first), open each topic on its
last page and read backwards until posts are older than `since`. Only the post text, its date, the
permalink and a numeric id are kept; the author name is passed as `author_id` (the runner hashes it)
and nothing else about the author (no avatar, profile, group, post count) is stored.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from collectors.base import CollectorUnavailable
from db.models import RawMention

logger = logging.getLogger("collectors.softpedia")

UA_PRODUCT_TOKEN = "portmehappy"
# No personal contact address in the header (docs/RISKS.md R-45); the product token identifies the project.
DEFAULT_USER_AGENT = "PortMeHappy-Hackathon/1.0 (hackathon voice-of-customer research project)"
MAX_CONSECUTIVE_FAILURES = 3
RETRY_WAIT_SECONDS = 10.0
RETRY_STATUSES = {403, 429, 500, 502, 503, 504}  # 403: Cloudflare "Just a moment" is intermittent; we never bypass it

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1
    )
}


# --- robots.txt -------------------------------------------------------------


class RobotsRules:
    """Minimal robots.txt matcher with `*` and `$` wildcards; longest matching rule wins, Allow on ties."""

    def __init__(self, text: str, user_agent_token: str = UA_PRODUCT_TOKEN) -> None:
        groups: list[tuple[list[str], list[tuple[bool, re.Pattern[str], int]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, re.Pattern[str], int]] = []
        in_rules = False
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (p.strip() for p in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    groups.append((agents, rules))
                    agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:  # an empty Disallow means "allow everything"
                    rules.append((key == "allow", self._compile(value), len(value)))
        if agents:
            groups.append((agents, rules))

        token = user_agent_token.lower()
        specific = [r for a, r in groups if any(x != "*" and x in token for x in a)]
        generic = [r for a, r in groups if "*" in a]
        chosen = specific or generic
        self.rules = [rule for group in chosen for rule in group]

    @staticmethod
    def _compile(pattern: str) -> re.Pattern[str]:
        anchored = pattern.endswith("$")
        body = pattern[:-1] if anchored else pattern
        regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
        return re.compile(regex + ("$" if anchored else ""))

    def allowed(self, path_and_query: str) -> bool:
        best_len, verdict = -1, True
        for allow, pattern, length in self.rules:
            if pattern.match(path_and_query) and (length > best_len or (length == best_len and allow)):
                best_len, verdict = length, allow
        return verdict


# --- parsing ----------------------------------------------------------------


@dataclass
class TopicRow:
    tid: str
    url: str
    title: str
    pinned: bool
    last_page_offset: int
    last_post_text: str


@dataclass
class ParsedPost:
    post_id: str
    created_at: datetime
    estimated: bool
    text: str
    author: str | None
    post_no: int | None
    url: str | None


def _parse_listing_date(text: str, now: datetime) -> datetime | None:
    """Last-post column of the topic listing: 'Today, 14:27', 'Yesterday, 09:11' or '05 Dec 2026 - 10:30'."""
    cleaned = " ".join(text.split())
    low = cleaned.lower()
    if low.startswith("today"):
        return now
    if low.startswith("yesterday"):
        return now - timedelta(days=1)
    m = re.match(r"(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})", cleaned)
    if m and m.group(2).lower() in _MONTHS:
        return datetime(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)), tzinfo=timezone.utc)
    return None


def _parse_relative_date(text: str, now: datetime) -> datetime | None:
    """'Today, 10:00' / 'Yesterday, 22:10' / '2 hours ago' (used only when the ISO title is missing)."""
    cleaned = " ".join(text.split()).lower()
    clock = re.search(r"(\d{1,2}):(\d{2})", cleaned)
    base: datetime | None = None
    if cleaned.startswith("today"):
        base = now
    elif cleaned.startswith("yesterday"):
        base = now - timedelta(days=1)
    if base is not None:
        if clock:
            return base.replace(hour=int(clock.group(1)), minute=int(clock.group(2)), second=0, microsecond=0)
        return base
    m = re.match(r"(\d+) (minute|hour|day)s? ago", cleaned)
    if m:
        unit = {"minute": "minutes", "hour": "hours", "day": "days"}[m.group(2)]
        return now - timedelta(**{unit: int(m.group(1))})
    return None


def parse_listing(html: str, base_url: str) -> tuple[list[TopicRow], str | None]:
    """Topic rows of a forum listing page and the URL of the next listing page, if any."""
    soup = BeautifulSoup(html, "html.parser")
    rows: list[TopicRow] = []
    for tr in soup.select("tr.__topic"):
        link = tr.select_one("a.topic_title")
        if link is None or not link.get("href"):
            continue
        offsets = [
            int(m.group(1))
            for a in tr.select("ul.mini_pagination a[href]")
            if (m := re.search(r"page__st__(\d+)", a["href"]))
        ]
        last_post = tr.select_one("ul.last_post li.desc")
        rows.append(
            TopicRow(
                tid=str(tr.get("data-tid") or ""),
                url=link["href"],
                title=link.get_text(" ", strip=True),
                pinned=any("pinned" in b.get_text().lower() for b in tr.select(".ipsBadge")),
                last_page_offset=max(offsets, default=0),
                last_post_text=last_post.get_text(" ", strip=True) if last_post else "",
            )
        )
    nxt = soup.select_one("li.next a[href]")
    return rows, (nxt["href"] if nxt else None)


# Lines the forum prints for attached files: the heading, "name.ext 66.1K" and "50 downloads".
_ATTACHMENT_LINE = re.compile(
    r"^(attached files?|\d+ downloads?|\S+\.(?:jpe?g|png|gif|webp|mov|mp4|pdf|zip|rar|txt|apk)\s+[\d.,]+\s*[KMG]B?)$",
    re.IGNORECASE,
)


def _clean_post_body(body: Tag) -> str:
    # quotes of other posts, signature, "edited by" line, ads, emoticons and attachment links/sizes/download counts
    junk_selector = (
        "div.blockquote, blockquote, p.citation, .signature, .edit, script, style, .ipsAd, img, "
        'a[title="Download attachment"], li.attachment, span.desc'
    )
    for junk in body.select(junk_selector):
        junk.decompose()
    for br in body.find_all("br"):
        br.replace_with("\n")
    text = body.get_text()
    lines = [" ".join(line.split()) for line in text.splitlines()]
    lines = [ln for ln in lines if not _ATTACHMENT_LINE.match(ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_topic_page(html: str, now: datetime) -> tuple[str, list[ParsedPost]]:
    """Topic title and the posts of one topic page. Quotes of other posts and signatures are dropped."""
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.select_one("h1.ipsType_pagetitle")
    title = title_tag.get_text(" ", strip=True) if title_tag else ""
    posts: list[ParsedPost] = []
    for block in soup.select("div.post_block[id^=post_id_]"):
        post_id = block["id"].removeprefix("post_id_")
        body = block.select_one("div.post_body div.post")
        if body is None:
            continue
        date_tag = block.select_one("div.post_date abbr")
        created, estimated = None, False
        if date_tag is not None:
            iso = date_tag.get("title")
            if iso:
                try:
                    created = datetime.fromisoformat(iso)
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                except ValueError:
                    created = None
            if created is None:
                created = _parse_relative_date(date_tag.get_text(" ", strip=True), now)
                estimated = created is not None
        if created is None:
            logger.warning("post %s has no usable date, skipped", post_id)
            continue
        author_tag = block.select_one("div.post_username .z_author, div.post_username span")
        link = block.select_one("span.post_id a[rel=bookmark]")
        no = re.search(r"#(\d+)", link.get_text()) if link else None
        posts.append(
            ParsedPost(
                post_id=post_id,
                created_at=created,
                estimated=estimated,
                text=_clean_post_body(body),
                author=author_tag.get_text(strip=True) if author_tag else None,
                post_no=int(no.group(1)) if no else None,
                url=link["href"] if link and link.get("href") else None,
            )
        )
    return title, posts


# --- collector --------------------------------------------------------------


class SoftpediaCollector:
    source = "softpedia"
    est_cost_usd = 0.0

    def __init__(
        self,
        config: dict[str, Any],
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.config = config
        self.base_url = config.get("base_url", "https://forum.softpedia.com").rstrip("/")
        self.min_interval = float(config.get("min_interval_seconds", 2.0))
        self.sections = config.get("sections") or []
        self.max_listing_pages = int(config.get("max_listing_pages", 4))
        self.max_pages_per_topic = int(config.get("max_pages_per_topic", 6))
        self.per_page = int(config.get("posts_per_page", 18))
        headers = {"User-Agent": config.get("user_agent", DEFAULT_USER_AGENT)}
        self.client = client or httpx.Client(
            headers=headers,
            timeout=float(config.get("request_timeout_seconds", 20)),
            follow_redirects=True,
        )
        self._sleep, self._clock, self._now = sleep, clock, now
        self._last_request = -math.inf
        self._failures = 0
        self.requests_made = 0
        self.robots: RobotsRules | None = None

    # -- HTTP --
    def _throttle(self) -> None:
        wait = self.min_interval - (self._clock() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = self._clock()

    def _get(self, url: str) -> str | None:
        """GET with throttling and robots.txt check; None on any failure (logged)."""
        if self._failures >= MAX_CONSECUTIVE_FAILURES:
            return None
        if self.robots is not None:
            parts = urlsplit(url)
            target = parts.path + (f"?{parts.query}" if parts.query else "")
            if not self.robots.allowed(target):
                logger.warning("robots.txt disallows %s, not fetched", target)
                return None
        for attempt in (1, 2):
            self._throttle()
            self.requests_made += 1
            try:
                response = self.client.get(url)
            except httpx.HTTPError as exc:
                logger.warning("request failed (%s): %s", type(exc).__name__, url)
                response = None
            if response is not None and response.status_code == 200:
                self._failures = 0
                return response.text
            if response is not None:
                logger.warning("HTTP %s for %s", response.status_code, url)
            retryable = response is None or response.status_code in RETRY_STATUSES
            if attempt == 1 and retryable:
                self._sleep(RETRY_WAIT_SECONDS)  # one polite retry, never a bypass
                continue
            break
        self._failures += 1
        return None

    def load_robots(self) -> None:
        self._throttle()
        self.requests_made += 1
        try:
            response = self.client.get(f"{self.base_url}/robots.txt")
        except httpx.HTTPError as exc:
            raise CollectorUnavailable(f"cannot read robots.txt ({type(exc).__name__}); not scraping blind") from exc
        if response.status_code == 200:
            self.robots = RobotsRules(response.text)
        elif response.status_code in (404, 410):
            self.robots = RobotsRules("")
        else:
            raise CollectorUnavailable(f"robots.txt returned HTTP {response.status_code}; not scraping blind")

    # -- crawl --
    def _listing_urls(self, section: dict[str, Any]) -> str:
        return f"{self.base_url}/forum/{section['id']}-{section['slug']}/"

    def _topic_posts(self, topic: TopicRow, since: datetime) -> Iterator[ParsedPost]:
        offset = topic.last_page_offset
        for _ in range(self.max_pages_per_topic):
            url = topic.url if offset == 0 else f"{topic.url.rstrip('/')}/page__st__{offset}"
            html = self._get(url)
            if html is None:
                return
            _, posts = parse_topic_page(html, self._now())
            fresh = [p for p in posts if p.created_at >= since]
            yield from fresh
            # stop when this page already contains posts older than `since`, or we reached page 1
            if len(fresh) < len(posts) or offset == 0 or not posts:
                return
            offset = max(0, offset - self.per_page)

    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]:
        if self.robots is None:
            self.load_robots()
        produced = 0
        sections_left = len(self.sections)
        for section in self.sections:
            quota = math.ceil((limit - produced) / max(sections_left, 1))
            sections_left -= 1
            got = 0
            for topic, post in self._section_posts(section, since):
                if got >= quota:
                    break
                if not post.text.strip():
                    continue
                yield self._to_mention(section, topic, post)
                got += 1
                produced += 1
                if produced >= limit:
                    return

    def _section_posts(self, section: dict[str, Any], since: datetime) -> Iterator[tuple[TopicRow, ParsedPost]]:
        url: str | None = self._listing_urls(section)
        seen: set[str] = set()
        for _ in range(self.max_listing_pages):
            if url is None:
                return
            html = self._get(url)
            if html is None:
                return
            rows, next_url = parse_listing(html, self.base_url)
            for topic in rows:
                if topic.tid in seen:
                    continue
                seen.add(topic.tid)
                last = _parse_listing_date(topic.last_post_text, self._now())
                if last is not None and not topic.pinned and last < since - timedelta(days=1):
                    return  # listing is sorted by last post, newest first: nothing newer follows
                for post in self._topic_posts(topic, since):
                    yield topic, post
            url = next_url

    def _to_mention(self, section: dict[str, Any], topic: TopicRow, post: ParsedPost) -> RawMention:
        return RawMention(
            source="softpedia",
            external_id=post.post_id,
            text=post.text,
            created_at=post.created_at,
            created_at_estimated=post.estimated,
            url=post.url,
            parent_url=topic.url,
            parent_title=topic.title,
            author_id=post.author,
            brand_hint=section.get("brand_hint"),
            query=f"forum:{section['id']}-{section['slug']}",
            raw={
                "forum_id": section["id"],
                "topic_id": topic.tid,
                "post_id": post.post_id,
                "post_no": post.post_no,
            },
        )


def build(config: dict[str, Any]) -> SoftpediaCollector:
    return SoftpediaCollector(config)
