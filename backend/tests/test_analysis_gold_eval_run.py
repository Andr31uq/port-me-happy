"""gold_eval: running models on the gold set with the fake Claude client (no network) and the CLI.
Synthetic rows in temporary databases. Model ids below are test strings, passed the way the CLI passes them."""

import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import anthropic
import pytest
from pydantic import SecretStr

from analysis import extract, gold_eval, prompt
from db import db
from settings import settings

from .conftest import make_raw
from .test_analysis_extract import FakeClient, _http_error, batch_payloads, good_analysis, ok_response, response

HAIKU = "test-haiku-a"
SONNET = "test-sonnet-b"
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
LABELS = {"is_relevant": "1", "brand": "orange", "category": "network_quality", "sentiment": "neg",
          "driver": "PUSH", "migration": "none"}  # fmt: skip


@pytest.fixture(autouse=True)
def fixed_prices(monkeypatch):
    for family, prices in {"sonnet": (2.0, 10.0, 2.5, 0.1), "haiku": (0.1, 0.5, 0.125, 0.01)}.items():
        for kind, value in zip(("in", "out", "cache_write", "cache_read"), prices):
            monkeypatch.setattr(settings, f"price_{kind}_per_mtok_{family}", value)


def seed_gold(conn, n=3, *, status="pending"):
    ids = []
    for i in range(n):
        row = make_raw(f"gold{i}", text=f"Orange nu are semnal la mine in sat, mesaj sintetic {i}",
                       created_at=f"2026-12-01T10:00:0{i}Z", analysis_status=status)  # fmt: skip
        db.upsert_raw_mention(conn, row)
        db.save_gold_labels(conn, row["id"], LABELS, labeler="test")
        ids.append(row["id"])
    conn.commit()
    return ids


def run(conn, client, models=(HAIKU, SONNET), **kw):
    kw.setdefault("budget_usd", 70.0)
    return asyncio.run(gold_eval.run_models(conn, list(models), client=client, **kw))


def predictions(conn, model=None):
    sql = "SELECT mention_id, model, prompt_version, field, value FROM eval_predictions"
    rows = conn.execute(sql + (" WHERE model = ?" if model else ""), (model,) if model else ()).fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault((r["model"], r["mention_id"]), {})[r["field"]] = r["value"]
    return out


def test_two_models_write_only_eval_predictions(conn):
    ids = seed_gold(conn, 3)
    # one more gold mention that the pipeline already analyzed: its analysis must stay as it is
    done = make_raw("done0", text="Digi e ok la pret, mesaj sintetic", analysis_status="done")
    db.upsert_raw_mention(conn, done)
    conn.execute("INSERT INTO analyses (mention_id, model, prompt_version, is_relevant) VALUES (?, 'prod', 'v0', 1)",
                 (done["id"],))  # fmt: skip
    conn.execute("INSERT INTO opinions (mention_id, brand, category, sentiment, driver) VALUES (?, 'digi', 'pricing', 0.5, 'STAY')",
                 (done["id"],))  # fmt: skip
    db.save_gold_labels(conn, done["id"], {**LABELS, "brand": "digi"})
    conn.commit()
    before = {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("analyses", "opinions")}
    status_before = dict(conn.execute("SELECT id, analysis_status FROM raw_mentions").fetchall())

    client = FakeClient(lambda kw, n: ok_response(kw, usage=(100, 50, 10, 20)))
    runs = run(conn, client)

    assert [r.model for r in runs] == [HAIKU, SONNET]
    assert all(r.report.done == 4 and r.report.failed == 0 for r in runs)
    assert [c["model"] for c in client.messages.calls] == [HAIKU, SONNET]  # ids only from the arguments
    preds = predictions(conn)
    assert len(preds) == 8
    assert preds[(HAIKU, ids[0])] == LABELS  # orange / network_quality / -0.6 -> neg / PUSH
    assert preds[(SONNET, done["id"])]["brand"] == "orange"  # gold says digi: the fake model is wrong
    assert {r[0] for r in conn.execute("SELECT DISTINCT prompt_version FROM eval_predictions")} == {prompt.PROMPT_VERSION}
    usage = conn.execute("SELECT model, purpose, input_tokens, cache_read_tokens, cache_write_tokens FROM llm_usage").fetchall()
    assert [(u["model"], u["purpose"]) for u in usage] == [(HAIKU, "eval"), (SONNET, "eval")]
    assert all((u["input_tokens"], u["cache_read_tokens"], u["cache_write_tokens"]) == (100, 10, 20) for u in usage)
    # nothing written to the production tables, statuses untouched
    assert {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("analyses", "opinions")} == before
    assert dict(conn.execute("SELECT id, analysis_status FROM raw_mentions").fetchall()) == status_before


def test_eval_sends_the_production_request(conn):
    seed_gold(conn, 2)
    client = FakeClient(lambda kw, n: ok_response(kw))
    run(conn, client, models=[SONNET])
    (call,) = client.messages.calls
    assert call == extract.build_request(SONNET, batch_payloads(call))
    assert {p["text"][:6] for p in batch_payloads(call)} == {"Orange"}


