"""gold_eval: label import (tolerant format, strict values, all or nothing), the main-opinion matching rule and
the accuracy report. All rows are synthetic, in temporary databases; no model is called here."""

import csv
import io

import pytest

from analysis import gold, gold_eval
from db import db
from db.models import GOLD_FIELDS, MentionAnalysis, Opinion
from settings import settings

from .conftest import make_raw

HEADER = [*gold.INFO_COLUMNS, *gold.LABEL_COLUMNS]


@pytest.fixture(autouse=True)
def fixed_prices(monkeypatch):
    for family, prices in {"sonnet": (2.0, 10.0, 2.5, 0.1), "haiku": (0.1, 0.5, 0.125, 0.01)}.items():
        for kind, value in zip(("in", "out", "cache_write", "cache_read"), prices):
            monkeypatch.setattr(settings, f"price_{kind}_per_mtok_{family}", value)


def seed(conn, n=4):
    ids = []
    for i in range(n):
        row = make_raw(f"g{i}", text=f"mențiune sintetică de test numărul {i} despre Orange și Digi")
        db.upsert_raw_mention(conn, row)
        ids.append(row["id"])
    conn.commit()
    return ids


def row(mention_id, is_relevant="", brand="", category="", sentiment="", driver="", migration="", labeler="", text="t"):
    values = {"mention_id": mention_id, "source": "youtube", "brand_detected": "orange", "url": "", "parent_title": "",
              "text": text, "is_relevant": is_relevant, "brand": brand, "category": category, "sentiment": sentiment,
              "driver": driver, "migration": migration, "labeler": labeler, "notes": ""}  # fmt: skip
    return [values[c] for c in HEADER]


def write_csv(path, rows, *, encoding="utf-8-sig", delimiter=",", header=HEADER):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.write_bytes(buf.getvalue().encode(encoding))
    return path


def stored(conn):
    out = {}
    for r in conn.execute("SELECT mention_id, field, value, labeler FROM gold_labels"):
        out.setdefault(r["mention_id"], {})[r["field"]] = r["value"]
    return out


# --- import: tolerated formats --------------------------------------------------


@pytest.mark.parametrize(
    ("encoding", "delimiter"),
    [("utf-8-sig", ","), ("utf-8", ";"), ("cp1250", ";"), ("utf-16", "\t"), ("utf-8-sig", ";")],
)
def test_import_tolerates_excel_formats(conn, tmp_path, encoding, delimiter):
    ids = seed(conn, 2)
    rows = [
        row(f" {ids[0].upper()} ", " 1 ", " Vodafone ", "PRICING", "Neg", "push", "Vodafone > Digi", " AB ",
            text="Text cu diacritice ăâî şi ţ (sedilă, ca în cp1250), plus ; si , in el"),
        [],  # blank row
        row(ids[1], "1", "orange", "network_quality", "neu", "None", "NONE", text="alt text"),
    ]
    path = write_csv(tmp_path / "labels.csv", rows, encoding=encoding, delimiter=delimiter)
    report = gold_eval.import_labels(conn, path)

    assert report.ok, [str(e) for e in report.errors]
    assert report.imported == 2 and report.blank_rows == 1
    assert report.delimiter == delimiter
    got = stored(conn)
    assert got[ids[0]] == {"is_relevant": "1", "brand": "vodafone", "category": "pricing", "sentiment": "neg",
                           "driver": "PUSH", "migration": "vodafone>digi"}  # fmt: skip
    assert got[ids[1]]["driver"] == "NONE" and got[ids[1]]["migration"] == "none"
    assert conn.execute("SELECT labeler FROM gold_labels WHERE mention_id = ?", (ids[0],)).fetchone()[0] == "AB"


def test_import_header_case_extra_columns_and_short_rows(conn, tmp_path):
    (mid,) = seed(conn, 1)
    header = ["Extra", " MENTION_ID ", "Is_Relevant", "Brand", "Category", "Sentiment", "Driver", "Migration"]
    rows = [["x", mid, "1", "digi", "pricing", "pos", "PULL", "unknown>digi", "trailing", "cells"]]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows, header=header))
    assert report.ok and report.imported == 1
    assert stored(conn)[mid]["migration"] == "unknown>digi"


