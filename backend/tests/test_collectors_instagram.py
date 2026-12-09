"""Instagram collector against a fake Apify client. The shared two-stage logic is tested in test_collectors_facebook."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr

from collectors import base, instagram, meta, runner
from settings import settings
from tests.test_collectors_apify import FakeApify, ok

SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)
POSTS, MAIN, FB = instagram.POSTS_ACTOR, instagram.MAIN_ACTOR, instagram.FALLBACK_ACTOR


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok"))


def post(handle, code, comments, **kw):
    return {"inputUrl": f"https://www.instagram.com/{handle}", "ownerUsername": handle, "ownerId": f"id-{handle}", "id": "9",
            "shortCode": code, "url": f"https://www.instagram.com/p/{code}/", "caption": "Noutati", "commentsCount": comments,
            "timestamp": "2026-11-20T10:00:00.000Z", **kw}


def comment(n, code="AAA", text="Semnal slab la mine in sat, nu merge netul", **kw):
    return {"id": str(n), "text": text, "createdAt": "2026-11-21T08:00:00Z", "likes": 3, "ownerUsername": "ion_popescu",
            "ownerId": f"u{n}", "ownerVerified": False, "ownerProfilePicUrl": "https://scontent/x.jpg", "postShortCode": code,
            "postId": "1", "postUrl": f"https://www.instagram.com/p/{code}/", "source": f"https://www.instagram.com/reel/{code}/", **kw}


# 3 real comments and their posts (probe of 2026-12-09), without author fields and with made-up comment ids
REAL = json.loads((Path(__file__).parent / "fixtures" / "instagram_comments.json").read_text(encoding="utf-8"))


def make(outcomes):
    client = FakeApify(outcomes)
    return instagram.build(base.source_config("instagram"), client=client, spent_usd=lambda: 0.0), client


def test_two_stages_and_inputs():
    collector, client = make({POSTS: [ok([post("orangeromania", "AAA", 9), post("digi.romania", "BBB", 9)])],
                              MAIN: [ok([comment(1)]), ok([comment(2, "BBB")])]})
    mentions = list(collector.collect(SINCE, 60))
    listing, first, _ = (c[2]["run_input"] for c in client.run_calls())
    assert listing["dataDetailLevel"] == "basicData" and "https://www.instagram.com/vodafone.romania" in listing["username"]
    assert first["postUrls"] == ["https://www.instagram.com/p/AAA/"] and first["includeCommenterProfiles"] is False
    assert first["personalData"] is False
    assert [m.brand_hint for m in mentions] == ["orange", "digi"]


def test_mapping_and_personal_data():
    collector, _ = make({POSTS: [ok([post("yoxomobile", "AAA", 9)])],
                         MAIN: [ok([comment(5, text="@maria.pop @yoxomobile iar nu merge aplicatia"),
                                    comment(6, ownerUsername="yoxomobile")])]})
    (m,) = collector.collect(SINCE, 60)
    assert (m.source, m.external_id, m.brand_hint, m.likes, m.author_id) == ("instagram", "5", "yoxo", 3, "u5")
    assert m.text == "@utilizator @yoxomobile iar nu merge aplicatia"
    assert m.url == "https://www.instagram.com/p/AAA/c/5/" and m.parent_title == "Noutati"
    assert "popescu" not in json.dumps(m.raw) and "scontent" not in json.dumps(m.raw) and "u5" not in json.dumps(m.raw)
    assert set(m.raw) <= instagram.RAW_KEYS


def test_real_results_go_through_the_runner_as_candidates(conn):
    collector, client = make({POSTS: [ok(REAL["posts"])], MAIN: [ok(REAL["comments"])]})
    summary = runner.run_collector(conn, collector, SINCE, 60, salt="s")
    assert (summary.collected, summary.candidates, summary.errors) == (3, 3, 0)
    rows = conn.execute("SELECT * FROM raw_mentions").fetchall()
    assert {(r["source"], r["brand_hint"], r["lang"]) for r in rows} == {("instagram", "digi", "ro")}
    assert all(r["parent_title"] and r["parent_url"] in client.run_calls()[1][2]["run_input"]["postUrls"] for r in rows)
    assert any("@orangeromania" in r["text"] for r in rows)  # another operator's handle is kept, people's are masked


@pytest.mark.parametrize("text,masked", [
    ("@digital_dan uite", "@utilizator uite"), ("intreaba @digi.romania.", "intreaba @digi.romania."),
    ("vezi @ana.pop.", "vezi @utilizator."), ("a@b", "a@b"),
])
def test_only_the_operators_handles_are_kept(text, masked):
    assert meta.mask_personal(text) == masked


def test_fallback_actor_input_and_fields():
    official = {"postUrl": "https://www.instagram.com/p/AAA/", "id": "5", "text": "Nu merge netul de ieri deloc", "ownerUsername": "x",
                "timestamp": "2026-11-21T08:00:00.000Z", "likesCount": 2, "repliesCount": 1, "owner": {"id": "u5", "username": "x"}}
    collector, client = make({POSTS: [ok([post("orangeromania", "AAA", 9)])], MAIN: [RuntimeError("down")], FB: [ok([official])]})
    (m,) = collector.collect(SINCE, 60)
    assert (m.external_id, m.likes, m.replies, m.author_id) == ("5", 2, 1, "u5")
    assert client.run_calls()[-1][2]["run_input"]["directUrls"] == ["https://www.instagram.com/p/AAA/"]


def test_registered_configured_and_disabled():
    cfg = base.source_config("instagram")
    assert "instagram" in base.implemented_sources() and cfg["enabled"] is False and cfg["max_items_cap"] == 2000
    for key in ("posts_actor", "posts_fallback_actor", "actor", "fallback_actor"):
        assert meta.price(cfg, cfg[key], "per_result_usd") > 0
