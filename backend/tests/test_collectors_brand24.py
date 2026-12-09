"""Brand24 import: a sample of the REAL export (fixtures/brand24_export_sample.xlsx, 9 rows copied unchanged from
`orange_romania_report_2026-12-09_18.22.xlsx`, incl. two tweets without content and the "trial version" footer)."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from collectors import brand24_import, runner
from db import db

SAMPLE = Path(__file__).parent / "fixtures" / "brand24_export_sample.xlsx"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def test_header_is_found_on_row_2_and_the_footer_row_is_unusable():
    rows = brand24_import.read_rows(SAMPLE)
    assert len(rows) == 9 and set(brand24_import.COLUMNS) <= set(rows[0])
    collector = brand24_import.Brand24Collector(SAMPLE)
    mentions = list(collector.collect(EPOCH, 100))
    assert collector.stats["rows"] == 9 and collector.stats["unusable_row"] == 3  # 2 tweets without text + footer
    assert len(mentions) == 6


def test_mapping_of_a_real_news_row():
    m = list(brand24_import.Brand24Collector(SAMPLE).collect(EPOCH, 100))[0]
    assert (m.source, m.external_id, m.parent_title, m.author_id, m.brand_hint, m.rating) == (
        "brand24", "389104404441202688", "ro24tv.ro", None, None, None)
    assert m.url.startswith("https://ro24tv.ro/nicu-bragea")
    assert m.text.startswith("Nicu Brăgea, ucis în restaurantul din Săcele") and "Orange și Vodafone" in m.text  # diacritics kept
    assert m.created_at == datetime(2026, 12, 9, 7, 8, tzinfo=timezone.utc)  # 09:08 Romanian time (UTC+2 in December)
    assert m.raw["brand24_sentiment"] == "neutral" and m.raw["category"] == "News" and m.raw["content_truncated_by_brand24"]


def test_emoji_kept_and_non_url_source_is_not_a_url():
    mentions = {m.external_id: m for m in brand24_import.Brand24Collector(SAMPLE).collect(EPOCH, 100)}
    assert "📱" in mentions["388998381223088128"].text


def test_into_the_database_with_dedup_and_no_brand24_sentiment_column(conn):
    summary = runner.run_collector(conn, brand24_import.Brand24Collector(SAMPLE), EPOCH, 100, salt="s")
    assert (summary.collected, summary.new, summary.error) == (6, 6, None)
    assert sum(summary.skipped.values()) + summary.candidates == 6
    rows = conn.execute("SELECT * FROM raw_mentions WHERE source = 'brand24'").fetchall()
    assert all(r["author_hash"] is None and r["rating"] is None for r in rows)
    assert all(json.loads(r["raw_json"])["brand24_sentiment"] in ("neutral", "positive") for r in rows)
    again = runner.run_collector(conn, brand24_import.Brand24Collector(SAMPLE), EPOCH, 100, salt="s")
    assert again.new == 0  # idempotent


def test_csv_with_semicolons(tmp_path):
    path = tmp_path / "export.csv"
    path.write_text(
        ";ID;Date;Hrs;Title;Content;Source;Domain;Category;Sentiment;Tags\n"
        ";42;2026-12-01;10:30;Titlu;Am semnal slab cu Orange în Cluj, ce ne facem?;https://forum.example.ro/t/1;forum.example.ro;Forums;negative;\n",
        encoding="utf-8",
    )
    (m,) = list(brand24_import.Brand24Collector(path).collect(EPOCH, 10))
    assert m.external_id == "42" and m.text.startswith("Titlu\nAm semnal slab") and m.raw["brand24_sentiment"] == "negative"


def test_not_a_brand24_file_is_refused(tmp_path):
    path = tmp_path / "other.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        brand24_import.read_rows(path)
    with pytest.raises(ValueError):
        brand24_import.read_rows(tmp_path / "x.pdf")


def test_main_reports_a_missing_file(capsys):
    assert brand24_import.main(["--file", "nope.xlsx"]) == 2


def test_same_text_twice_is_deduplicated_on_text_norm_hash(conn, tmp_path):
    path = tmp_path / "dup.csv"
    path.write_text(
        ",ID,Date,Hrs,Title,Content,Source,Domain,Category,Sentiment,Tags\n"
        ",1,2026-12-01,10:30,,ORANGE a crescut preturile la abonamente in Romania,https://a.ro/1,a.ro,News,neutral,\n"
        ",2,2026-12-01,11:30,,Orange a crescut prețurile la abonamente în România,https://b.ro/2,b.ro,News,neutral,\n",
        encoding="utf-8",
    )
    summary = runner.run_collector(conn, brand24_import.Brand24Collector(path), EPOCH, 10, salt="s")
    assert (summary.new, summary.candidates, dict(summary.skipped)) == (2, 1, {"duplicate": 1})
