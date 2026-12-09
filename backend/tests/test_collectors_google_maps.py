"""Google Maps collector: mapping of REAL items (fixtures/google_maps_reviews.json, exported from the live probe
of 2026-12-09 with the reviewer fields absent, as `personalData: false` returns them), per-county runs, county
resolution, relative dates, the fallback actor and a full pass through the runner."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import SecretStr

from collectors import base, google_maps, runner
from settings import settings
from tests.test_collectors_apify import FakeApify, ok

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "google_maps_reviews.json").read_text(encoding="utf-8"))
SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)
MAIN, FB = google_maps.MAIN_ACTOR, google_maps.FALLBACK_ACTOR
CONFIG = {"actor": MAIN, "fallback_actor": FB, "only_counties": ["CJ", "B"], "places_per_query": 2,
          "operators": ["Orange", "Digi", "Vodafone"], "query_template": "magazin {operator} {county}"}


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok"))


def make(outcomes, config=CONFIG):
    client = FakeApify(outcomes)
    return google_maps.build(config, client=client, spent_usd=lambda: 0.0), client


def test_one_run_per_county_with_one_search_per_operator_and_the_caps():
    collector, client = make({MAIN: [ok(FIXTURE), ok([])]})
    list(collector.collect(SINCE, 120))
    first, second = (c[2] for c in client.run_calls())
    assert first["run_input"]["searchQueries"] == ["magazin Orange Cluj", "magazin Digi Cluj", "magazin Vodafone Cluj"]
    assert second["run_input"]["searchQueries"][0] == "magazin Orange București"
    ri = first["run_input"]
    assert (ri["language"], ri["region"], ri["personalData"], ri["reviewsOrigin"]) == ("ro", "RO", False, "google")
    assert first["max_items"] == 60 and ri["maxItems"] == 10 and ri["maxPlacesPerQuery"] == 2  # 120/2 counties, /6 places
    assert ri["includeAuthorDetails"] is False and ri["countAllReviews"] is False and ri["dateNewerThan"] == "2026-01-01"
    assert float(first["max_total_charge_usd"]) == pytest.approx(0.005 + 60 * 0.0005)


def test_all_42_areas_by_default_and_the_cap_is_split():
    cfg = {k: v for k, v in CONFIG.items() if k != "only_counties"}
    collector, _ = make({MAIN: [ok([])]}, cfg)
    plan = collector.plan(SINCE, 2000)
    assert len(plan) == 42 and {p[3] for p in plan} >= {"B", "CJ", "IF"} and plan[0][2] == 47


def test_mapping_of_real_items():
    collector, _ = make({MAIN: [ok(FIXTURE)]}, {**CONFIG, "only_counties": ["CJ"]})
    mentions = list(collector.collect(SINCE, 10))
    assert len(mentions) == 3
    m = mentions[0]
    assert (m.source, m.brand_hint, m.place_county, m.place_city, m.rating, m.likes) == (
        "google_maps", "vodafone", "CJ", "Cluj-Napoca", 1.0, 0)
    assert m.text == "Building closed. Not functional." and m.parent_title == "VODAFONE CLUJ"
    assert m.created_at == datetime(2026, 9, 1, 17, 16, 10, 517000, tzinfo=timezone.utc) and not m.created_at_estimated
    assert m.query == "search: magazin Vodafone Cluj" and m.url.startswith("https://www.google.com/maps/reviews/")
    assert m.author_id is None  # personalData=false returns no reviewer id
    assert mentions[1].created_at_estimated  # edited review: the date is the edit's (precision "unknown")


def test_raw_has_no_personal_field_and_only_whitelisted_keys():
    item = {**FIXTURE[0], "author_name": "Ion Popescu", "name": "Ion Popescu", "author_id": "111", "reviewerId": "111",
            "author_profile_url": "https://www.google.com/maps/contrib/111", "author_photo_url": "https://lh3/x",
            "reviewerPhotoUrl": "https://lh3/y", "isLocalGuide": True, "author_is_local_guide": True,
            "reviewerNumberOfReviews": 8, "author_review_count": 8, "review_text": FIXTURE[0]["text"]}
    collector, _ = make({MAIN: [ok([item])]}, {**CONFIG, "only_counties": ["CJ"]})
    m = list(collector.collect(SINCE, 10))[0]
    blob = json.dumps(m.raw, ensure_ascii=False)
    for needle in ("Ion Popescu", "contrib", "lh3", "isLocalGuide", "author", "reviewerPhoto", "review_text"):
        assert needle not in blob
    assert set(m.raw) <= google_maps.RAW_KEYS and m.author_id == "111"  # the id travels only to be hashed


def test_places_that_are_not_operator_shops_and_unusable_items_are_skipped():
    fruit = {**FIXTURE[0], "review_id": "x1", "reviewId": "x1", "placeName": "Orange Fruit Market", "title": "Orange Fruit Market"}
    other = {**FIXTURE[0], "review_id": "x2", "reviewId": "x2", "placeName": "Magazin Alimentar", "title": "Magazin Alimentar"}
    empty = {**FIXTURE[0], "review_id": "x3", "reviewId": "x3", "text": ""}
    abroad = {**FIXTURE[0], "review_id": "x4", "reviewId": "x4", "countryCode": "DE"}
    old = {**FIXTURE[0], "review_id": "x5", "reviewId": "x5", "publishedAtDate": "2025-01-01T00:00:00.000Z"}
    collector, _ = make({MAIN: [ok([fruit, other, empty, abroad, old, {"place_found": False}])]}, {**CONFIG, "only_counties": ["CJ"]})
    mentions = list(collector.collect(SINCE, 10))
    assert [m.external_id for m in mentions] == ["x1"]  # "Orange Fruit Market" names the brand alias: documented limit


def test_html_line_breaks_in_the_text_become_newlines():
    item = {**FIXTURE[0], "review_id": "b1", "reviewId": "b1", "text": "Prima parte.<br><br>A doua parte."}
    collector, _ = make({MAIN: [ok([item])]}, {**CONFIG, "only_counties": ["CJ"]})
    assert list(collector.collect(SINCE, 10))[0].text == "Prima parte.\n\nA doua parte."


def test_relative_date_when_there_is_no_timestamp_is_estimated():
    item = {k: v for k, v in FIXTURE[2].items() if k not in ("publishedAtDate", "time_published")}
    item["publishAt"] = "acum 3 luni"
    collector, _ = make({MAIN: [ok([item])]}, {**CONFIG, "only_counties": ["CJ"]})
    m = list(collector.collect(SINCE, 10))[0]
    assert m.created_at_estimated and m.created_at == datetime(2026, 12, 9, 17, 50, 18, 83000, tzinfo=timezone.utc) - __import__("datetime").timedelta(days=90)


@pytest.mark.parametrize("label,days", [
    ("acum 3 luni", 90), ("acum o lună", 30), ("acum un an", 365), ("acum 2 săptămâni", 14), ("acum o săptămână", 7),
    ("acum 5 zile", 5), ("acum o zi", 1), ("2 months ago", 60), ("a year ago", 365), ("Modificat pe acum 9 luni", None), ("ieri", None), (None, None),
])
def test_relative_dates(label, days):
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    got = google_maps.relative_to_datetime(label, now)
    assert (None if got is None else (now - got).days) == days


@pytest.mark.parametrize("state,address,city,code", [
    ("Cluj County", None, None, "CJ"),
    ("Județul Cluj", None, None, "CJ"),
    (None, "Piața Mihai Viteazu 1, 400036 Cluj-Napoca", "Cluj-Napoca", "CJ"),
    (None, "Strada Memorandumului 5, Sibiu 550264, Romania", None, "SB"),
    (None, "Bd. Unirii 10, Sector 3, București", None, "B"),
    (None, "Calea Victoriei 1, București 010063", "București", "B"),
    (None, "Str. Principală 1, Otopeni 075100", "Otopeni", "IF"),
    (None, "Strada Cetății 3, Alba Iulia 510009", "Alba Iulia", "AB"),
    (None, "Str. X 1, Satulung", "Satulung", None),
    (None, None, None, None),
])
def test_county_resolution(state, address, city, code):
    assert google_maps.resolve_county(state, address, city) == code


def test_fallback_actor_input_and_mapping_after_the_main_actor_fails():
    fb_item = {"reviewId": "f1", "publishedAtDate": "2026-11-10T10:00:00.000Z", "publishAt": "acum o lună", "stars": 4,
               "text": "Personal amabil la magazinul din oras, am rezolvat repede portarea.", "title": "Orange Shop Iulius", "address": "Strada Alexandru Vaida Voevod 53B, Cluj-Napoca",
               "city": "Cluj-Napoca", "countryCode": "RO", "reviewUrl": "https://www.google.com/maps/reviews/data=f1", "likesCount": 2, "reviewerId": "999"}
    collector, client = make({MAIN: [RuntimeError("boom")], FB: [ok([fb_item])]}, {**CONFIG, "only_counties": ["CJ"]})
    m = list(collector.collect(SINCE, 60))[0]
    assert (m.external_id, m.brand_hint, m.place_county, m.rating, m.likes) == ("f1", "orange", "CJ", 4.0, 2)
    assert m.author_id == "999" and "999" not in json.dumps(m.raw)
    fb_call = [c for c in client.run_calls() if c[1] == FB][0][2]
    assert fb_call["run_input"]["personalData"] is False and fb_call["run_input"]["maxReviews"] == 10
    assert fb_call["run_input"]["startUrls"][0]["url"] == "https://www.google.com/maps/search/magazin+Orange+Cluj?hl=ro"
    assert fb_call["max_items"] == 60


def test_registered_and_configured_but_disabled():
    assert "google_maps" in base.implemented_sources()
    cfg = base.source_config("google_maps")
    # compass runs first since the live probes: memo23 limits non-paying accounts to 30 items per run
    assert cfg["enabled"] is False and cfg["actor"] == FB and cfg["fallback_actor"] == MAIN
    assert cfg["pricing"][MAIN]["per_review_usd"] == 0.0005


def test_full_pass_through_the_runner(conn):
    collector, _ = make({MAIN: [ok(FIXTURE)]}, {**CONFIG, "only_counties": ["CJ"]})
    summary = runner.run_collector(conn, collector, SINCE, 10, salt="s")
    assert (summary.collected, summary.new, summary.error) == (3, 3, None)
    row = conn.execute("SELECT * FROM raw_mentions WHERE external_id = ?", (FIXTURE[2]["reviewId"],)).fetchone()
    assert (row["brand_hint"], row["place_county"], row["place_city"], row["rating"], row["author_hash"]) == (
        "vodafone", "CJ", "Cluj-Napoca", 5.0, None)
    assert row["lang"] == "ro" and row["is_candidate"] == 1 and row["created_at_estimated"] == 0
    assert "Ion" not in row["raw_json"] and summary.est_cost_usd == pytest.approx(0.005 + 3 * 0.0005)
