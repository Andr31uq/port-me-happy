"""API tests for the Phase 2 and 3 screens: collect, retention, migrations, geo, alerts, quality.

Synthetic rows live only in a temporary database (CLAUDE.md rule 1); the expected figures were computed by
hand from the `screens` fixture.
"""

from __future__ import annotations

import json

import pytest

from api import config as api_config
from db import db
from settings import settings

from .test_api_routes import _add, api_db, client, get  # noqa: F401 - pytest fixtures

NEW_ROUTES = ["/retention?brand=orange", "/migrations", "/geo", "/geo/compare?counties=BC,CJ", "/alerts", "/quality", "/collect/sources"]


@pytest.fixture
def screens(api_db, conn):  # noqa: F811
    """A: vodafone->digi declared (BC). B: same, no url (BC). C: digi->orange considering (CJ).
    D: orange->orange loop. E: unknown->digi declared. F: vodafone->telekom declared. G: Orange fan (BC)."""

    def op(brand, category, sentiment, driver, evidence):
        return (brand, category, sentiment, driver), evidence

    def add(ext, created, *, url=None, confidence=0.5, ops=(), **fields):
        mid = _add(
            conn, ext, "youtube", created,
            {"confidence": confidence, "opinions": [o for o, _ in ops], **fields},
            text=f"[TEST] {ext}", url=url,
        )  # fmt: skip
        rows = conn.execute("SELECT id FROM opinions WHERE mention_id = ? ORDER BY id", (mid,)).fetchall()
        for row, (_, evidence) in zip(rows, ops, strict=True):
            conn.execute("UPDATE opinions SET evidence = ? WHERE id = ?", (evidence, row["id"]))
        conn.commit()
        return mid

    return {
        "A": add(
            "a", "2026-12-01T10:00:00Z", url="https://example.test/a", confidence=0.6, county="BC", churn_intent="done",
            migration={"from": "vodafone", "to": "digi", "status": "declared"},
            ops=[op("vodafone", "pricing", -0.8, "PUSH", "[TEST] scump A"), op("digi", "pricing", 0.6, "PULL", "[TEST] ieftin A")],
        ),
        "B": add(
            "b", "2026-12-02T10:00:00Z", confidence=0.95, county="BC", churn_intent="decided",
            migration={"from": "vodafone", "to": "digi", "status": "declared"},
            ops=[
                op("vodafone", "pricing", -0.6, "PUSH", "[TEST] scump B"),
                op("vodafone", "customer_care", -0.9, "PUSH", "[TEST] call center B"),
            ],
        ),
        "C": add(
            "c", "2026-12-03T10:00:00Z", url="https://example.test/c", county="CJ", churn_intent="considering",
            migration={"from": "digi", "to": "orange", "status": "considering"},
            ops=[op("digi", "network_quality", -0.5, "PUSH", "[TEST] semnal C")],
        ),
        "D": add(
            "d", "2026-12-03T11:00:00Z", migration={"from": "orange", "to": "orange", "status": "declared"},
            ops=[op("orange", "trust", 0.1, "NONE", "[TEST] D")],
        ),
        "E": add(
            "e", "2026-12-03T12:00:00Z", migration={"from": None, "to": "digi", "status": "declared"},
            ops=[op("digi", "pricing", 0.5, "PULL", "[TEST] E")],
        ),
        "F": add(
            "f", "2026-12-03T13:00:00Z", migration={"from": "vodafone", "to": "telekom", "status": "declared"},
            ops=[op("telekom", "pricing", 0.5, "PULL", "[TEST] F")],
        ),
        "G": add(
            "g", "2026-12-04T10:00:00Z", url="https://example.test/g", county="BC",
            ops=[op("orange", "network_quality", 0.9, "STAY", "[TEST] semnal bun G")],
        ),
    }  # fmt: skip


# --- empty database and shared rules -------------------------------------------