def test_code_rules_apply_to_predictions(conn):
    ids = seed_gold(conn, 2)

    def responder(kw, n):
        out = []
        for p in batch_payloads(kw):
            a = good_analysis(p)
            if p["text"].endswith("0"):
                a["opinions"][0]["evidence"] = "text inventat"  # not in the mention: dropped by apply_rules
            else:
                a["language"] = "en"  # non-Romanian: not relevant by rule
            out.append(a)
        return response(json.dumps({"analyses": out}, ensure_ascii=False))

    run(conn, FakeClient(responder), models=[SONNET])
    preds = predictions(conn)
    assert preds[(SONNET, ids[0])] == {**dict.fromkeys(LABELS, ""), "is_relevant": "1", "migration": "none"}
    assert preds[(SONNET, ids[1])] == {**dict.fromkeys(LABELS, ""), "is_relevant": "0"}


def test_rerun_is_resumable_and_does_not_pay_twice(conn):
    seed_gold(conn, 3)
    client = FakeClient(lambda kw, n: ok_response(kw))
    run(conn, client, limit=2)
    assert len(client.messages.calls) == 2 and len(predictions(conn)) == 4
    runs = run(conn, client)  # only the third mention is new
    assert [(r.already_predicted, r.report.selected) for r in runs] == [(2, 1), (2, 1)]
    assert len(client.messages.calls) == 4 and len(predictions(conn)) == 6
    runs = run(conn, client)
    assert len(client.messages.calls) == 4 and all(r.report.selected == 0 for r in runs)
    runs = run(conn, client, models=[HAIKU], rerun=True)
    assert len(client.messages.calls) == 5 and runs[0].report.done == 3 and len(predictions(conn)) == 6


def test_budget_stop_before_any_call(conn):
    seed_gold(conn, 2)
    client = FakeClient(lambda kw, n: ok_response(kw))
    runs = run(conn, client, budget_usd=0.0)
    assert client.messages.calls == [] and predictions(conn) == {}
    assert all(r.report.stopped == "budget" and r.report.still_pending == 2 for r in runs)


def test_budget_stop_mid_run_and_extract_spend_counts(conn):
    seed_gold(conn, 4)
    db.log_llm_usage(conn, model=SONNET, purpose="extract", input_tokens=0, output_tokens=100_000)  # $1.00
    client = FakeClient(lambda kw, n: ok_response(kw, usage=(0, 100_000, 0, 0)))  # $1.00 per call
    runs = run(conn, client, models=[SONNET], batch_size=2, concurrency=1, budget_usd=2.005)
    assert len(client.messages.calls) == 1
    r = runs[0].report
    assert (r.done, r.still_pending, r.stopped) == (2, 2, "budget")
    assert db.llm_spend_usd(conn, extract.ANALYSIS_PURPOSES) == pytest.approx(2.0)


def test_api_errors_leave_no_prediction(conn):
    seed_gold(conn, 2)
    client = FakeClient(lambda kw, n: _http_error(anthropic.InternalServerError, 529))
    runs = run(conn, client, models=[SONNET], batch_size=1, concurrency=1)
    assert predictions(conn) == {} and runs[0].report.done == 0 and len(runs[0].report.errors) == 2
    assert conn.execute("SELECT COUNT(*) FROM llm_usage").fetchone()[0] == 0


def test_invalid_output_after_retries_counts_failed_without_inventing(conn):
    ids = seed_gold(conn, 1)
    client = FakeClient(lambda kw, n: response("garbage"))
    runs = run(conn, client, models=[HAIKU])
    r = runs[0].report
    assert (r.failed, r.done, r.invalid_responses, len(client.messages.calls)) == (1, 0, 2, 2)
    assert predictions(conn) == {}
    assert conn.execute("SELECT analysis_status FROM raw_mentions WHERE id = ?", (ids[0],)).fetchone()[0] == "pending"
    assert conn.execute("SELECT COUNT(*) FROM llm_usage WHERE purpose = 'eval'").fetchone()[0] == 2  # still logged
    report = gold_eval.accuracy_report(conn)
    (entry,) = report["models"]  # called, no prediction: listed, all wrong
    assert entry["without_prediction"] == 1 and entry["fields"]["brand"]["accuracy"] == 0.0


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_or_truncation_then_valid_retry(conn, stop):
    seed_gold(conn, 1)
    client = FakeClient(lambda kw, n: ok_response(kw, stop=stop) if n == 1 else ok_response(kw))
    runs = run(conn, client, models=[SONNET])
    assert runs[0].report.invalid_responses == 1 and runs[0].report.done == 1


def test_missing_price_fails_before_any_call(conn, monkeypatch):
    seed_gold(conn, 1)
    monkeypatch.setattr(settings, "price_out_per_mtok_sonnet", None)
    client = FakeClient(lambda kw, n: ok_response(kw))
    with pytest.raises(Exception, match="PRICE_OUT_PER_MTOK_SONNET"):
        run(conn, client)  # haiku first, but sonnet's price is checked before any call
    assert client.messages.calls == []


