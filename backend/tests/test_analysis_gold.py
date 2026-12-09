"""Gold sample export: stratification, determinism, CSV shape."""

import csv

from analysis import gold
from db import db
from db.models import GOLD_FIELDS

from .conftest import make_raw


def seed_mentions(conn):
    rows = []
    for i in range(30):
        rows.append(make_raw(f"y{i}", text=f"Orange semnal slab nr {i}"))
    for i in range(5):
        rows.append(make_raw(f"r{i}", source="reddit", text=f"Digi vs Vodafone pret {i}"))
    for i in range(3):
        rows.append(make_raw(f"t{i}", source="trustpilot", text=f"Vodafone factura gresita {i}"))
    rows.append(make_raw("s0", source="softpedia", text="fibra merge perfect la mine", brand_hint="digi"))
    rows.append(make_raw("x0", text="Orange skipped", is_candidate=0, analysis_status="skipped", skip_reason="duplicate"))
    for r in rows:
        db.upsert_raw_mention(conn, r)
    conn.commit()


def test_detect_brand():
    assert gold.detect_brand("Am trecut de la RCS la Orange", None) == "multi"
    assert gold.detect_brand("yoxo e ieftin", None) == "yoxo"
    assert gold.detect_brand("my orange nu merge", None) == "orange"
    assert gold.detect_brand("reteaua voastra e slaba", "vodafone") == "vodafone"
    assert gold.detect_brand("nimic aici", None) == "none"
    assert gold.detect_brand("digital banking", None) == "none"  # whole words only


def test_sample_is_stratified_and_deterministic(conn):
    seed_mentions(conn)
    sample = gold.sample_gold(conn, n=12)
    assert len(sample) == 12
    keys = {f"{r['source']}|{r['brand_detected']}" for r in sample}
    # every stratum gets at least its floor, the big one gets the rest
    assert keys == {"youtube|orange", "reddit|multi", "trustpilot|vodafone", "softpedia|digi"}
    assert all("skipped" not in r["text"] for r in sample)
    assert [r["id"] for r in gold.sample_gold(conn, n=12)] == [r["id"] for r in sample]
    assert sum(r["source"] == "youtube" for r in sample) > sum(r["source"] == "reddit" for r in sample)


def test_sample_never_exceeds_pool(conn):
    seed_mentions(conn)
    assert len(gold.sample_gold(conn, n=500)) == 39


def test_allocation_with_more_strata_than_room():
    alloc = gold._allocate({"a": 10, "b": 5, "c": 1, "d": 1}, 3)
    assert sum(alloc.values()) == 3 and alloc["a"] == 2


def test_csv_has_empty_label_columns(conn, tmp_path):
    seed_mentions(conn)
    path = tmp_path / "gold" / "sample.csv"
    gold.write_gold_csv(gold.sample_gold(conn, n=5), path)
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 5
    for field in GOLD_FIELDS:
        assert all(r[field] == "" for r in rows)
    assert all(r["mention_id"] and r["text"] for r in rows)
    assert "raw_json" not in rows[0] and "author_hash" not in rows[0]


def test_sample_leaves_out_excluded_sources(conn):
    seed_mentions(conn)
    sample = gold.sample_gold(conn, n=500, exclude_sources=["softpedia"])
    assert len(sample) == 38
    assert "softpedia" not in {r["source"] for r in sample}