@pytest.mark.parametrize("path", NEW_ROUTES)
def test_empty_db_is_200(client, path):  # noqa: F811
    assert client.get(f"/api{path}").status_code == 200


def test_empty_db_bodies(client):  # noqa: F811
    r = get(client, "/retention", brand="digi").json()
    assert (r["n"], r["stay"], r["push"], r["pull"], r["barrier"]) == (0, [], [], [], [])
    assert r["leaving"] == {"n": 0, "pct": None, "considering_n": 0, "decided_n": 0, "done_n": 0}
    assert get(client, "/migrations").json()["flows"] == []
    assert get(client, "/geo").json()["coverage"] == {"relevant": 0, "with_county": 0, "pct": None, "by_source": []}
    assert get(client, "/alerts").json()["items"] == []
    q = get(client, "/quality").json()
    assert q["sources"] == [] and q["extract_cost_per_1000_usd"] is None and q["gold"]["recommendation"] is None


@pytest.mark.parametrize(
    "path",
    [
        "/retention",
        "/retention?brand=telekom",
        "/retention?brand=nope",
        "/mentions?leaving=telekom",
        "/geo?brand=telekom",
        "/geo/compare",
        "/geo/compare?counties=",
        "/geo/compare?counties=BC",
        "/geo/compare?counties=BC,BC",  # the same county twice is one county
        "/geo/compare?counties=B,BC,CJ,IS,TM",
        "/geo/compare?counties=BC,XX",
        "/geo/compare?counties=BC,cj",
        "/geo/compare?counties=BC,",
        "/geo/compare?counties=BC,CJ'--",
        "/geo/compare?counties=BC,CJ&brand=telekom",
        "/geo/compare?counties=BC,CJ&from=2026-13-01",
        "/alerts?hours=0",
        "/migrations?from=2026-13-01",
        "/mentions?migration_from=nope",
        "/mentions?migration_status=none",
        "/collect/requests/0",
    ],
)
def test_invalid_params_are_422(client, path):  # noqa: F811
    assert client.get(f"/api{path}").status_code == 422


def test_new_routes_never_expose_private_columns(screens, client):  # noqa: F811
    for path in [*NEW_ROUTES, "/retention?brand=vodafone", "/mentions?migration_to=digi"]:
        body = client.get(f"/api{path}").text
        assert "raw_json" not in body and "author_hash" not in body and "someone" not in body


# --- retention -----------------------------------------------------------------


def test_retention_distribution_and_quotes(screens, client):  # noqa: F811
    body = get(client, "/retention", brand="vodafone").json()
    assert (body["n"], body["push_n"], body["stay_n"]) == (2, 2, 0)
    pricing, care = body["push"]
    assert (pricing["category"], pricing["n"], pricing["pct"]) == ("pricing", 2, 66.7)
    # B has the higher confidence but no link, so A is quoted
    assert (pricing["quote"], pricing["url"], pricing["mention_id"]) == (
        "[TEST] scump A", "https://example.test/a", screens["A"],
    )  # fmt: skip
    assert (care["category"], care["n"], care["pct"], care["url"]) == ("customer_care", 1, 33.3, None)
    digi = get(client, "/retention", brand="digi").json()
    assert [(r["category"], r["n"]) for r in digi["pull"]] == [("pricing", 2)]


def test_retention_filters(screens, client):  # noqa: F811
    assert get(client, "/retention", brand="vodafone", county="CJ").json()["push"] == []
    assert get(client, "/retention", brand="vodafone", to="2026-12-01").json()["push_n"] == 1
    # `brands` is ignored: the screen shows one operator at a time
    assert get(client, "/retention", brand="vodafone", brands="orange").json()["push_n"] == 2


