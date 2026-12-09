"""Trustpilot collector: both actors' output shapes, per-company runs, filters, config and a full pass.

Items follow the documented Apify Store schemas (09.12.2026); the fallback has no declared output
schema, so its shape here is an assumption to confirm on the first live probe. No real sample yet.
"""

import json
from datetime import datetime, timezone

import pytest
from pydantic import SecretStr

from collectors import base, runner, trustpilot
from collectors.base import CollectorUnavailable
from settings import settings
from tests.test_collectors_apify import FakeApify, ok

SINCE = datetime(2026, 6, 1, tzinfo=timezone.utc)
MAIN, FB = "automation-lab/trustpilot", "blackfalcondata/trustpilot-reviews-scraper"
CONFIG = {
    "actor": MAIN,
    "fallback_actor": FB,
    "companies": [
        {"name": "Orange Romania", "domain": "orange.ro", "url": "https://www.trustpilot.com/review/orange.ro", "brand_hint": "orange", "verified": True},
        {"name": "Digi Romania", "domain": "digi.ro", "brand_hint": "digi", "verified": True},
        {"name": "Vodafone Romania", "domain": "vodafone.ro", "brand_hint": "vodafone", "verified": False},
    ],
}


def review(**kw):
    item = {"reviewId": "r1", "authorName": "Ion Popescu", "rating": 2, "title": "Servicii proaste",
            "text": "Am semnal slab si suportul nu raspunde deloc la telefon.", "publishedDate": "2026-11-15T09:00:00.000Z",
            "country": "RO", "language": "ro", "verificationLevel": "verified",
            "reviewUrl": "https://ro.trustpilot.com/reviews/r1"}
    item.update(kw)
    return item


def fb_review(**kw):
    item = {"reviewId": "f1", "reviewUrl": "https://ro.trustpilot.com/reviews/f1", "rating": 5, "title": "Foarte bine",
            "text": "Internet rapid si pret bun, sunt multumit de serviciu.", "date": "2026-11-16T10:00:00Z",
            "reviewer": {"name": "Maria Ionescu", "id": "cons-9", "countryCode": "RO"}, "language": "ro"}
    item.update(kw)
    return item


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok"))


def make(outcomes, config=CONFIG, spent=0.0):
    client = FakeApify(outcomes)
    return trustpilot.build(config, client=client, spent_usd=lambda: spent), client


def test_one_run_per_verified_company_with_the_brand_of_its_page():
    collector, client = make({MAIN: [ok([review()]), ok([review(reviewId="r2")])]})
    mentions = list(collector.collect(SINCE, 100))
    assert [(m.external_id, m.brand_hint) for m in mentions] == [("r1", "orange"), ("r2", "digi")]
    assert [c[2]["run_input"]["companyUrls"] for c in client.run_calls()] == [
        ["https://www.trustpilot.com/review/orange.ro"], ["https://www.trustpilot.com/review/digi.ro"]]  # vodafone: unverified
    first = client.run_calls()[0][2]
    assert first["run_input"]["languages"] == ["ro"] and first["run_input"]["personalData"] is False
    assert first["run_input"]["maxReviewsPerCompany"] == 50 and first["max_items"] == 50
    assert first["run_input"]["publishedAfter"] == "2026-05-31" and first["run_input"]["includeCompanyInfo"] is False


def test_main_actor_mapping():
    collector, _ = make({MAIN: [ok([review()]), ok([])]})
    m = list(collector.collect(SINCE, 10))[0]
    assert m.text == "Servicii proaste\nAm semnal slab si suportul nu raspunde deloc la telefon."
    assert (m.rating, m.url, m.parent_url, m.parent_title, m.source) == (
        2.0, "https://ro.trustpilot.com/reviews/r1", "https://www.trustpilot.com/review/orange.ro", "Orange Romania", "trustpilot")
    assert m.created_at == datetime(2026, 11, 15, 9, tzinfo=timezone.utc) and m.author_id == "Ion Popescu"
    assert "Ion Popescu" not in json.dumps(m.raw) and "authorName" not in m.raw


def test_fallback_mapping_and_input_after_the_main_actor_fails():
    collector, client = make({MAIN: [("FAILED", [], None), ok([])], FB: [ok([fb_review()])]})
    mentions = list(collector.collect(SINCE, 10))
    assert [m.external_id for m in mentions] == ["f1"]
    m = mentions[0]
    assert (m.rating, m.author_id, m.brand_hint) == (5.0, "cons-9", "orange")
    assert "Maria Ionescu" not in json.dumps(m.raw) and "cons-9" not in json.dumps(m.raw)
    fb_input = [c for c in client.run_calls() if c[1] == FB][0][2]["run_input"]
    assert fb_input["countryOfReviewer"] == "RO" and fb_input["languages"] == ["ro"] and fb_input["companyDomains"] == ["orange.ro"]
    assert fb_input["personalData"] is False and fb_input["maxResults"] == 5 and fb_input["lookbackDays"] >= 1