def test_not_relevant_rows_keep_only_is_relevant(conn, tmp_path):
    a, b = seed(conn, 2)
    rows = [row(a, "0"), row(b, "0", brand="orange", category="pricing")]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert report.ok and report.imported == 2 and report.not_relevant == 2
    assert stored(conn) == {a: {"is_relevant": "0"}, b: {"is_relevant": "0"}}
    assert report.ignored_on_not_relevant == [3]  # header = line 1, first row = line 2


def test_unlabeled_rows_are_skipped_and_counted(conn, tmp_path):
    a, b, c = seed(conn, 3)
    rows = [row(a), row(b, "1", "orange", "pricing", "neg", "PUSH", "none"), row(c, labeler="AB")]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert report.ok and report.imported == 1 and report.skipped_unlabeled == 2
    assert set(stored(conn)) == {b}


def test_reimport_replaces_labels(conn, tmp_path):
    (mid,) = seed(conn, 1)
    gold_eval.import_labels(conn, write_csv(tmp_path / "a.csv", [row(mid, "1", "orange", "pricing", "neg", "PUSH", "none")]))
    gold_eval.import_labels(conn, write_csv(tmp_path / "b.csv", [row(mid, "0")]))
    assert stored(conn) == {mid: {"is_relevant": "0"}}


# --- import: errors (all or nothing) ----------------------------------------------


def test_unknown_value_is_reported_and_nothing_is_saved(conn, tmp_path):
    a, b = seed(conn, 2)
    rows = [row(a, "1", "orange", "pricing", "neg", "PUSH", "none"),  # valid, but must not be saved
            row(b, "1", "orange", "pret", "negativ", "PUSH", "none")]  # fmt: skip
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert not report.ok and report.imported == 0
    errs = {(e.line, e.column, e.value) for e in report.errors}
    assert errs == {(3, "category", "pret"), (3, "sentiment", "negativ")}
    assert "allowed:" in str(report.errors[0]) and "line 3" in str(report.errors[0])
    assert stored(conn) == {}


def test_partial_row_is_an_error(conn, tmp_path):
    (mid,) = seed(conn, 1)
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", [row(mid, "1", "orange", sentiment="neg")]))
    assert {(e.column, e.line) for e in report.errors} == {("category", 2), ("driver", 2), ("migration", 2)}
    assert all("partial" in e.message for e in report.errors)
    assert stored(conn) == {}


def test_missing_is_relevant_is_an_error(conn, tmp_path):
    (mid,) = seed(conn, 1)
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", [row(mid, brand="orange")]))
    assert [(e.column, e.message.split(";")[0]) for e in report.errors] == [("is_relevant", "missing")]


def test_unknown_mention_id_is_an_error(conn, tmp_path):
    (mid,) = seed(conn, 1)
    rows = [row(mid, "0"), row("f" * 40, "0")]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert [(e.line, e.column, e.value) for e in report.errors] == [(3, "mention_id", "f" * 40)]
    assert stored(conn) == {}


def test_duplicate_and_missing_mention_id(conn, tmp_path):
    (mid,) = seed(conn, 1)
    rows = [row(mid, "0"), row(mid, "0"), row("", "0")]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert [(e.line, e.column) for e in report.errors] == [(3, "mention_id"), (4, "mention_id")]
    assert "line 2" in report.errors[0].message


def test_missing_column_is_an_error(conn, tmp_path):
    header = [c for c in HEADER if c != "driver"]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", [], header=header))
    assert [(e.line, e.column) for e in report.errors] == [(1, "driver")]


def test_line_numbers_follow_multiline_text(conn, tmp_path):
    a, b = seed(conn, 2)
    rows = [row(a, "0", text="rând\npe\ntrei linii"), row(b, "1", "orange", "pricing", "neg", "PUSH", "x>y")]
    report = gold_eval.import_labels(conn, write_csv(tmp_path / "l.csv", rows))
    assert [(e.line, e.column, e.value) for e in report.errors] == [(5, "migration", "x>y")]