def test_estimate_makes_no_call_and_matches_the_extraction_formula(conn, monkeypatch):
    ids = seed_gold(conn, 3)
    monkeypatch.setattr(extract, "make_client", lambda: pytest.fail("estimate must not create a client"))
    db.save_eval_predictions(conn, ids[0], model=HAIKU, prompt_version=prompt.PROMPT_VERSION,
                             values=LABELS)  # fmt: skip
    conn.commit()
    est = {e.model: e for e in gold_eval.estimate_models(conn, [HAIKU, SONNET], batch_size=2)}
    assert (est[HAIKU].to_run, est[HAIKU].already_predicted) == (2, 1)
    assert est[SONNET].to_run == 3
    chars = sum(len(r[0]) for r in conn.execute("SELECT text FROM raw_mentions"))
    assert est[SONNET].cost == extract.estimate_cost(SONNET, 3, chars, 2)
    assert est[SONNET].cost.cost_usd > est[HAIKU].cost.cost_usd > 0
    assert gold_eval.estimate_models(conn, [HAIKU], rerun=True)[0].to_run == 3


def test_source_has_no_model_ids():
    for path in (Path(gold_eval.__file__), SCRIPTS / "gold_eval.py"):
        assert "claude-" not in path.read_text(encoding="utf-8")


def test_parse_models():
    assert gold_eval.parse_models(" a, b ,a,,") == ["a", "b"]
    assert gold_eval.parse_models(None) == []


# --- CLI -------------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch, db_path):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("gold_eval_script", SCRIPTS / "gold_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "analysis_budget_usd", 70.0)

    def run_cli(*argv):
        monkeypatch.setattr(sys, "argv", ["gold_eval.py", *argv])
        return module.main()

    return run_cli


def test_cli_help_lists_every_option(cli, capsys):
    with pytest.raises(SystemExit) as exc:
        cli("--help")
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for opt in ("--export-sample", "--out", "--seed", "--import-labels", "--models", "--limit", "--batch-size",
                "--concurrency", "--estimate", "--rerun", "--report", "--prompt-version", "--json"):  # fmt: skip
        assert opt in out


def test_cli_models_without_key_exits_nonzero_without_calls(cli, capsys, conn, monkeypatch):
    seed_gold(conn, 1)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(extract, "make_client", lambda: pytest.fail("no client without a key"))
    assert cli("--models", f"{HAIKU},{SONNET}") == 1
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
    assert conn.execute("SELECT COUNT(*) FROM llm_usage").fetchone()[0] == 0


def test_cli_estimate_needs_no_key(cli, capsys, conn, monkeypatch):
    seed_gold(conn, 2)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    assert cli("--models", HAIKU, "--estimate") == 0
    out = capsys.readouterr().out
    assert "ESTIMATE ONLY - no API call was made" in out and f"model {HAIKU}" in out and "to run 2" in out


def test_cli_models_runs_then_reports(cli, capsys, conn, monkeypatch, tmp_path):
    seed_gold(conn, 2)
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("test-key"))
    client = FakeClient(lambda kw, n: ok_response(kw))
    monkeypatch.setattr(extract, "make_client", lambda: client)
    out_json = tmp_path / "report.json"
    assert cli("--models", f"{SONNET},{HAIKU}", "--json", str(out_json)) == 0
    assert [c["model"] for c in client.messages.calls] == [SONNET, HAIKU]
    out = capsys.readouterr().out
    assert f"model {SONNET} · prompt {prompt.PROMPT_VERSION}" in out and "Recomandare:" in out
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert {m["model"] for m in data["models"]} == {SONNET, HAIKU}
    assert data["models"][0]["fields"]["brand"]["accuracy"] == 1.0


def test_cli_models_without_gold_labels(cli, capsys, conn, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("test-key"))
    assert cli("--models", HAIKU) == 1
    assert "--import-labels" in capsys.readouterr().err


def test_cli_import_labels_and_report(cli, capsys, conn, tmp_path):
    row = make_raw("cli0", text="Orange semnal slab, mesaj sintetic")
    db.upsert_raw_mention(conn, row)
    conn.commit()
    path = tmp_path / "labels.csv"
    path.write_bytes(f"mention_id;is_relevant;brand;category;sentiment;driver;migration\n{row['id']};1;Orange;pricing;NEG;push;none\n"
                     .encode("cp1250"))  # fmt: skip
    assert cli("--import-labels", str(path)) == 0
    assert "imported 1" in capsys.readouterr().out
    bad = tmp_path / "bad.csv"
    bad.write_text(f"mention_id,is_relevant,brand,category,sentiment,driver,migration\n{row['id']},1,orange,x,neg,PUSH,none\n",
                   encoding="utf-8")  # fmt: skip
    assert cli("--import-labels", str(bad)) == 1
    err = capsys.readouterr().err
    assert "NOT IMPORTED" in err and "line 2, column 'category', value 'x'" in err
    assert cli("--report") == 0
    assert "Gold set: 1 mentions" in capsys.readouterr().out


def test_cli_without_mode_is_a_usage_error(cli, capsys):
    assert cli() == 2
    assert cli("--models", " , ") == 2
