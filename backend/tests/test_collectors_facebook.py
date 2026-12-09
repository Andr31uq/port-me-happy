"""Facebook collector and the two-stage logic it shares with Instagram (collectors/meta.py), against a fake
Apify client: posts first, then one comment run per brand; personal data; fallback actors."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr

from collectors import base, facebook, meta, runner
from collectors.apify import ApifyError
from settings import settings
from tests.test_collectors_apify import FakeApify, ok

SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)
POSTS, POSTS_FB = facebook.POSTS_ACTOR, facebook.POSTS_FALLBACK
MAIN, FB = facebook.MAIN_ACTOR, facebook.FALLBACK_ACTOR


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok"))


def post(handle, n, comments, text="Noutati despre abonamente", time="2026-11-20T10:00:00.000Z", **kw):
    page = f"https://www.facebook.com/{handle}"
    return {"facebookUrl": page, "inputUrl": page, "pageName": handle, "url": f"{page}/posts/pfbid{n}", "postId": str(n),
            "time": time, "text": text, "comments": comments, "user": {"id": f"page-{handle}", "name": "Pagina"}, **kw}


def comment(n, post_url="https://www.facebook.com/orangeromania/posts/pfbid1", text="Semnal slab la mine in sat, nu merge netul",
            **kw):
    return {"post_url": post_url, "id": str(n), "comment_url": f"{post_url}?comment_id={n}", "text": text,
            "timestamp": 1795000000, "comment_time": "2026-11-21T08:00:00.000Z", "author_name": "Ion Popescu",
            "author_id": f"u{n}", "author_profile_url": "https://www.facebook.com/ion.popescu",
            "author_profile_picture": "https://scontent/x.jpg", "image_url": None, "media": [],
            "reactions_count": 4, "reaction_types": {"like": 4}, "replies_count": 2, "is_reply": False, "depth": 0, **kw}


# 3 real comments and their posts (probes of 2026-12-09), without author fields and with made-up comment ids
REAL = json.loads((Path(__file__).parent / "fixtures" / "facebook_comments.json").read_text(encoding="utf-8"))


def make(outcomes, **overrides):
    client = FakeApify(outcomes)
    config = {**base.source_config("facebook"), **overrides}
    return facebook.build(config, client=client, spent_usd=lambda: 0.0), client


def test_posts_are_listed_once_then_one_comment_run_per_brand():
    posts = [post("orangeromania", 1, 30), post("yoxomobile", 2, 30), post("digipunctro", 3, 30), post("vodafonero", 4, 30)]
    collector, client = make({POSTS: [ok(posts)], MAIN: [ok([comment(1)]), ok([comment(2)]), ok([comment(3)]), ok([comment(4)])]})
    mentions = list(collector.collect(SINCE, 80))
    listing, *runs = client.run_calls()
    assert listing[1] == POSTS and len(listing[2]["run_input"]["startUrls"]) == 4
    assert listing[2]["run_input"]["resultsLimit"] == 6 and listing[2]["max_items"] == 24  # small --limit: few posts paid
    assert "onlyPostsNewerThan" not in listing[2]["run_input"]  # billed per post; the window is checked here
    assert [m.brand_hint for m in mentions] == ["orange", "yoxo", "digi", "vodafone"]
    assert all(r[1] == MAIN and r[2]["max_items"] == 20 and r[2]["run_input"]["targetComments"] == 20 for r in runs)
    assert all(r[2]["run_input"]["personalData"] is False and r[2]["run_input"]["includeReplies"] is False for r in runs)


def test_a_quiet_page_leaves_its_share_to_the_others():
    posts = [post("orangeromania", 1, 500), post("orangeromania", 2, 10), post("digipunctro", 3, 4)]
    collector, client = make({POSTS: [ok(posts)], MAIN: [ok([]), ok([])]})
    list(collector.collect(SINCE, 100))
    orange, digi = (c[2] for c in client.run_calls()[1:])
    assert (orange["max_items"], digi["max_items"]) == (96, 4)
    assert orange["run_input"]["targetComments"] == 86  # 10 from the small post, the rest from the big one


def test_posts_not_worth_paying_for_are_left_out():
    posts = [
        post("orangeromania", 1, 0),
        post("orangeromania", 2, 90, text="CONCURS! Comenteaza si poti castiga un telefon"),
        post("orangeromania", 3, 40, time="2025-06-01T10:00:00.000Z"),
        post("altapagina", 4, 40),
        post("orangeromania", 5, 12),
    ]
    collector, client = make({POSTS: [ok(posts)], MAIN: [ok([])]})
    list(collector.collect(SINCE, 80))
    (_, run) = client.run_calls()
    assert run[2]["run_input"]["postUrls"] == ["https://www.facebook.com/orangeromania/posts/pfbid5"]


def test_no_usable_post_means_no_comment_run():
    collector, client = make({POSTS: [ok([post("orangeromania", 1, 0)])]})
    assert list(collector.collect(SINCE, 80)) == [] and len(client.run_calls()) == 1
    assert collector.est_cost_usd == pytest.approx(0.002)  # the listing is still logged


def test_mapping_and_personal_data():
    item = comment(77, text="Sunati-ma la 0722 123 456, ion@x.ro, nu merge netul de ieri @ana.pop")
    collector, _ = make({POSTS: [ok([post("orangeromania", 1, 30)])], MAIN: [ok([item])]})
    (m,) = collector.collect(SINCE, 50)
    assert (m.source, m.external_id, m.brand_hint, m.likes, m.replies) == ("facebook", "77", "orange", 4, 2)
    assert m.text == "Sunati-ma la [telefon], [email], nu merge netul de ieri @utilizator"
    assert m.parent_url == "https://www.facebook.com/orangeromania/posts/pfbid1" and m.parent_title == "Noutati despre abonamente"
    assert m.created_at == datetime(2026, 11, 21, 8, tzinfo=timezone.utc)
    assert m.author_id == "u77"  # travels only to be hashed by the runner
    blob = json.dumps(m.raw) + m.text + str(m.url)
    for needle in ("Popescu", "popescu", "scontent", "u77", "author", "0722", "ion@x.ro", "ana.pop"):
        assert needle not in blob
    assert set(m.raw) <= facebook.RAW_KEYS


def test_real_results_go_through_the_runner_as_candidates(conn):
    collector, client = make({POSTS: [ok(REAL["posts"])], MAIN: [ok(REAL["comments"])]})
    summary = runner.run_collector(conn, collector, SINCE, 50, salt="s")
    assert (summary.collected, summary.candidates, summary.errors) == (3, 3, 0)
    assert summary.est_cost_usd == pytest.approx(3 * 0.002 + 0.0002 + 3 * 0.00025)
    rows = conn.execute("SELECT * FROM raw_mentions ORDER BY created_at").fetchall()
    assert {(r["source"], r["brand_hint"], r["lang"]) for r in rows} == {("facebook", "orange", "ro")}
    assert rows[0]["text"].startswith("😂 Voi sunteți ăia cu breșa de securitate")
    assert rows[0]["parent_title"].startswith("Testează Orange Cybersecure") and len(rows[0]["parent_title"]) <= 150
    assert rows[0]["created_at"] == "2026-11-29T20:30:34Z" and rows[2]["likes"] == 3 and rows[2]["replies"] == 1
    asked = client.run_calls()[1][2]["run_input"]["postUrls"]
    assert len(asked) == 3 and {r["parent_url"] for r in rows} == set(asked)
    # a second run finds the same comments again and adds nothing
    again, _ = make({POSTS: [ok(REAL["posts"])], MAIN: [ok(REAL["comments"])]})
    assert runner.run_collector(conn, again, SINCE, 50, salt="s").new == 0


def test_invisible_characters_do_not_hide_a_duplicate():
    collector, _ = make({POSTS: [ok([post("orangeromania", 1, 30)])], MAIN: [ok([comment(1), comment(2, text="​" + comment(1)["text"])])]})
    first, second = collector.collect(SINCE, 50)
    assert first.text == second.text


def test_comments_of_the_pages_tags_old_and_empty_comments_are_dropped():
    items = [
        comment(1, author_id="page-orangeromania"),  # the operator itself, known by id ...
        comment(2, author_profile_url="https://www.facebook.com/OrangeRomania"),  # ... or by its address
        comment(3, text="Maria Ionescu"),
        comment(4, text=""),
        comment(5, comment_time="2025-05-01T00:00:00.000Z"),
        comment(6),
    ]
    collector, _ = make({POSTS: [ok([post("orangeromania", 1, 30)])], MAIN: [ok(items)]})
    assert [m.external_id for m in collector.collect(SINCE, 50)] == ["6"]


def test_fallback_actors_have_their_own_input_and_give_the_same_id():
    url = "https://www.facebook.com/orangeromania/posts/pfbid1"
    official = {"facebookUrl": url, "commentUrl": f"{url}?comment_id=77", "id": "Y29tbWVudDo3Nw==", "text": "Nu merge netul de ieri",
                "date": "2026-11-21T08:00:00.000Z", "profileId": "u1", "profileName": "Ion Popescu", "likesCount": "12", "commentsCount": 3}
    collector, client = make({POSTS: [RuntimeError("down")], POSTS_FB: [ok([post("orangeromania", 1, 30)])],
                              MAIN: [RuntimeError("down")], FB: [ok([official])]})
    (m,) = collector.collect(SINCE, 50)
    assert (m.external_id, m.likes, m.replies, m.author_id, m.parent_url) == ("77", 12, 3, "u1", url)
    assert "Popescu" not in json.dumps(m.raw)
    assert client.run_calls()[-1][2]["run_input"]["startUrls"] == [{"url": url}]


def test_a_failed_posts_listing_fails_the_source():
    collector, _ = make({POSTS: [RuntimeError("down")], POSTS_FB: [RuntimeError("down")]})
    with pytest.raises(ApifyError):
        list(collector.collect(SINCE, 50))


@pytest.mark.parametrize("sizes,total,level", [
    ([100, 5, 50], 60, 27), ([1, 2, 3], 100, 3), ([10, 10, 10], 2, 0), ([], 5, 0), ([7], 3, 3),
])
def test_water_level(sizes, total, level):
    assert meta.water_level(sizes, total) == level
    assert sum(min(s, level) for s in sizes) <= total


@pytest.mark.parametrize("text,contest", [
    ("Câștigă un telefon nou!", True), ("Participă la CONCURS", True), ("Am pregatit premii", True),
    ("Abonament Premium la preț redus", False), ("Reteaua 5G ajunge in Cluj", False),
])
def test_contest_posts(text, contest):
    assert meta.is_contest(text) is contest


@pytest.mark.parametrize("text,tags", [
    ("Maria Ionescu", True), ("Ana-Maria Pop, Ion Pop", True), ("@utilizator @utilizator", True),
    ("HOTII NAIBII LASATI", False), ("Rusine Orange", False), ("nu merge netul", False), ("Superb", False),
])
def test_comments_that_only_tag_people(text, tags):
    assert meta.is_only_tags(text) is tags


def test_registered_configured_and_disabled():
    cfg = base.source_config("facebook")
    assert "facebook" in base.implemented_sources() and cfg["enabled"] is False and cfg["max_items_cap"] == 3000
    assert {p["brand_hint"] for p in cfg["pages"]} == {"orange", "yoxo", "digi", "vodafone"}
    for key in ("posts_actor", "posts_fallback_actor", "actor", "fallback_actor"):
        assert meta.price(cfg, cfg[key], "per_result_usd") > 0
    with pytest.raises(ValueError, match="no pricing"):
        meta.price(cfg, "some/actor", "per_result_usd")