def test_undecodable_and_empty_files(conn, tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_bytes(b"mention_id,is_relevant\n\x81\x98\n")  # invalid UTF-8 and undefined in cp1250
    assert not gold_eval.import_labels(conn, bad).ok
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"\n\n")
    assert "empty" in gold_eval.import_labels(conn, empty).errors[0].message


@pytest.mark.parametrize(
    ("value", "expected"),
    [("none", "none"), (" None ", "none"), ("Vodafone>Digi", "vodafone>digi"), ("telekom > vodafone", "telekom>vodafone"),
     ("unknown>digi", "unknown>digi"), ("digi>digi", None), ("unknown>unknown", None), ("vodafone-digi", None),
     ("a>b>c", None), ("", None), ("rcs>digi", None)],
)  # fmt: skip
def test_parse_migration(value, expected):
    assert gold_eval.parse_migration(value) == expected


def test_legend_and_import_share_the_vocabulary():
    text = gold.legend()
    for value in (*gold.RELEVANT_VALUES, *gold.SENTIMENT_CLASSES, gold.MIGRATION_UNKNOWN_SIDE):
        assert value in text
    for f in GOLD_FIELDS:
        assert f in text


# --- matching -------------------------------------------------------------------


def op(brand, category, sentiment, driver="NONE"):
    return Opinion(brand=brand, category=category, sentiment=sentiment, driver=driver, evidence="x")


def analysis(opinions=(), **kw):
    data = {"id": "m", "is_relevant": True, "language": "ro", "opinions": list(opinions)}
    data.update(kw)
    return MentionAnalysis.model_validate(data)


def test_main_opinion_prefers_gold_brand_then_category_then_strongest():
    ops = [op("digi", "pricing", 0.9), op("orange", "pricing", -0.4), op("orange", "network_quality", -0.2),
           op("orange", "pricing", -0.8)]  # fmt: skip
    assert gold_eval.main_opinion(ops, "orange", "pricing") is ops[3]  # brand + category, max |sentiment|
    assert gold_eval.main_opinion(ops, "orange", "billing") is ops[3]  # no category match: strongest of the brand
    assert gold_eval.main_opinion(ops, "orange", "network_quality") is ops[2]
    assert gold_eval.main_opinion(ops, "vodafone", "pricing") is ops[0]  # no brand match: first opinion
    assert gold_eval.main_opinion(ops, None, None) is ops[0]
    assert gold_eval.main_opinion([], "orange", "pricing") is None


def test_main_opinion_tie_keeps_the_first():
    ops = [op("orange", "pricing", -0.5, "PUSH"), op("orange", "pricing", 0.5, "STAY")]
    assert gold_eval.main_opinion(ops, "orange", "pricing") is ops[0]


def test_prediction_values_relevant():
    a = analysis([op("vodafone", "pricing", -0.31, "PUSH"), op("digi", "pricing", 0.7, "PULL")],
                 migration={"from": "vodafone", "to": "digi", "status": "declared"})  # fmt: skip
    assert gold_eval.prediction_values(a, {"brand": "digi", "category": "pricing"}) == {
        "is_relevant": "1", "brand": "digi", "category": "pricing", "sentiment": "pos", "driver": "PULL",
        "migration": "vodafone>digi",
    }  # fmt: skip
    assert gold_eval.prediction_values(a, {"brand": "vodafone"})["sentiment"] == "neg"


@pytest.mark.parametrize(("value", "cls"), [(-0.3, "neu"), (-0.31, "neg"), (0.3, "neu"), (0.31, "pos"), (0.0, "neu")])
def test_prediction_sentiment_uses_the_gold_scale(value, cls):
    a = analysis([op("orange", "pricing", value)])
    assert gold_eval.prediction_values(a, {"brand": "orange"})["sentiment"] == cls