def test_retention_leaving_is_declared_intent_not_complaints(screens, conn, client):  # noqa: F811
    # H complains (PUSH) without leaving; I leaves Digi without naming it, so the complaint names it
    _add(conn, "h", "youtube", "2026-12-04T11:00:00Z", {"opinions": [("vodafone", "trust", -0.7, "PUSH")]})
    ninth = _add(
        conn, "i", "youtube", "2026-12-04T12:00:00Z",
        {"churn_intent": "considering", "opinions": [("digi", "billing", -0.7, "PUSH"), ("orange", "pricing", 0.2, "PULL")]},
    )  # fmt: skip
    vodafone = get(client, "/retention", brand="vodafone").json()
    assert (vodafone["n"], vodafone["push_n"]) == (3, 3)
    assert vodafone["leaving"] == {"n": 2, "pct": 66.7, "considering_n": 0, "decided_n": 1, "done_n": 1}
    assert get(client, "/retention", brand="digi").json()["leaving"]["considering_n"] == 2  # C, I
    assert get(client, "/retention", brand="orange").json()["leaving"]["n"] == 0  # in I it is the operator praised
    left = [m["id"] for m in get(client, "/mentions", leaving="digi").json()["items"]]
    assert left == [ninth, screens["C"]]


def test_leaving_is_the_same_everywhere(screens, client):  # noqa: F811
    kpis = {k["brand"]: k for k in get(client, "/overview").json()["kpis"]}
    for brand, kpi in kpis.items():
        leaving = get(client, "/retention", brand=brand).json()["leaving"]
        assert (leaving["n"], leaving["pct"]) == (kpi["churn_n"], kpi["churn_pct"])
        assert leaving["n"] == leaving["considering_n"] + leaving["decided_n"] + leaving["done_n"]
        assert get(client, "/mentions", leaving=brand).json()["total"] == leaving["n"]


# --- migrations ----------------------------------------------------------------


def test_migrations_chart_and_table(screens, client):  # noqa: F811
    body = get(client, "/migrations").json()
    assert (body["declared_n"], body["considering_n"], body["in_chart_n"]) == (5, 1, 2)
    assert [(x["source"], x["target"], x["value"], x["top_reason"], x["top_reason_n"]) for x in body["links"]] == [
        ("from:vodafone", "to:digi", 2, "pricing", 2)
    ]
    assert [(n["id"], n["value"]) for n in body["nodes"]] == [("from:vodafone", 2), ("to:digi", 2)]
    table = {(x["from_brand"], x["to_brand"], x["status"]): (x["n"], x["in_chart"]) for x in body["flows"]}
    assert table == {
        ("vodafone", "digi", "declared"): (2, True),
        ("orange", "orange", "declared"): (1, False),  # loop
        ("unknown", "digi", "declared"): (1, False),  # origin not named
        ("vodafone", "telekom", "declared"): (1, False),  # Telekom is an origin only
        ("digi", "orange", "considering"): (1, False),
    }


def test_migrations_brand_filter_and_source_mentions(screens, client):  # noqa: F811
    flows = get(client, "/migrations", brands="orange").json()["flows"]
    assert {(x["from_brand"], x["to_brand"]) for x in flows} == {("orange", "orange"), ("digi", "orange")}
    page = get(
        client, "/mentions", migration_from="vodafone", migration_to="digi", migration_status="declared"
    ).json()
    assert {m["id"] for m in page["items"]} == {screens["A"], screens["B"]}
    page = get(client, "/mentions", migration_from="unknown", migration_to="digi", migration_status="declared").json()
    assert [m["id"] for m in page["items"]] == [screens["E"]]


def test_every_flow_count_matches_its_mentions(screens, client):  # noqa: F811
    for x in get(client, "/migrations").json()["flows"]:
        page = get(
            client, "/mentions",
            migration_from=x["from_brand"], migration_to=x["to_brand"], migration_status=x["status"],
        ).json()  # fmt: skip
        assert page["total"] == x["n"], x


# --- geo -----------------------------------------------------------------------


