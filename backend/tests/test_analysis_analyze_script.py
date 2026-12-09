"""scripts/analyze.py: --estimate (no API call) and the clean exit without ANTHROPIC_API_KEY."""

import importlib.util
import math
import sys
from pathlib import Path

import pytest

from analysis import extract
from db import db
from settings import settings

from .conftest import make_raw

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.fixture
def analyze(monkeypatch, db_path):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("analyze_script", SCRIPTS / "analyze.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "extract_model", "claude-sonnet-5-5")
    monkeypatch.setattr(settings, "analysis_budget_usd", 70.0)
    for kind, value in {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.1}.items():
        monkeypatch.setattr(settings, f"price_{kind}_per_mtok_sonnet", value)

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["analyze.py", *argv])
        return module.main()

    return run


def test_estimate_on_empty_db(analyze, capsys):
    assert analyze("--pending", "--estimate") == 0
    out = capsys.readouterr().out
    assert "ESTIMATE ONLY - no API call was made" in out
    assert "pending candidates: 0" in out
    assert "estimated cost: $0.00" in out
    assert "remaining: $70.00" in out


def test_estimate_without_database_file(analyze, capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "db_path", tmp_path / "missing" / "voc.db")
    assert analyze("--pending", "--estimate") == 0
    assert "0 pending candidates" in capsys.readouterr().out


def test_estimate_with_candidates(analyze, capsys, conn):
    texts = ["Orange " + "x" * 293, "Digi " + "y" * 595]  # 300 + 600 characters
    for i, text in enumerate(texts):
        db.upsert_raw_mention(conn, make_raw(f"e{i}", text=text))
    db.upsert_raw_mention(conn, make_raw("s", text="z" * 1000, is_candidate=0, analysis_status="skipped"))
    db.upsert_raw_mention(conn, make_raw("d", text="w" * 1000, analysis_status="done"))
    db.log_llm_usage(conn, model="claude-sonnet-5-5", purpose="extract", input_tokens=0, output_tokens=500_000)  # $5
    conn.commit()

    est = extract.estimate(conn, model="claude-sonnet-5-5", batch_size=1, concurrency=5)
    assert (est.pending, est.batches, est.text_chars) == (2, 2, 900)
    sys_tokens = extract.system_prompt_tokens()
    expected = (
        (300 + 2 * 40) * 2.0          # 900 chars / 3 + envelope, input price
        + 2 * 400 * 10.0              # output
        + sys_tokens * 2.5            # one cache write (warm-up call)
        + sys_tokens * 0.1            # one cache read
    ) / 1_000_000 * 1.10
    assert est.cost_usd == pytest.approx(expected)
    assert est.spent_usd == pytest.approx(5.0)

    assert analyze("--pending", "--estimate", "--batch-size", "1") == 0
    out = capsys.readouterr().out
    assert "pending candidates: 2" in out and "batches of 1: 2" in out
    assert f"estimated cost: ${expected:.2f}" in out
    assert "already spent (extract+eval): $5.00" in out and "remaining: $65.00" in out
    assert "fits in the remaining budget" in out
    assert math.isclose(est.remaining_usd, 65.0)


def test_estimate_over_budget_is_flagged(analyze, capsys, conn, monkeypatch):
    db.upsert_raw_mention(conn, make_raw("e0", text="Orange " + "x" * 3000))
    conn.commit()
    monkeypatch.setattr(settings, "analysis_budget_usd", 0.001)
    assert analyze("--pending", "--estimate") == 0
    assert "EXCEEDS the remaining budget" in capsys.readouterr().out


def test_estimate_does_not_need_the_api_key(analyze, capsys, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    assert analyze("--pending", "--estimate") == 0


def test_run_without_api_key_exits_cleanly(analyze, capsys, monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    assert analyze("--pending", "--limit", "5") == 1
    err = capsys.readouterr().err
    assert "ANTHROPIC_API_KEY is not set" in err


@pytest.mark.parametrize("argv, flag, line", [
    ((), True, "search index: 4 vectors written"),
    (("--no-index",), False, None),
])  # fmt: skip
def test_run_updates_the_search_index_unless_told_not_to(analyze, capsys, monkeypatch, argv, flag, line):
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-test-0123456789"))
    seen: list[dict] = []

    def fake_run_pending(**kwargs):
        seen.append(kwargs)
        return extract.ExtractionReport(model="m", selected=4, done=4, indexed=4 if kwargs["update_index"] else None)

    monkeypatch.setattr(extract, "run_pending", fake_run_pending)
    assert analyze("--pending", "--limit", "4", *argv) == 0
    assert seen[0]["update_index"] is flag
    out = capsys.readouterr().out
    assert (line in out) if line else ("search index" not in out)


def test_run_says_when_the_index_was_not_updated(analyze, capsys, monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "anthropic_api_key", SecretStr("sk-ant-test-0123456789"))
    monkeypatch.setattr(extract, "run_pending", lambda **kw: extract.ExtractionReport(model="m", done=1))
    assert analyze("--pending") == 0
    assert "search index: not updated" in capsys.readouterr().out


def test_estimate_without_model_names_the_setting(analyze, capsys, monkeypatch):
    monkeypatch.setattr(settings, "extract_model", None)
    assert analyze("--pending", "--estimate") == 1
    assert "EXTRACT_MODEL is not set" in capsys.readouterr().err