def test_prediction_values_not_relevant_no_opinions_and_missing():
    assert gold_eval.prediction_values(None, {"brand": "orange"}) is None
    assert gold_eval.prediction_values(analysis(is_relevant=False), {}) == {
        "is_relevant": "0", "brand": "", "category": "", "sentiment": "", "driver": "", "migration": ""
    }  # fmt: skip
    a = analysis([], migration={"from": None, "to": "digi", "status": "considering"})
    assert gold_eval.prediction_values(a, {"brand": "orange"}) == {
        "is_relevant": "1", "brand": "", "category": "", "sentiment": "", "driver": "", "migration": "unknown>digi"
    }  # fmt: skip
    assert gold_eval.prediction_values(analysis([], migration={"from": "orange", "to": "digi", "status": "none"}), {})[
        "migration"
    ] == "none"


# --- accuracy report -------------------------------------------------------------

REL = {"is_relevant": "1", "brand": "orange", "category": "pricing", "sentiment": "neg", "driver": "PUSH",
       "migration": "none"}  # fmt: skip


def label(conn, ids, labels):
    for i in ids:
        db.save_gold_labels(conn, i, labels)
    conn.commit()


def predict(conn, mid, model, values, pv="v1"):
    db.save_eval_predictions(conn, mid, model=model, prompt_version=pv, values=values)
    conn.commit()


def test_report_on_empty_database(conn):
    report = gold_eval.accuracy_report(conn)
    assert report["models"] == [] and report["gold"]["mentions"] == 0
    assert "--import-labels" in report["recommendation"]
    gold_eval.format_report(report)


def test_n_zero_gives_none_not_zero(conn):
    ids = seed(conn, 2)
    label(conn, ids, {"is_relevant": "0"})
    for i in ids:
        predict(conn, i, "m-haiku", {"is_relevant": "0", **dict.fromkeys(gold_eval.OPINION_FIELDS, "")})
    (entry,) = gold_eval.accuracy_report(conn)["models"]
    assert entry["fields"]["is_relevant"] == {**entry["fields"]["is_relevant"], "n": 2, "correct": 2, "accuracy": 1.0}
    for f in gold_eval.OPINION_FIELDS:
        assert entry["fields"][f]["n"] == 0 and entry["fields"][f]["accuracy"] is None
        assert entry["fields"][f]["passes"] is None
    assert "Niciun model" in gold_eval.accuracy_report(conn)["recommendation"]


def test_missing_predictions_and_not_relevant_predictions_count_as_wrong(conn):
    a, b, c, d = seed(conn, 4)
    label(conn, [a, b, c], REL)
    label(conn, [d], {"is_relevant": "0"})
    predict(conn, a, "m-sonnet", REL)  # all correct
    predict(conn, b, "m-sonnet", {"is_relevant": "0", **dict.fromkeys(gold_eval.OPINION_FIELDS, "")})  # dropped
    predict(conn, d, "m-sonnet", {"is_relevant": "0", **dict.fromkeys(gold_eval.OPINION_FIELDS, "")})
    # c has no prediction at all
    (e,) = gold_eval.accuracy_report(conn)["models"]
    assert (e["with_prediction"], e["without_prediction"]) == (3, 1)
    assert e["fields"]["is_relevant"]["n"] == 4 and e["fields"]["is_relevant"]["correct"] == 2  # a, d
    for f in gold_eval.OPINION_FIELDS:
        assert (e["fields"][f]["n"], e["fields"][f]["correct"]) == (3, 1)  # d (not relevant) is not counted
    assert e["fields"]["brand"]["accuracy"] == pytest.approx(1 / 3)
    assert e["fields"]["brand"]["passes"] is False and e["fields"]["migration"]["threshold"] is None
    assert e["confusion"]["driver"] == {"PUSH": {"PUSH": 1, gold_eval.EMPTY_LABEL: 1, gold_eval.MISSING_LABEL: 1}}
    assert e["confusion"]["sentiment"] == {"neg": {"neg": 1, gold_eval.EMPTY_LABEL: 1, gold_eval.MISSING_LABEL: 1}}
    assert "nu au predicție" in gold_eval.accuracy_report(conn)["recommendation"]


