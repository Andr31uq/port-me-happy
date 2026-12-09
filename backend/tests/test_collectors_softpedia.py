"""Softpedia parser and crawler, tested on small anonymised pages saved from the live forum."""

from datetime import datetime, timezone
from pathlib import Path

import httpx

from collectors import softpedia as sp

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)

# The `User-agent: *` block of https://forum.softpedia.com/robots.txt (abridged) plus the ClaudeBot group.
ROBOTS = """
User-agent: ClaudeBot
Disallow: /

User-agent: *
Disallow: /cgi-bin/
Disallow: /user/
Disallow: /index.php?app=core&module=search
Disallow: /*&p=
Disallow: /*&start=
Disallow: /*view__getlastpost$
"""


def page(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_robots_rules_for_our_user_agent():
    rules = sp.RobotsRules(ROBOTS)  # our token is not ClaudeBot, so the `*` group applies
    assert rules.allowed("/forum/328-orange-mobile/")
    assert rules.allowed("/topic/1135178-cafeneaua-orange/page__st__3006")
    assert not rules.allowed("/user/12-someone/")
    assert not rules.allowed("/index.php?app=core&module=search&do=x")
    assert not rules.allowed("/topic/1-x/?a=1&p=2")  # wildcard rule
    assert not rules.allowed("/topic/1-x/page__view__getlastpost")  # `$` anchored rule
    assert rules.allowed("/topic/1-x/page__view__getlastpost/more")
    assert not sp.RobotsRules(ROBOTS, "claudebot").allowed("/forum/328-orange-mobile/")
    assert sp.RobotsRules("").allowed("/anything")


def test_topic_page_parsing_drops_quotes_and_names():
    title, posts = sp.parse_topic_page(page("softpedia_topic_quote.html"), NOW)
    assert title == "Cafeneaua Orange"
    assert [p.post_id for p in posts] == ["32402724", "32413389", "32403049"]
    quoted = posts[1]
    assert quoted.text == "La mine e la fel, astept un update."  # the quoted block of another post is gone
    assert "Voua va merge" not in quoted.text and "said" not in quoted.text
    assert quoted.created_at == datetime(2026, 12, 6, 17, 50, 24, tzinfo=timezone.utc)
    assert not quoted.estimated and quoted.post_no == 3013
    assert quoted.url.startswith("https://forum.softpedia.com/topic/1135178-cafeneaua-orange/")


def test_attachment_boilerplate_is_removed():
    _, posts = sp.parse_topic_page(page("softpedia_topic_attachments.html"), NOW)
    for p in posts:
        assert "downloads" not in p.text and "Download attachment" not in p.text
        assert ".png" not in p.text and "Attached" not in p.text
    assert posts[0].text.startswith("Mie imi pare ca doar le testeaza latenta")


def test_listing_parsing():
    rows, next_url = sp.parse_listing(page("softpedia_listing.html"), "https://forum.softpedia.com")
    assert [r.tid for r in rows] == ["1135178", "977923", "1238212"]
    assert rows[0].pinned and not rows[1].pinned
    assert rows[0].last_page_offset == 3006 and rows[1].last_page_offset == 14922
    assert rows[1].title == "Orange_helper"
    assert next_url and next_url.endswith("st__50")


def test_relative_dates_are_estimated():
    html = page("softpedia_topic_plain.html").replace('title="2026-02-20T20:02:06+00:00"', "").replace(
        "20 February 2026 - 22:02", "Yesterday, 22:10"
    )
    _, posts = sp.parse_topic_page(html, NOW)
    assert posts[0].estimated and posts[0].created_at == datetime(2026, 12, 8, 22, 10, tzinfo=timezone.utc)
    assert not posts[1].estimated


def test_listing_date_parser():
    assert sp._parse_listing_date("Today, 14:27", NOW) == NOW
    assert sp._parse_listing_date("07 Dec 2026", NOW) == datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert sp._parse_listing_date("???", NOW) is None


# --- crawler with a fake server ---------------------------------------------


def fake_site(requests: list[str], block_first_topic: bool = False):
    state = {"blocked": False}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode()
        requests.append(path)
        if path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        if path.startswith("/forum/328-"):
            return httpx.Response(200, text=page("softpedia_listing.html"))
        if path.startswith("/topic/") and block_first_topic and not state["blocked"]:
            state["blocked"] = True
            return httpx.Response(403, text="Just a moment...")
        if path.startswith("/topic/"):
            return httpx.Response(200, text=page("softpedia_topic_plain.html"))
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://forum.softpedia.com")


CONFIG = {
    "base_url": "https://forum.softpedia.com",
    "min_interval_seconds": 2.0,
    "max_listing_pages": 1,
    "max_pages_per_topic": 1,
    "sections": [{"id": 328, "slug": "orange-mobile", "brand_hint": "orange"}],
}


def make_collector(client, sleeps, ticks):
    return sp.SoftpediaCollector(
        CONFIG, client=client, sleep=sleeps.append, clock=lambda: ticks.__next__(), now=lambda: NOW
    )


def test_collector_yields_mentions_and_respects_the_rate_limit():
    requests, sleeps = [], []
    clock = iter(x * 0.1 for x in range(10_000))  # time barely moves: every request must wait ~2 s
    collector = make_collector(fake_site(requests), sleeps, clock)
    mentions = list(collector.collect(SINCE, limit=4))
    assert len(mentions) == 4
    assert requests[0] == "/robots.txt"
    assert all(s > 1.5 for s in sleeps[1:])  # every request after the first waited for the 2 s interval
    first = mentions[0]
    assert (first.source, first.brand_hint, first.query) == ("softpedia", "orange", "forum:328-orange-mobile")
    assert first.author_id == "user1" and first.external_id == "32008378"
    assert first.parent_title == "Cafeneaua Orange" and first.parent_url.endswith("-cafeneaua-orange/")
    # nothing about the author besides author_id
    assert set(first.raw) == {"forum_id", "topic_id", "post_id", "post_no"}
    assert "user1" not in str(first.raw)


def test_collector_stops_at_the_limit_and_filters_by_since():
    requests = []
    collector = make_collector(fake_site(requests), [], iter(range(0, 10_000, 5)))
    assert len(list(collector.collect(SINCE, limit=1))) == 1
    assert list(make_collector(fake_site([]), [], iter(range(0, 10_000, 5))).collect(
        datetime(2026, 12, 1, tzinfo=timezone.utc), limit=10)) == []  # fixture posts are from February


def test_blocked_page_is_retried_once_politely_and_never_bypassed():
    requests, sleeps = [], []
    collector = make_collector(fake_site(requests, block_first_topic=True), sleeps, iter(range(0, 10_000, 5)))
    assert len(list(collector.collect(SINCE, limit=2))) == 2
    assert sp.RETRY_WAIT_SECONDS in sleeps
    assert sum(r.startswith("/topic/") for r in requests) == 2  # the blocked request and its single retry


def test_robots_disallowed_paths_are_not_fetched():
    requests = []
    client = fake_site(requests)
    collector = make_collector(client, [], iter(range(0, 10_000, 5)))
    collector.load_robots()
    assert collector._get("https://forum.softpedia.com/user/1-x/") is None
    assert "/user/1-x/" not in requests