def test_geo_per_county(screens, client):  # noqa: F811
    body = get(client, "/geo").json()
    # A, B, C, D, E, G speak about a KPI brand (F only about telekom); A, B, C, G have a county
    assert body["coverage"] == {
        "relevant": 6, "with_county": 4, "pct": 66.7, "by_source": [{"source": "youtube", "n": 4}],
    }  # fmt: skip
    bc, cj = body["counties"]
    assert (bc["county"], bc["n"], bc["churn_n"], bc["churn_pct"]) == ("BC", 3, 2, 66.7)
    assert bc["avg_sentiment"] == pytest.approx(-0.16)  # (-0.8 + 0.6 - 0.6 - 0.9 + 0.9) / 5
    assert (bc["negative_n"], bc["top_negative_category"], bc["top_negative_n"]) == (2, "pricing", 2)
    assert (cj["county"], cj["n"], cj["churn_n"]) == ("CJ", 1, 1)
    problems = {p["brand"]: [c["county"] for c in p["counties"]] for p in body["problems"]}
    assert problems == {"orange": [], "yoxo": [], "digi": ["CJ"], "vodafone": ["BC"]}


def test_geo_brand_and_county(screens, client):  # noqa: F811
    body = get(client, "/geo", brand="digi").json()
    # A mentions digi only as the destination, so digi is not the operator left there
    assert [(c["county"], c["n"], c["churn_n"]) for c in body["counties"]] == [("BC", 1, 0), ("CJ", 1, 1)]
    body = get(client, "/geo", county="CJ").json()
    assert [c["county"] for c in body["counties"]] == ["CJ"]
    assert body["coverage"]["pct"] == 66.7  # not trivially 100


def _compare(client, counties="BC,CJ", **params) -> dict:  # noqa: F811
    """{(county or "RO", brand): figures} from /geo/compare."""
    body = get(client, "/geo/compare", counties=counties, **params).json()
    return {(a["county"] or "RO", o["brand"]): o for a in [*body["counties"], body["national"]] for o in a["operators"]}


def test_geo_compare_per_operator_and_national(screens, client):  # noqa: F811
    body = get(client, "/geo/compare", counties="CJ,BC").json()
    assert [a["county"] for a in body["counties"]] == ["CJ", "BC"]  # the order asked for
    assert body["national"]["county"] is None
    for a in [*body["counties"], body["national"]]:
        assert [o["brand"] for o in a["operators"]] == ["orange", "yoxo", "digi", "vodafone"]
    cells = _compare(client)
    vodafone = cells["BC", "vodafone"]  # A, B
    assert (vodafone["n"], vodafone["churn_n"], vodafone["churn_pct"], vodafone["negative_pct"]) == (2, 2, 100.0, 100.0)
    assert vodafone["avg_sentiment"] == pytest.approx(-0.767)  # (-0.8 - 0.6 - 0.9) / 3
    assert (vodafone["top_negative_category"], vodafone["top_negative_n"]) == ("pricing", 2)
    # nationally also the mentions of unknown county: digi in A, C, E; orange in D, G
    digi = cells["RO", "digi"]
    assert (digi["n"], digi["churn_n"], digi["churn_pct"], digi["negative_n"]) == (3, 1, 33.3, 1)
    assert digi["avg_sentiment"] == pytest.approx(0.2)  # (0.6 - 0.5 + 0.5) / 3
    assert cells["RO", "orange"]["n"] == 2


def test_geo_compare_matches_the_map(screens, client):  # noqa: F811
    for brand in ("orange", "yoxo", "digi", "vodafone"):
        on_map = {c.pop("county"): c for c in get(client, "/geo", brand=brand).json()["counties"]}
        for (county, _), figures in _compare(client, brand=brand).items():
            figures = {k: v for k, v in figures.items() if k not in ("brand", "label")}
            if county in on_map:
                assert figures == on_map[county]
            elif county != "RO":
                assert figures["n"] == 0


