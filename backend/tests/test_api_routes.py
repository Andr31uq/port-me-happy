"""API tests: /overview, /matrix, /market, /mentions on a temporary database with synthetic rows.

The synthetic rows live only in the temporary DB (CLAUDE.md rule 1). The expected numbers in the
comments were computed by hand from the seed below.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from api.main import app
from db import db
from db.models import MentionAnalysis
from settings import settings

from .conftest import make_raw

BASE = "/api"


def _analysis(mid: str, relevant: bool = True, **fields) -> MentionAnalysis:
    migration = fields.pop("migration", {})
    opinions = fields.pop("opinions", [])
    return MentionAnalysis.model_validate(
        {
            "id": mid,
            "is_relevant": relevant,
            "language": "ro",
            "migration": migration,
            "opinions": [
                {"brand": b, "category": c, "sentiment": s, "driver": d, "evidence": "ev"} for b, c, s, d in opinions
            ],
            **fields,
        }
    )


def _add(conn: sqlite3.Connection, ext: str, source: str, created: str, analysis: dict | None, **raw) -> str:
    row = make_raw(ext, source=source, created_at=created, id=db.mention_id(source, ext), **raw)
    db.upsert_raw_mention(conn, row)
    if analysis is not None:
        county = analysis.pop("county", None)
        db.save_analysis(
            conn, _analysis(row["id"], **analysis), model="test", prompt_version="t", county=county
        )
    conn.commit()
    return row["id"]


@pytest.fixture
def api_db(db_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "demo_mode", False)
    return db_path


@pytest.fixture
def client(api_db):
    return TestClient(app)


@pytest.fixture
def seeded(api_db, conn):
    """Eight relevant/irrelevant mentions; see the expected figures in the tests."""
    ids = {}
    ids["M1"] = _add(
        conn, "m1", "youtube", "2026-12-08T10:00:00Z",
        dict(
            county="BC", churn_intent="decided", summary="Prețuri mari la Vodafone",
            migration={"from": "vodafone", "to": "digi", "status": "declared"},
            opinions=[("vodafone", "pricing", -0.8, "PUSH"), ("digi", "pricing", 0.6, "PULL")],
        ),
        text="Prețuri mari la Vodafone, trec la Digi",
    )  # fmt: skip
    ids["M2"] = _add(
        conn, "m2", "reddit", "2026-12-07T09:00:00Z",
        dict(
            county="CJ", churn_intent="considering",
            opinions=[("vodafone", "customer_care", -0.4, "PUSH"), ("vodafone", "pricing", -0.6, "NONE")],
        ),
    )  # fmt: skip
    ids["M3"] = _add(
        conn, "m3", "youtube", "2026-12-02T10:00:00Z",
        dict(
            county="BC",
            opinions=[("vodafone", "network_quality", 0.5, "STAY"), ("orange", "network_quality", 0.3, "NONE")],
        ),
    )  # fmt: skip
    ids["M4"] = _add(
        conn, "m4", "trustpilot", "2026-11-30T08:00:00Z",
        dict(opinions=[("orange", "pricing", -0.2, "NONE"), ("yoxo", "pricing", 0.9, "PULL")]),
    )  # fmt: skip
    ids["M5"] = _add(
        conn, "m5", "youtube", "2026-12-05T08:00:00Z",
        dict(
            county="CJ", churn_intent="decided",
            migration={"from": "orange", "to": "digi", "status": "declared"},
            opinions=[("orange", "pricing", -0.9, "PUSH"), ("digi", "network_quality", 0.4, "NONE")],
        ),
        created_at_estimated=1,
    )  # fmt: skip
    ids["M6"] = _add(
        conn, "m6", "facebook", "2026-12-06T08:00:00Z",
        dict(opinions=[("telekom", "pricing", -0.5, "PUSH")]),
    )  # fmt: skip
    ids["M7"] = _add(conn, "m7", "youtube", "2026-12-06T09:00:00Z", dict(relevant=False))
    ids["M8"] = _add(conn, "m8", "reddit", "2026-12-06T10:00:00Z", None)  # pending, candidate
    ids["M9"] = _add(
        conn, "m9", "reddit", "2026-12-06T11:00:00Z", None,
        is_candidate=0, analysis_status="skipped", skip_reason="no_brand",
    )  # fmt: skip
    return ids


def get(client: TestClient, path: str, **params):
    response = client.get(f"{BASE}{path}", params=params)
    return response


def kpi(body: dict, brand: str) -> dict:
    return next(k for k in body["kpis"] if k["brand"] == brand)


# --- empty database ---------------------------------------------------------


def test_empty_db_returns_200_with_empty_lists(client):
    over = get(client, "/overview")
    assert over.status_code == 200
    body = over.json()
    assert body["totals"] == {"collected": 0, "candidates": 0, "analyzed": 0, "relevant": 0}
    assert body["trend"] == [] and body["rising_topics"] == [] and body["rising_window"] is None
    assert [k["brand"] for k in body["kpis"]] == ["orange", "yoxo", "digi", "vodafone"]
    for k in body["kpis"]:
        assert k["n"] == 0
        assert k["avg_sentiment"] is None and k["churn_pct"] is None and k["share_of_voice_pct"] is None
        assert k["noise_per_million"] is None and k["negative_noise_per_million"] is None
    assert get(client, "/matrix").json() == []
    page = get(client, "/mentions").json()
    assert page["items"] == [] and page["total"] == 0 and page["pages"] == 0


def test_unanalysed_db_shows_totals_only(api_db, conn, client):
    _add(conn, "p1", "youtube", "2026-12-01T10:00:00Z", None)
    _add(conn, "p2", "reddit", "2026-12-01T10:00:00Z", None, is_candidate=0, analysis_status="skipped")
    body = get(client, "/overview").json()
    assert body["totals"] == {"collected": 2, "candidates": 1, "analyzed": 0, "relevant": 0}
    assert all(k["n"] == 0 and k["share_of_voice_pct"] is None for k in body["kpis"])
    assert get(client, "/matrix").json() == []


# --- overview: definitions of ARHITECTURE section 8 --------------------------


def test_overview_totals(seeded, client):
    body = get(client, "/overview").json()
    assert body["totals"] == {"collected": 9, "candidates": 8, "analyzed": 7, "relevant": 6}
    assert body["relevant_total"] == 6


def test_overview_kpis_hand_computed(seeded, client):
    body = get(client, "/overview").json()
    vodafone = kpi(body, "vodafone")
    assert (vodafone["n"], vodafone["opinions_n"]) == (3, 4)
    assert vodafone["avg_sentiment"] == pytest.approx(-0.325)  # (-0.8 - 0.4 - 0.6 + 0.5) / 4
    assert (vodafone["churn_n"], vodafone["churn_pct"]) == (2, 66.7)  # M1 from=vodafone, M2 PUSH fallback
    assert vodafone["share_of_voice_pct"] == 50.0  # 3 / 6
    assert vodafone["customers_m"] == 7.548 and vodafone["customers_as_of"] == "2026-09-30"
    assert vodafone["noise_per_million"] == pytest.approx(0.4)  # 3 / 7.548
    assert (vodafone["negative_n"], vodafone["negative_noise_per_million"]) == (2, 0.26)

    orange = kpi(body, "orange")
    assert (orange["n"], orange["parent"]) == (3, "orange")
    assert orange["avg_sentiment"] == pytest.approx(-0.267)  # (0.3 - 0.2 - 0.9) / 3
    assert (orange["churn_n"], orange["churn_pct"]) == (1, 33.3)  # M5 (estimated date still counts)
    assert orange["noise_per_million"] == pytest.approx(0.33)

    digi = kpi(body, "digi")
    assert (digi["n"], digi["avg_sentiment"], digi["churn_n"], digi["churn_pct"]) == (2, 0.5, 0, 0.0)
    assert digi["share_of_voice_pct"] == pytest.approx(33.3)

    yoxo = kpi(body, "yoxo")
    assert (yoxo["n"], yoxo["parent"], yoxo["avg_sentiment"]) == (1, "orange", 0.9)
    assert yoxo["customers_m"] is None and yoxo["noise_per_million"] is None  # no separate figure
    assert yoxo["share_of_voice_pct"] == pytest.approx(16.7)


def test_overview_trend_is_weekly_and_skips_estimated_dates(seeded, client):
    trend = get(client, "/overview").json()["trend"]
    assert [(t["week_start"], t["brand"], t["n"], t["avg_sentiment"]) for t in trend] == [
        ("2026-11-30T00:00:00Z", "orange", 2, 0.05),
        ("2026-11-30T00:00:00Z", "vodafone", 1, 0.5),
        ("2026-11-30T00:00:00Z", "yoxo", 1, 0.9),
        ("2026-12-07T00:00:00Z", "digi", 1, 0.6),
        ("2026-12-07T00:00:00Z", "vodafone", 2, -0.6),
    ]  # M5 (estimated) is not in the trend


def test_overview_rising_topics(seeded, client):
    body = get(client, "/overview").json()
    assert body["rising_window"] == {
        "current_from": "2026-12-02", "current_to": "2026-12-08",
        "previous_from": "2026-11-25", "previous_to": "2026-12-01",
    }  # fmt: skip
    assert [
        (t["category"], t["n_current"], t["n_previous"], t["change_pct"], t["avg_sentiment"])
        for t in body["rising_topics"]
    ] == [
        ("customer_care", 1, 0, None, -0.4),
        ("network_quality", 1, 0, None, 0.4),
        ("pricing", 2, 1, 100.0, -0.267),
    ]


# --- matrix ------------------------------------------------------------------


def test_matrix_hand_computed(seeded, client):
    cells = {(c["brand"], c["category"]): (c["avg_sentiment"], c["n"]) for c in get(client, "/matrix").json()}
    assert cells == {
        ("digi", "network_quality"): (0.4, 1),
        ("digi", "pricing"): (0.6, 1),
        ("orange", "network_quality"): (0.3, 1),
        ("orange", "pricing"): (-0.55, 2),
        ("vodafone", "customer_care"): (-0.4, 1),
        ("vodafone", "network_quality"): (0.5, 1),
        ("vodafone", "pricing"): (-0.7, 2),
        ("yoxo", "pricing"): (0.9, 1),
    }  # telekom and non-relevant mentions are excluded


# --- market ------------------------------------------------------------------


def test_market_matches_yaml(client):
    body = get(client, "/market").json()
    assert body["mobile_customers_total"]["orange"] == {
        "value": 9.0, "as_of": "2026-06-30", "source": "raportare financiară operator"
    }  # fmt: skip
    assert body["segments_end_2025"]["digi"] == {"b2c": 6893000, "b2b": 404000, "prepay_active": 408000}
    assert body["segments_meta"] == {
        "as_of": "2025-12-31",
        "unit": "cartele SIM",
        "source": "estimare din cotele de piață ANCOM, final 2025",
    }


def test_market_segments_meta_null_when_block_missing_or_incomplete(client, monkeypatch):
    from api import config

    full = config.market()
    base = get(client, "/market").json()
    for variant in (
        {k: v for k, v in full.items() if k != "segments_end_2025_meta"},
        {**full, "segments_end_2025_meta": {"as_of": "2025-12-31", "unit": "cartele SIM"}},
    ):
        monkeypatch.setattr(config, "market", lambda v=variant: v)
        body = get(client, "/market").json()
        assert body["segments_meta"] is None
        assert {k: body[k] for k in base if k != "segments_meta"} == {
            k: base[k] for k in base if k != "segments_meta"
        }


# --- filters -----------------------------------------------------------------


def test_filter_period_is_inclusive_on_both_days(seeded, client):
    body = get(client, "/overview", **{"from": "2026-12-05", "to": "2026-12-07"}).json()
    assert body["relevant_total"] == 3  # M2 (12-07), M6 (12-06), M5 (12-05)
    body = get(client, "/overview", to="2026-12-02").json()
    assert body["relevant_total"] == 2  # M3 at 12-02T10:00 and M4
    assert body["totals"]["collected"] == 2


def test_filter_sources(seeded, client):
    body = get(client, "/overview", sources="reddit").json()
    assert body["relevant_total"] == 1 and kpi(body, "vodafone")["n"] == 1
    assert body["totals"]["collected"] == 3  # M2, M8, M9
    body = get(client, "/overview", sources="reddit,trustpilot").json()
    assert body["relevant_total"] == 2


def test_filter_county(seeded, client):
    body = get(client, "/overview", county="BC").json()
    assert body["relevant_total"] == 2 and kpi(body, "vodafone")["n"] == 2
    assert kpi(body, "orange")["n"] == 1
    assert [c["brand"] for c in get(client, "/matrix", county="CJ").json()] == [
        "digi", "orange", "vodafone", "vodafone"
    ]


def test_filter_brands_limits_kpis_but_not_share_denominator(seeded, client):
    body = get(client, "/overview", brands="digi").json()
    assert [k["brand"] for k in body["kpis"]] == ["digi"]
    assert body["kpis"][0]["share_of_voice_pct"] == pytest.approx(33.3)
    assert {c["brand"] for c in get(client, "/matrix", brands="yoxo,orange").json()} == {"yoxo", "orange"}
    assert get(client, "/overview", brands="telekom").json()["kpis"] == []


def test_filter_matrix_period(seeded, client):
    cells = get(client, "/matrix", **{"from": "2026-12-07"}).json()
    assert {(c["brand"], c["category"], c["n"]) for c in cells} == {
        ("vodafone", "customer_care", 1), ("vodafone", "pricing", 2), ("digi", "pricing", 1)
    }  # M1, M2


# --- mentions -----------------------------------------------------------------


def test_mentions_lists_relevant_newest_first_with_all_opinions(seeded, client):
    page = get(client, "/mentions").json()
    assert page["total"] == 6 and page["page"] == 1 and page["page_size"] == 20 and page["pages"] == 1
    ids = [m["id"] for m in page["items"]]
    assert ids == [seeded[k] for k in ("M1", "M2", "M6", "M5", "M3", "M4")]
    first = page["items"][0]
    assert first["created_at"] == "2026-12-08T10:00:00Z"
    assert first["migration"] == {"from_brand": "vodafone", "to_brand": "digi", "status": "declared"}
    assert [(o["brand"], o["driver"]) for o in first["opinions"]] == [("vodafone", "PUSH"), ("digi", "PULL")]
    assert first["county"] == "BC" and first["created_at_estimated"] is False
    assert page["items"][3]["created_at_estimated"] is True


def test_mentions_filters(seeded, client):
    def ids(**params) -> list[str]:
        body = get(client, "/mentions", **params).json()
        assert body["total"] == len(body["items"])
        return [m["id"] for m in body["items"]]

    assert ids(brand="telekom") == [seeded["M6"]]
    assert ids(brands="yoxo,telekom") == [seeded["M6"], seeded["M4"]]
    assert ids(category="customer_care") == [seeded["M2"]]
    assert ids(driver="PULL") == [seeded["M1"], seeded["M4"]]
    assert ids(brand="vodafone", driver="STAY") == [seeded["M3"]]
    assert ids(brand="vodafone", driver="PULL") == []  # PULL is on digi, not on vodafone
    assert ids(source="reddit") == [seeded["M2"]]
    assert ids(sources="reddit,facebook") == [seeded["M2"], seeded["M6"]]
    assert ids(sources="reddit", source="facebook") == []
    assert ids(county="CJ") == [seeded["M2"], seeded["M5"]]
    assert ids(**{"from": "2026-12-06", "to": "2026-12-07"}) == [seeded["M2"], seeded["M6"]]
    assert ids(q="preturi") == [seeded["M1"]]  # diacritics and case are ignored
    assert ids(q="PREȚURI MARI") == [seeded["M1"]]
    assert ids(q="100%") == []  # LIKE wildcards are escaped


def test_mentions_pagination(seeded, client):
    first = get(client, "/mentions", page_size=4).json()
    assert (first["total"], first["pages"], len(first["items"])) == (6, 2, 4)
    second = get(client, "/mentions", page_size=4, page=2).json()
    assert [m["id"] for m in second["items"]] == [seeded["M3"], seeded["M4"]]
    assert get(client, "/mentions", page_size=4, page=3).json()["items"] == []


# --- invalid parameters -> 422 -----------------------------------------------


@pytest.mark.parametrize("path", ["/overview", "/matrix", "/mentions"])
@pytest.mark.parametrize(
    "params",
    [
        {"from": "2026-13-01"},
        {"from": "01/12/2026"},
        {"to": "2026-12-1"},
        {"from": "2026-12-09", "to": "2026-12-01"},
        {"brands": "nokia"},
        {"brands": "orange,"},
        {"brands": ""},
        {"sources": "twitter"},
        {"county": "XX"},
        {"county": "bc"},
    ],
)
def test_invalid_filters_are_422(client, path, params):
    assert get(client, path, **params).status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"brand": "nokia"},
        {"category": "foo"},
        {"driver": "push"},
        {"source": "twitter"},
        {"page": 0},
        {"page_size": 0},
        {"page_size": 101},
        {"page": "x"},
    ],
)
def test_invalid_mention_params_are_422(client, params):
    assert get(client, "/mentions", **params).status_code == 422


# --- privacy, read-only, contract ---------------------------------------------


def test_responses_never_contain_raw_json_or_author_hash(seeded, client):
    texts = [
        client.get(f"{BASE}{p}").text
        for p in ("/overview", "/matrix", "/market", "/mentions", "/mentions?page_size=100")
    ]
    for text in texts:
        assert "raw_json" not in text and "author_hash" not in text
        assert "someone" not in text and '"abc"' not in text  # values of the seeded raw_json / author_hash


def test_connection_is_read_only(api_db):
    from api.deps import get_conn

    gen = get_conn()
    conn = next(gen)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO collect_requests (source, requested_at) VALUES ('x', 'y')")
    gen.close()


def test_openapi_has_response_models_for_the_new_routes():
    spec = app.openapi()
    for path in ("/api/overview", "/api/matrix", "/api/market", "/api/mentions"):
        schema = spec["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert "$ref" in schema or schema.get("type") == "array"
    assert "raw_json" not in json.dumps(spec) and "author_hash" not in json.dumps(spec)