def test_cost_per_1000_from_eval_usage_only(conn):
    ids = seed(conn, 4)
    label(conn, ids, REL)
    for i in ids:
        predict(conn, i, "m-sonnet", REL)
    db.log_llm_usage(conn, model="m-sonnet", purpose="eval", input_tokens=100_000, output_tokens=10_000)  # 0.3
    db.log_llm_usage(conn, model="m-sonnet", purpose="eval", input_tokens=0, output_tokens=0, cache_read_tokens=1_000_000)  # 0.1
    db.log_llm_usage(conn, model="m-sonnet", purpose="extract", input_tokens=10_000_000, output_tokens=0)  # not eval
    (e,) = gold_eval.accuracy_report(conn)["models"]
    assert e["cost"]["calls"] == 2 and e["cost"]["usd"] == pytest.approx(0.4)
    assert e["cost"]["mentions_predicted"] == 4
    assert e["cost"]["per_1000_mentions_usd"] == pytest.approx(0.4 / 4 * 1000)


def test_model_called_without_predictions_is_listed(conn):
    ids = seed(conn, 1)
    label(conn, ids, REL)
    db.log_llm_usage(conn, model="m-haiku", purpose="eval", input_tokens=10, output_tokens=10)
    (e,) = gold_eval.accuracy_report(conn)["models"]
    assert e["model"] == "m-haiku" and e["prompt_version"] is None and e["without_prediction"] == 1
    assert e["fields"]["brand"]["accuracy"] == 0.0 and e["cost"]["per_1000_mentions_usd"] is None


def test_recommendation_picks_the_cheapest_model_that_passes(conn):
    ids = seed(conn, 4)
    label(conn, ids, REL)
    for model in ("m-haiku", "m-sonnet"):
        for i in ids:
            predict(conn, i, model, REL)
    db.log_llm_usage(conn, model="m-haiku", purpose="eval", input_tokens=1_000_000, output_tokens=0)  # 0.10
    db.log_llm_usage(conn, model="m-sonnet", purpose="eval", input_tokens=1_000_000, output_tokens=0)  # 2.00
    rec = gold_eval.accuracy_report(conn)["recommendation"]
    assert rec.startswith("Recomandare: m-haiku (prompt v1) trece toate pragurile")
    assert "cel mai ieftin dintre cele 2" in rec and "25,0000 $ la 1.000" in rec


def test_recommendation_when_nobody_passes_names_the_gaps(conn):
    ids = seed(conn, 4)
    label(conn, ids, REL)
    for n, i in enumerate(ids):
        predict(conn, i, "m-haiku", {**REL, "driver": "STAY"} if n else REL)  # driver 25 %
        predict(conn, i, "m-sonnet", {**REL, "driver": "STAY", "category": "billing"})  # driver, category 0 %
    rec = gold_eval.accuracy_report(conn)["recommendation"]
    assert rec.startswith("Niciun model nu trece toate pragurile PRD §7; cel mai aproape e m-haiku")
    assert "sub prag: driver" in rec


def test_prompt_versions_are_reported_separately_and_filterable(conn):
    ids = seed(conn, 2)
    label(conn, ids, REL)
    for i in ids:
        predict(conn, i, "m-sonnet", REL, pv="v1")
        predict(conn, i, "m-sonnet", {**REL, "brand": "digi"}, pv="v2")
    report = gold_eval.accuracy_report(conn)
    assert [(e["model"], e["prompt_version"]) for e in report["models"]] == [("m-sonnet", "v1"), ("m-sonnet", "v2")]
    (only_v2,) = gold_eval.accuracy_report(conn, prompt_version="v2")["models"]
    assert only_v2["fields"]["brand"]["accuracy"] == 0.0
    text = gold_eval.format_report(report)
    assert "model m-sonnet · prompt v2" in text and "confusion driver" in text and "PASS" in text