def test_geo_compare_county_without_data_is_null_not_zero(screens, client):  # noqa: F811
    cells = _compare(client, "BC,IS")
    for brand in ("orange", "yoxo", "digi", "vodafone"):
        o = cells["IS", brand]
        assert o["n"] == 0
        assert o["avg_sentiment"] is o["churn_pct"] is o["negative_pct"] is o["top_negative_category"] is None
    # mentions, none of them negative: a real 0%, unlike the county above
    assert (cells["BC", "orange"]["n"], cells["BC", "orange"]["negative_pct"]) == (1, 0.0)


def test_geo_compare_on_an_empty_database(client):  # noqa: F811
    assert all(o["n"] == 0 and o["avg_sentiment"] is None for o in _compare(client).values())


def test_geo_compare_small_sample_keeps_its_n(api_db, conn, client):  # noqa: F811
    # n travels with every figure, so the screen can mark a sample under 10
    for county, count in (("BC", 10), ("CJ", 9)):
        for i in range(count):
            _add(conn, f"{county}{i}", "youtube", "2026-12-01T10:00:00Z",
                 {"county": county, "opinions": [("digi", "pricing", -0.5, "NONE")]})  # fmt: skip
    cells = _compare(client, brand="digi")
    assert [cells[a, "digi"]["n"] for a in ("BC", "CJ", "RO")] == [10, 9, 19]
    assert [cells[a, "digi"]["top_negative_n"] for a in ("BC", "CJ", "RO")] == [10, 9, 19]


def test_geo_compare_filters(screens, client):  # noqa: F811
    assert {b for _, b in _compare(client, brands="digi,vodafone")} == {"digi", "vodafone"}
    assert {b for _, b in _compare(client, brand="digi", brands="orange")} == {"digi"}  # same rule as /geo
    assert _compare(client, brands="telekom") == {}
    cells = _compare(client, to="2026-12-01")  # only A is left
    assert (cells["BC", "vodafone"]["n"], cells["RO", "vodafone"]["n"], cells["CJ", "digi"]["n"]) == (1, 1, 0)
    assert all(o["n"] == 0 for o in _compare(client, sources="reddit").values())
    # the counties compared are the ones asked for, whatever the county filter says
    assert _compare(client, county="IS") == _compare(client)


# --- alerts --------------------------------------------------------------------


def _alert(conn, window_end, ids, *, z=3.0, brand="vodafone", category="pricing", county=None):
    conn.execute(
        """INSERT INTO alerts (brand, category, county, window_start, window_end, neg_count, baseline_mean,
                               baseline_std, z, summary, mention_ids, created_at)
           VALUES (?, ?, ?, ?, ?, 6, 1.0, 1.0, ?, '[TEST] rezumat', ?, ?)""",
        (brand, category, county, window_end, window_end, z, ids, db.utc_now()),
    )
    conn.commit()


def test_alerts_interval_is_about_the_window(screens, conn, client):  # noqa: F811
    _alert(conn, db.utc_now(), json.dumps([screens["A"], screens["B"], "gone"]))
    _alert(conn, "2026-01-01T06:00:00Z", "not json")  # a backtest over old data is not a new alert
    body = get(client, "/alerts").json()
    assert len(body["items"]) == 1 and body["older_n"] == 1
    alert = body["items"][0]
    assert alert["mentions_n"] == 3
    assert {q["quote"] for q in alert["quotes"]} == {"[TEST] scump A", "[TEST] scump B"}
    everything = get(client, "/alerts", hours=24 * 366).json()
    assert len(everything["items"]) == 2 and everything["older_n"] == 0
    assert get(client, "/alerts", brands="digi").json()["items"] == []


# --- collect -------------------------------------------------------------------


@pytest.fixture
def sources(monkeypatch):
    block = {
        "youtube": {"enabled": True},
        "reddit": {"enabled": False},
        "softpedia": {"enabled": True, "paused": "R-43"},
    }
    monkeypatch.setattr(api_config, "sources", lambda: block)


