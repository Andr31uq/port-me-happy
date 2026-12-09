"""The YAML configs must stay in sync with the contract vocabularies in db/models.py."""

import json

import yaml

from db.models import BRANDS, CATEGORIES, DRIVERS
from settings import CONFIG_DIR


def load(name: str):
    return yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8"))


def test_taxonomy_matches_contract():
    taxonomy = load("taxonomy.yaml")
    assert tuple(c["key"] for c in taxonomy["categories"]) == CATEGORIES
    assert tuple(d["key"] for d in taxonomy["drivers"]) == DRIVERS
    assert all(c["label"] for c in taxonomy["categories"])


def test_brands_match_contract():
    brands = load("brands.yaml")["brands"]
    assert set(brands) == set(BRANDS) - {"other"}
    assert brands["telekom"].get("legacy") is True
    assert all(b["aliases"] and b["color"].startswith("#") for b in brands.values())


def test_market_has_the_three_operators():
    market = load("market.yaml")
    assert set(market["mobile_customers_total"]) == {"orange", "digi", "vodafone"}
    assert all("as_of" in v and "source" in v for v in market["mobile_customers_total"].values())
    assert set(market["segments_end_2025"]) == {"orange", "digi", "vodafone"}
    assert set(market["segments_end_2025_meta"]) == {"as_of", "unit", "source"}


def test_geography_is_complete_and_consistent():
    geo = load("geo_ro.yaml")
    codes = [c["code"] for c in geo["counties"]]
    assert len(codes) == len(set(codes)) == 42 and "B" in codes
    assert all(city["county"] in codes for city in geo["cities"])
    geojson = json.loads((CONFIG_DIR / "geo" / "ro_counties.geojson").read_text(encoding="utf-8"))
    assert {f["properties"]["code"] for f in geojson["features"]} == set(codes)
