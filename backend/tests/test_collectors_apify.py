"""Shared Apify runner against a fake client (no network): limits, personal data, cost, budget, fallback."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from collectors import apify
from collectors.apify import ActorSpec, ApifyError, ApifyRunner, BudgetExceeded
from collectors.base import CollectorUnavailable
from db import db
from settings import settings


class FakeDataset:
    def __init__(self, items, calls):
        self.items, self.calls = items, calls

    def list_items(self, *, offset=None, limit=None, **kw):
        self.calls.append(("list_items", offset, limit))
        return SimpleNamespace(items=self.items[offset : offset + limit], total=len(self.items))


class FakeActor:
    def __init__(self, client, name):
        self.client, self.name = client, name

    def call(self, **kwargs):
        self.client.calls.append(("call", self.name, kwargs))
        outcome = self.client.outcomes[self.name].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        status, items, usage = outcome
        self.client.datasets[f"ds-{self.name}"] = items
        return SimpleNamespace(id=f"run-{self.name}", status=status, default_dataset_id=f"ds-{self.name}", usage_total_usd=usage)


class FakeRunClient:
    def __init__(self, client, run_id):
        self.client, self.run_id = client, run_id

    def abort(self):
        self.client.calls.append(("abort", self.run_id))


class FakeApify:
    """actor(name).call(...) -> run; dataset(id).list_items(...). `outcomes[name]` is a list of
    exceptions or (status, items, usageTotalUsd) tuples, one per call."""

    def __init__(self, outcomes):
        self.outcomes, self.datasets, self.calls = outcomes, {}, []

    def actor(self, name):
        return FakeActor(self, name)

    def dataset(self, dataset_id):
        return FakeDataset(self.datasets[dataset_id], self.calls)

    def run(self, run_id):
        return FakeRunClient(self, run_id)

    def run_calls(self):
        return [c for c in self.calls if c[0] == "call"]


def spec(actor="main/actor", start=0.01, price=0.001, **kw) -> ActorSpec:
    return ActorSpec(
        actor=actor,
        build_input=lambda n: {"limit_field": n},
        start_fee_usd=start,
        unit_prices_usd=(price,),
        private_fields=lambda item: {"author_id": item.get("author")},
        **kw,
    )


def runner(client, budget=10.0, spent=0.0, **kw) -> ApifyRunner:
    return ApifyRunner(client, budget_usd=budget, spent_usd=lambda: spent, **kw)


def ok(items, usage=None):
    return ("SUCCEEDED", items, usage)


# a. max_items is mandatory and applied in three places
@pytest.mark.parametrize("bad", [None, 0, -5, True])
def test_run_without_a_positive_max_items_is_refused_before_any_call(bad):
    client = FakeApify({"main/actor": [ok([])]})
    with pytest.raises(ValueError):
        runner(client).run(spec(), None, bad)
    assert client.calls == []


def test_max_items_is_applied_in_input_platform_options_and_dataset_read():
    client = FakeApify({"main/actor": [ok([{"id": i} for i in range(30)])]})
    r = runner(client)
    _, items = r.run(spec(start=0.01, price=0.002), None, 7)
    call = client.run_calls()[0][2]
    assert call["run_input"]["limit_field"] == 7  # (1) actor input
    assert call["max_items"] == 7  # (2) platform option
    assert call["max_total_charge_usd"] == Decimal("0.024")  # 0.01 + 7 * 0.002
    assert len(items) == 7  # (3) never more than max_items items read
    assert call["wait_duration"] and call["run_timeout"]  # h. timeout


# b. personalData false and scrubbing of author data
def test_person_data_flag_is_sent_and_author_fields_are_scrubbed():
    item = {
        "id": "x", "text": "ok", "author": "real_username", "authorName": "Real Name",
        "authorFlair": "f", "avatarUrl": "http://a", "bodyHtml": "<p>x</p>", "media": {"u": 1},
        "reviewer": {"name": "N", "id": "7"}, "nested": {"profileUrl": "http://p", "keep": 1}, "reviewUrl": "http://r/1",
    }
    client = FakeApify({"main/actor": [ok([item])]})
    _, items = runner(client).run(spec(), None, 5)
    assert client.run_calls()[0][2]["run_input"]["personalData"] is False
    assert items[0].data == {"id": "x", "text": "ok", "nested": {"keep": 1}, "reviewUrl": "http://r/1"}
    assert items[0].private == {"author_id": "real_username"}
    assert "real_username" not in str(items[0].data) and "Real Name" not in str(items[0].data)


# c. cost
def test_cost_is_start_fee_plus_items_or_the_real_cost_when_known():
    client = FakeApify({"main/actor": [ok([{"id": 1}, {"id": 2}]), ok([{"id": 3}], usage=0.5)]})
    r = runner(client)
    r.run(spec(start=0.01, price=0.001), None, 10)
    assert r.cost_usd == pytest.approx(0.012)
    r.run(spec(start=0.01, price=0.001), None, 10)
    assert r.cost_usd == pytest.approx(0.012 + 0.5)  # usageTotalUsd wins


def test_failed_runs_still_cost_money():
    client = FakeApify({"main/actor": [RuntimeError("boom"), ("FAILED", [], None), ("FAILED", [], 0.07)]})
    r = runner(client)
    for expected in (0.01, 0.02, 0.09):
        with pytest.raises(ApifyError):
            r.run(spec(start=0.01), None, 3)
        assert r.cost_usd == pytest.approx(expected)


def test_run_that_outlives_the_wait_is_aborted():
    client = FakeApify({"main/actor": [("RUNNING", [], None)]})
    with pytest.raises(ApifyError, match="RUNNING"):
        runner(client).run(spec(), None, 3)
    assert ("abort", "run-main/actor") in client.calls


# d. budget
def test_budget_stops_before_any_call_with_a_clear_message():
    client = FakeApify({"main/actor": [ok([])]})
    with pytest.raises(BudgetExceeded) as err:
        runner(client, budget=10.0, spent=9.99).run(spec(start=0.01, price=0.001), None, 100)
    assert client.calls == []
    message = str(err.value)
    assert "9.99" in message and "0.11" in message and "10.00" in message  # spent, run max, cap


def test_budget_counts_the_failed_attempt_of_the_same_collection():
    client = FakeApify({"main/actor": [RuntimeError("down")], "fb/actor": [ok([])]})
    r = runner(client, budget=0.04)
    with pytest.raises(BudgetExceeded):
        r.run(spec("main/actor", start=0.02, price=0.001), spec("fb/actor", start=0.02, price=0.001), 1)
    assert [c[1] for c in client.run_calls()] == ["main/actor"]  # fallback never started
    assert r.cost_usd == pytest.approx(0.02)


def test_default_spend_source_reads_the_live_database_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "db_path", tmp_path / "missing.db")
    assert apify.db_spend_usd() == 0.0  # no database yet
    path = tmp_path / "voc.db"
    db.init_db(path)
    conn = db.connect(path)
    run_id = db.start_collection_run(conn, "reddit")
    db.finish_collection_run(conn, run_id, items_new=0, items_total=0, est_cost_usd=1.25, error=None)
    conn.commit()
    conn.close()
    monkeypatch.setattr(settings, "db_path", path)
    assert apify.db_spend_usd() == pytest.approx(1.25)


# e. fallback
def test_fallback_runs_once_with_its_own_input_when_main_fails():
    client = FakeApify({"main/actor": [("FAILED", [], None)], "fb/actor": [ok([{"id": "a"}])]})
    fb = ActorSpec("fb/actor", lambda n: {"maxResults": n}, 0.005, (0.0002,), lambda i: {})
    used, items = runner(client).run(spec(), fb, 4)
    assert used.actor == "fb/actor" and len(items) == 1
    assert client.run_calls()[1][2]["run_input"] == {"maxResults": 4, "personalData": False}


def test_zero_results_is_not_a_failure():
    client = FakeApify({"main/actor": [ok([])], "fb/actor": [ok([{"id": 1}])]})
    used, items = runner(client).run(spec(), spec("fb/actor"), 4)
    assert used.actor == "main/actor" and items == []
    assert len(client.run_calls()) == 1


def test_error_rises_when_main_and_fallback_both_fail():
    client = FakeApify({"main/actor": [RuntimeError("a")], "fb/actor": [("FAILED", [], None)]})
    with pytest.raises(ApifyError):
        runner(client).run(spec(), spec("fb/actor"), 4)
    assert len(client.run_calls()) == 2


# f. pagination
def test_dataset_is_read_page_by_page_past_1000_rows():
    client = FakeApify({"main/actor": [ok([{"id": i} for i in range(2500)])]})
    _, items = runner(client, page_size=1000).run(spec(), None, 5000)
    assert len(items) == 2500
    assert [c[1:] for c in client.calls if c[0] == "list_items"] == [(0, 1000), (1000, 1000), (2000, 1000)]


# g. token
def test_missing_token_is_collector_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", None)
    with pytest.raises(CollectorUnavailable, match="APIFY_TOKEN"):
        apify.make_runner({})


def test_token_is_redacted_from_errors_and_not_in_the_client_url(monkeypatch):
    monkeypatch.setattr(settings, "apify_token", SecretStr("tok-SECRET-123"))
    client = FakeApify({"main/actor": [RuntimeError("401 for token tok-SECRET-123")]})
    r = apify.make_runner({}, client=client, spent_usd=lambda: 0.0)
    with pytest.raises(ApifyError) as err:
        r.run(spec(), None, 2)
    assert "tok-SECRET-123" not in str(err.value) and "***" in str(err.value)
    from apify_client import ApifyClient

    real = ApifyClient("tok-SECRET-123")
    assert "tok-SECRET-123" not in str(real.actor("a/b")._base_url)  # sent in the Authorization header
    assert real._http_client._headers["Authorization"] == "Bearer tok-SECRET-123"


def test_parse_time_and_as_int():
    assert apify.parse_time("2026-12-01T10:00:00Z") == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    assert apify.parse_time("2026-12-01") == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert apify.parse_time("nope") is None and apify.as_int(True) is None and apify.as_int(3) == 3


# review fixes
def test_scrub_drops_undeclared_identity_fields():
    item = {"name": "X", "creator": "c", "poster": "p", "submitter": "s", "createdBy": "a", "approvedBy": "b",
            "removedBy": "r", "lastEditedBy": "e", "ownerName": "o", "sender": "s", "replyTo": "u", "modNote": "m",
            "distinguished": "moderator", "text": "keep", "score": 3, "reviewUrl": "u"}
    assert apify.scrub(item) == {"text": "keep", "score": 3, "reviewUrl": "u"}


def test_client_side_cut_when_the_dataset_returns_more_than_asked():
    class Greedy(FakeDataset):
        def list_items(self, *, offset=None, limit=None, **kw):
            return SimpleNamespace(items=self.items[offset:], total=len(self.items))

    client = FakeApify({"main/actor": [ok([{"id": i} for i in range(30)])]})
    client.dataset = lambda dataset_id: Greedy(client.datasets[dataset_id], client.calls)
    _, items = runner(client).run(spec(), None, 7)
    assert len(items) == 7


class _TwoRuns(apify.ApifyCollector):
    source = "x"

    def plan(self, since, max_items):
        return [(spec("a/actor"), None, 3, "A"), (spec("b/actor"), None, 3, "B")]

    def map_item(self, spec, item, since, context):
        from db.models import RawMention
        return RawMention(source="reddit", external_id=str(item.data["id"]), text="t", created_at=since, raw={})


def test_one_failed_run_does_not_stop_the_next_and_all_failed_raises():
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    client = FakeApify({"a/actor": [RuntimeError("x")], "b/actor": [ok([{"id": 1}])]})
    c = _TwoRuns({}, runner(client))
    assert [m.external_id for m in c.collect(since, 10)] == ["1"]
    client = FakeApify({"a/actor": [RuntimeError("x")], "b/actor": [RuntimeError("y")]})
    with pytest.raises(ApifyError):
        list(_TwoRuns({}, runner(client)).collect(since, 10))