def test_collect_queues_once(sources, conn, client):  # noqa: F811
    first = client.post("/api/collect/youtube")
    assert first.status_code == 202
    assert first.json() == {"request_id": 1, "status": "queued", "already_active": False}
    again = client.post("/api/collect/youtube").json()
    assert again == {"request_id": 1, "status": "queued", "already_active": True}
    assert conn.execute("SELECT COUNT(*) FROM collect_requests").fetchone()[0] == 1

    db.finish_collect_request(conn, 1, status="done", items_new=4, items_analyzed=3, error=None)
    state = get(client, "/collect/requests/1").json()
    assert (state["status"], state["items_new"], state["items_analyzed"], state["error"]) == ("done", 4, 3, None)
    assert state["finished_at"].endswith("Z")
    assert client.post("/api/collect/youtube").json()["request_id"] == 2


def test_collect_refuses_what_cannot_run(sources, conn, client, monkeypatch):  # noqa: F811
    assert client.post("/api/collect/nope").status_code == 422
    assert client.post("/api/collect/reddit").status_code == 409  # disabled
    assert client.post("/api/collect/softpedia").status_code == 409  # paused
    assert get(client, "/collect/requests/99").status_code == 404
    monkeypatch.setattr(settings, "demo_mode", True)
    response = client.post("/api/collect/youtube")
    assert response.status_code == 409 and "demo" in response.json()["detail"].lower()
    assert conn.execute("SELECT COUNT(*) FROM collect_requests").fetchone()[0] == 0


def test_collect_while_the_worker_writes(sources, conn, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(db, "BUSY_TIMEOUT_MS", 50)
    conn.execute("BEGIN IMMEDIATE")  # the worker, in the middle of a batch of mentions
    response = client.post("/api/collect/youtube")
    assert response.status_code == 503 and "ocupată" in response.json()["detail"]
    conn.rollback()

    assert client.post("/api/collect/youtube").json()["request_id"] == 1
    conn.execute("BEGIN IMMEDIATE")
    again = client.post("/api/collect/youtube")  # the double click needs no write lock
    assert (again.status_code, again.json()["already_active"]) == (202, True)
    conn.rollback()


def test_collect_sources(sources, client):  # noqa: F811
    body = get(client, "/collect/sources").json()
    assert body["demo_mode"] is False
    assert [s["source"] for s in body["sources"] if s["enabled"]] == ["youtube"]


# --- quality -------------------------------------------------------------------


def test_quality_matches_the_tables(screens, conn, client, monkeypatch):  # noqa: F811
    conn.execute(
        """INSERT INTO collection_runs (source, started_at, finished_at, items_new, items_total, est_cost_usd, status)
           VALUES ('youtube', '2026-12-04T09:00:00Z', '2026-12-04T09:05:00Z', 7, 9, 0.25, 'done')"""
    )
    conn.execute(
        """INSERT INTO llm_usage (model, purpose, input_tokens, output_tokens, cache_read_tokens,
                                  cache_write_tokens, est_cost_usd, created_at)
           VALUES ('test-model', 'extract', 100, 50, 0, 0, 0.7, '2026-12-04T09:06:00Z'),
                  ('test-model', 'chat', 10, 5, 0, 0, 0.1, '2026-12-04T09:07:00Z')"""
    )
    conn.execute("INSERT INTO gold_labels VALUES (?, 'is_relevant', '0', 't')", (screens["A"],))
    conn.commit()
    body = get(client, "/quality").json()
    (src,) = body["sources"]
    assert (src["source"], src["collected"], src["analyzed"], src["relevant"], src["runs"]) == ("youtube", 7, 7, 7, 1)
    assert src["collect_cost_usd"] == pytest.approx(0.25)
    assert body["llm_total_usd"] == pytest.approx(0.8)
    assert body["extract_cost_per_1000_usd"] == pytest.approx(100.0)  # 0.7 / 7 * 1000
    assert body["budgets"]["chat"]["spent_usd"] == pytest.approx(0.1)
    assert body["runs"][0]["items_new"] == 7 and body["runs_total"] == 1
    assert body["gold"]["mentions"] == 1 and body["gold"]["models"] == [] and body["gold"]["recommendation"] is None