def test_filters_country_language_old_empty_and_idless():
    items = [review(reviewId="de", country="DE"), review(reviewId="en", language="en"),
             review(reviewId="old", publishedDate="2025-01-01T00:00:00Z"), review(reviewId="empty", title="", text=""),
             review(reviewId=None, id=None), review(reviewId="ok", country=None)]
    collector, _ = make({MAIN: [ok(items), ok([])]})
    assert [m.external_id for m in collector.collect(SINCE, 20)] == ["ok"]
    fb = [fb_review(reviewer={"countryCode": "DE", "id": "x"}), fb_review(id="x", reviewId="g1", country="RO")]
    collector, _ = make({MAIN: [("FAILED", [], None), ok([])], FB: [ok(fb), ok([])]})
    assert [m.external_id for m in collector.collect(SINCE, 10)] == ["g1"]


def test_cost_budget_and_missing_token(monkeypatch):
    collector, client = make({MAIN: [ok([review()]), ok([review(reviewId="r2")])]})
    list(collector.collect(SINCE, 10))
    assert collector.est_cost_usd == pytest.approx(2 * (0.005 + 0.000575))
    blocked, client = make({MAIN: [ok([])]}, spent=9.999)
    with pytest.raises(Exception, match="budget"):
        list(blocked.collect(SINCE, 10))
    assert client.calls == []
    monkeypatch.setattr(settings, "apify_token", None)
    with pytest.raises(CollectorUnavailable):
        trustpilot.build(CONFIG, client=FakeApify({}))


def test_no_verified_company_page_is_unavailable():
    config = {**CONFIG, "companies": [{**c, "verified": False} for c in CONFIG["companies"]]}
    with pytest.raises(CollectorUnavailable, match="verified"):
        trustpilot.build(config, client=FakeApify({}))


def test_real_config_marks_only_confirmed_pages_as_verified(monkeypatch):
    cfg = base.source_config("trustpilot")
    assert "trustpilot" in base.implemented_sources() and cfg["enabled"] is False
    assert {c["domain"] for c in cfg["companies"]} == {"orange.ro", "yoxo.ro", "digi.ro", "vodafone.ro"}
    assert all(isinstance(c["verified"], bool) and c["brand_hint"] for c in cfg["companies"])
    # Opened on trustpilot.com on 2026-12-09: three profiles exist; yoxo.ro answers 404 (docs/RISKS.md R-50).
    assert {c["domain"] for c in trustpilot.active_companies(cfg)} == {"orange.ro", "digi.ro", "vodafone.ro"}
    assert cfg["refresh_limit"] == 50 and cfg["pricing"]["verified_at"] == "2026-12-09"
    monkeypatch.setattr(settings, "apify_token", None)  # the result must not depend on the machine's .env
    with pytest.raises(CollectorUnavailable):
        base.get_collector("trustpilot")  # no token: never starts


def test_full_pass_through_run_collector(conn):
    collector, _ = make({MAIN: [ok([review()]), ok([])]})
    summary = runner.run_collector(conn, collector, SINCE, 50, salt="salt")
    assert summary.error is None and summary.collected == 1
    cost = conn.execute("SELECT est_cost_usd FROM collection_runs WHERE source='trustpilot'").fetchone()[0]
    assert cost == pytest.approx(2 * 0.005 + 0.000575)
    row = conn.execute("SELECT raw_json, rating, brand_hint, author_hash FROM raw_mentions").fetchone()
    assert "Ion Popescu" not in row["raw_json"] and row["rating"] == 2 and row["brand_hint"] == "orange" and row["author_hash"]


def test_paused_source_is_refused_by_get_collector_and_softpedia_is_resumed():
    with pytest.raises(CollectorUnavailable, match="paused: because"):
        base.get_collector("softpedia", {"paused": "because"})
    cfg = base.source_config("softpedia")  # resumed by Andrei on 2026-12-09 (R-43)
    assert cfg["enabled"] is True and not cfg.get("paused")
    assert "softpedia" in base.enabled_sources()
    assert base.get_collector("softpedia").source == "softpedia"


def test_country_names_and_naive_since_are_accepted():
    items = [review(reviewId="a", country="Romania"), review(reviewId="b", country="ROU"), review(reviewId="c", country="Germany")]
    collector, _ = make({MAIN: [ok(items), ok([])]})
    assert [m.external_id for m in collector.collect(datetime(2026, 6, 1), 20)] == ["a", "b"]


def test_a_failed_company_page_does_not_stop_the_others():
    collector, client = make({MAIN: [RuntimeError("x"), ok([review(reviewId="d1")])], FB: [("FAILED", [], None)]})
    assert [m.external_id for m in collector.collect(SINCE, 20)] == ["d1"]
