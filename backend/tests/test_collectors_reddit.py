"""Reddit collector: both actors' output shapes, filters, config, and a full pass through run_collector.

Items are built from the documented Apify Store output schemas (09.12.2026), NOT from a real response:
the orchestrator adds a real saved sample after the first live probe (<= 50 items).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr

from collectors import base, reddit, runner
from collectors.base import CollectorUnavailable
from settings import settings
from tests.test_collectors_apify import FakeApify, ok

SINCE = datetime(2026, 6, 1, tzinfo=timezone.utc)
POST_URL = "https://www.reddit.com/r/Romania/comments/abc123/digi_nu_merge_netul/"
CONFIG = {
    "actor": "automation-lab/reddit-scraper",
    "fallback_actor": "harshmaur/reddit-scraper",
    "subreddits": ["Romania", "CasualRO"],
    "queries": ["digi", "rcs rds"],
}
SALT = "salt"


def main_post(**kw):
    item = {"type": "post", "title": "Digi nu merge netul", "body": "De trei zile nu am semnal la Digi in Cluj.",
            "author": "ion_popescu_77", "subreddit": "Romania", "score": 12, "numComments": 3,
            "createdAt": "2026-11-20T10:00:00.000Z", "url": POST_URL, "bodyHtml": "<p>x</p>"}
    item.update(kw)
    return item


def main_comment(**kw):
    item = {"type": "comment", "body": "Si la mine e la fel, am sunat la suport si nu rezolva nimic.",
            "author": "maria_ionescu", "score": 4, "postId": "abc123", "postTitle": "Digi nu merge netul",
            "parentId": "t3_abc123", "depth": 0, "createdAt": "2026-11-21T08:30:00Z", "url": POST_URL + "k9z8y7/"}
    item.update(kw)
    return item


def fb_post(**kw):
    item = {"dataType": "post", "id": "t3_xyz789", "postUrl": "https://www.reddit.com/r/CasualRO/comments/xyz789/portare_la_orange/",
            "title": "Portare la Orange", "body": "Merita sa fac portarea de la Vodafone la Orange?", "authorName": "andrei_x",
            "authorId": "t2_abcd", "communityName": "r/CasualRO", "upVotes": 8, "commentsCount": 5,
            "createdAt": "2026-11-22T12:00:00Z", "over18": False, "removalStatus": "not_removed", "searchTerm": "orange"}
    item.update(kw)
    return item


def fb_comment(**kw):
    item = {"dataType": "comment", "id": "k1l2m3", "url": "https://www.reddit.com/r/CasualRO/comments/xyz789/portare_la_orange/k1l2m3/",
            "body": "Eu am facut-o luna trecuta si preturile au crescut la Orange.", "authorName": "bianca_z", "authorId": "t2_zzzz",
            "commentUpVotes": 2, "commentCreatedAt": "2026-11-23T09:00:00Z", "postId": "t3_xyz789", "postTitle": "Portare la Orange",
            "over18": False}
    item.update(kw)
    return item


def collect(items_main, items_fb=None, fail_main=False, limit=50, spent=0.0):
    outcomes = {"automation-lab/reddit-scraper": [("FAILED", [], None) if fail_main else ok(items_main)],
                "harshmaur/reddit-scraper": [ok(items_fb or [])]}
    client = FakeApify(outcomes)
    collector = reddit.build(CONFIG, client=client, spent_usd=lambda: spent) if settings.apify_token else None
    return collector, client


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok"))


def run(items_main, items_fb=None, fail_main=False, limit=50):
    collector, client = collect(items_main, items_fb, fail_main)
    return list(collector.collect(SINCE, limit)), collector, client


def test_main_actor_maps_posts_and_comments():
    mentions, collector, client = run([main_post(), main_comment()])
    post, comment = mentions
    assert post.external_id == "t3_abc123" and comment.external_id == "t1_k9z8y7"
    assert post.text == "Digi nu merge netul\n\nDe trei zile nu am semnal la Digi in Cluj."
    assert (post.likes, post.replies, post.url, post.parent_url) == (12, 3, POST_URL, None)
    assert post.created_at == datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    assert (comment.parent_url, comment.parent_title, comment.likes, comment.brand_hint) == (
        POST_URL, "Digi nu merge netul", 4, "digi")
    assert post.author_id == "ion_popescu_77" and post.source == "reddit"
    assert "ion_popescu_77" not in json.dumps([m.raw for m in mentions]) and "bodyHtml" not in post.raw
    assert "maria_ionescu" not in json.dumps(comment.raw)


def test_main_actor_input_is_one_run_with_search_urls_and_limits():
    _, collector, client = run([main_post()], limit=40)
    (_, actor, kwargs), = client.run_calls()
    run_input = kwargs["run_input"]
    assert actor == "automation-lab/reddit-scraper" and len(client.run_calls()) == 1
    assert "https://www.reddit.com/r/CasualRO/search/?q=rcs+rds&restrict_sr=1&sort=new&t=year" in run_input["urls"]
    assert len(run_input["urls"]) == 4
    assert run_input["personalData"] is False and run_input["includeNsfw"] is False
    assert run_input["maxPostsPerSource"] == 2 and run_input["maxCommentsPerPost"] == 4 and run_input["postedAfter"] == "2026-06-01"
    assert not any(k in run_input for k in ("aiAnalysis", "wantsHelp"))
    assert kwargs["max_items"] == 40 and kwargs["max_total_charge_usd"] > 0


def test_fallback_actor_maps_its_own_shape_after_the_main_one_fails():
    mentions, collector, client = run([], [fb_post(), fb_comment()], fail_main=True)
    post, comment = mentions
    assert [c[1] for c in client.run_calls()] == ["automation-lab/reddit-scraper", "harshmaur/reddit-scraper"]
    fb_input = client.run_calls()[1][2]["run_input"]
    assert fb_input["includeNSFW"] is False and fb_input["personalData"] is False and fb_input["startUrls"][0]["url"]
    assert (post.external_id, post.likes, post.replies, post.query) == ("t3_xyz789", 8, 5, "orange")
    assert (comment.external_id, comment.likes, comment.brand_hint) == ("t1_k1l2m3", 2, "orange")
    assert comment.parent_url == "https://www.reddit.com/r/CasualRO/comments/xyz789/portare_la_orange/"
    assert post.author_id == "t2_abcd"
    assert "andrei_x" not in json.dumps([m.raw for m in mentions]) and "t2_abcd" not in json.dumps(post.raw)


def test_filters_status_removed_nsfw_bots_old_and_idless_items():
    items = [
        {"type": "target-status", "targetType": "search", "status": "done", "records": 3},
        {"type": "community", "title": "r/Romania"},
        main_comment(body="[removed]", url=POST_URL + "a1/"),
        main_comment(body="[deleted]", url=POST_URL + "a2/"),
        main_comment(author="AutoModerator", url=POST_URL + "a3/"),
        main_comment(over18=True, url=POST_URL + "a4/"),
        main_comment(createdAt="2025-01-01T00:00:00Z", url=POST_URL + "a5/"),
        main_comment(url="https://www.reddit.com/r/Romania/"),  # no stable id
        main_comment(url=POST_URL + "ok1/"),
    ]
    mentions, *_ = run(items)
    assert [m.external_id for m in mentions] == ["t1_ok1"]
    fb = [fb_post(over18=True), fb_comment(body="[deleted]"), fb_post(id="t3_rm", removalStatus="removed"),
          fb_comment(id="b1", authorName="AutoModerator"), {"dataType": "community"}, fb_post(id="t3_ok")]
    mentions, *_ = run([], fb, fail_main=True)
    assert [m.external_id for m in mentions] == ["t3_ok"]


def test_removed_post_body_keeps_the_title_only():
    mentions, *_ = run([main_post(body="[removed]")])
    assert mentions[0].text == "Digi nu merge netul"


def test_comment_brand_hint_only_when_the_post_title_names_exactly_one_brand():
    items = [main_comment(postTitle="Orange sau Digi?", url=POST_URL + "c1/"),
             main_comment(postTitle="Ce abonament sa iau", url=POST_URL + "c2/")]
    assert [m.brand_hint for m in run(items)[0]] == [None, None]


def test_limit_is_respected_and_cost_is_estimated():
    items = [main_comment(url=POST_URL + f"c{i}/") for i in range(5)]
    mentions, collector, _ = run(items, limit=3)
    assert len(mentions) == 3
    assert collector.est_cost_usd == pytest.approx(0.003 + 3 * 0.00075)


def test_cost_is_kept_when_mapping_crashes_and_when_the_run_fails(monkeypatch):
    collector, _ = collect([main_post()])
    monkeypatch.setattr(collector, "_map_main", lambda *a, **k: 1 / 0)
    assert list(collector.collect(SINCE, 10)) == []
    assert collector.est_cost_usd > 0.003
    client = FakeApify({"automation-lab/reddit-scraper": [RuntimeError("x")], "harshmaur/reddit-scraper": [RuntimeError("y")]})
    failing = reddit.build(CONFIG, client=client, spent_usd=lambda: 0.0)
    with pytest.raises(Exception):
        list(failing.collect(SINCE, 10))
    assert failing.est_cost_usd == pytest.approx(0.003 + 0.02)


def test_budget_stop_makes_no_call():
    collector, client = collect([main_post()], spent=9.999)
    with pytest.raises(Exception, match="budget"):
        list(collector.collect(SINCE, 50))
    assert client.calls == []


def test_missing_token_makes_the_collector_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", None)
    with pytest.raises(CollectorUnavailable):
        reddit.build(CONFIG, client=FakeApify({}))


def test_real_config_and_registry():
    cfg = base.source_config("reddit")
    assert "reddit" in base.implemented_sources() and cfg["actor"] == "automation-lab/reddit-scraper"
    assert cfg["fallback_actor"] == "harshmaur/reddit-scraper" and cfg["refresh_limit"] == 50 and cfg["enabled"] is False
    assert cfg["pricing"]["verified_at"] == "2026-12-09" and cfg["pricing"]["tier"] == "FREE"
    assert base.source_config("reddit")["refresh_since_days"] == 7


def test_full_pass_through_run_collector(conn):
    items = [main_post(), main_comment()]
    collector, client = collect(items)
    summary = runner.run_collector(conn, collector, SINCE, 50, salt=SALT)
    assert summary.error is None and summary.collected == 2 and summary.new == 2
    run_row = conn.execute("SELECT est_cost_usd, source FROM collection_runs").fetchone()
    assert run_row["source"] == "reddit" and run_row["est_cost_usd"] == pytest.approx(0.003 + 0.00115 + 0.00075)
    stored = " ".join(r["raw_json"] or "" for r in conn.execute("SELECT raw_json FROM raw_mentions"))
    assert "ion_popescu_77" not in stored and "maria_ionescu" not in stored
    assert conn.execute("SELECT COUNT(*) FROM raw_mentions WHERE author_hash IS NOT NULL").fetchone()[0] == 2
    assert summary.est_cost_usd == pytest.approx(run_row["est_cost_usd"])


def test_limits_are_shared_across_urls_so_no_brand_is_starved():
    cfg = {**CONFIG, "posts_per_query": 25, "comments_per_post": 30}
    for max_items in (40, 50, 500):
        posts, comments = reddit.per_url_limits(cfg, max_items)
        assert 4 * posts * (1 + comments) <= max(max_items, 4 * posts), (max_items, posts, comments)
    assert reddit.per_url_limits(cfg, 500) == (25, 4)


def test_deleted_authors_get_no_author_id_and_bare_comment_urls_parse():
    assert reddit._real_author("[deleted]") is None and reddit._real_author("ion") == "ion"
    assert reddit._url_ids("https://www.reddit.com/r/x/comments/abc123/")[2] == "https://www.reddit.com/r/x/comments/abc123/"
    assert reddit._url_ids("https://www.reddit.com/r/x/comments/abc123")[0] == "abc123"
    assert reddit._url_ids(POST_URL + "k9z8y7/") == ("abc123", "k9z8y7", POST_URL)


# Shapes of the live output of automation-lab/reddit-scraper (probe of 2026-12-09): key names and value
# formats are the real ones; `tests/fixtures/reddit_probe_items.json` holds real items exported from the
# local database (scrubbed payloads, no author fields), with the ids and links stored for them.
def live_post(**kw):
    link = "https://www.reddit.com/r/Romania/comments/1xtv3ut/cursul_la_orange/"
    item = {"type": "post", "id": "1xtv3ut", "title": "Cursul la Orange", "selfText": "Orange factureaza la un curs mai mare decat BNR.",
            "author": "someone", "subreddit": "Romania", "score": 534, "numComments": 83, "isNSFW": False, "isSelf": True,
            "createdAt": "2026-11-11T22:04:00.301Z", "url": link, "permalink": link, "link": link, "linkFlairText": "x"}
    item.update(kw)
    return item


def live_comment(**kw):
    item = {"type": "comment", "id": "19sktkz72h1l1", "body": "La Digi e la fel, am patit-o luna trecuta la factura.",
            "author": "someone_else", "score": 4, "depth": 1, "postId": "1xtv3ut", "postTitle": "Cursul la Orange",
            "parentId": "t1_19sii69omcchs", "isSubmitter": False, "createdAt": "2026-11-13T14:30:37.053000+0000",
            "permalink": "https://www.reddit.com/r/Romania/comments/1xtv3ut/comment/19sktkz72h1l1/", "replies": []}
    item.update(kw)
    return item


def test_live_shape_post_body_is_selftext_and_comment_has_only_a_permalink():
    mentions, _, _ = run([live_post(), live_comment()])
    post, comment = mentions
    assert post.external_id == "t3_1xtv3ut" and "curs mai mare decat BNR" in post.text and post.text.startswith("Cursul la Orange")
    assert post.likes == 534 and post.replies == 83
    assert comment.external_id == "t1_19sktkz72h1l1" and comment.url.endswith("/comment/19sktkz72h1l1/")
    assert comment.parent_url == "https://www.reddit.com/r/Romania/comments/1xtv3ut/"
    assert comment.parent_title == "Cursul la Orange" and comment.brand_hint == "orange"
    assert comment.created_at == datetime(2026, 11, 13, 14, 30, 37, 53000, tzinfo=timezone.utc)
    for mention in mentions:
        assert "author" not in mention.raw and "someone" not in json.dumps(mention.raw)


def test_live_shape_nsfw_flag_and_link_posts():
    assert run([live_post(isNSFW=True)])[0] == []
    linked = run([live_post(url="https://example.com/article", isSelf=False, selfText="")])[0][0]
    assert linked.url == "https://www.reddit.com/r/Romania/comments/1xtv3ut/cursul_la_orange/"


def test_comment_permalink_without_slug_parses():
    url = "https://www.reddit.com/r/Romania/comments/1xtv3ut/comment/19sktkz72h1l1/"
    assert reddit._url_ids(url) == ("1xtv3ut", "19sktkz72h1l1", "https://www.reddit.com/r/Romania/comments/1xtv3ut/")


def test_real_probe_items_map_to_the_ids_and_links_stored_for_them():
    saved = json.loads((Path(__file__).parent / "fixtures" / "reddit_probe_items.json").read_text(encoding="utf-8"))
    mentions, _, _ = run([entry["item"] for entry in saved])
    mapped = sorted((m.external_id, m.url, m.parent_url) for m in mentions)
    assert mapped == sorted((e["external_id"], e["url"], e["parent_url"]) for e in saved)
    assert len(saved) == 3 and all(m.text.strip() for m in mentions)
    assert "author" not in json.dumps(saved)
