"""Read-only access to the YAML config the API needs (brands, counties, market data)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from settings import CONFIG_DIR

# Brands reported separately in KPIs, matrix and trend (telekom is legacy: only mentions/migrations).
KPI_BRANDS: tuple[str, ...] = ("orange", "yoxo", "digi", "vodafone")


def _load(name: str) -> Any:
    with open(CONFIG_DIR / name, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


@lru_cache
def brands() -> dict[str, dict[str, Any]]:
    return _load("brands.yaml")["brands"]


@lru_cache
def county_codes() -> frozenset[str]:
    return frozenset(c["code"] for c in _load("geo_ro.yaml")["counties"])


@lru_cache
def market() -> dict[str, Any]:
    return _load("market.yaml")


@lru_cache
def sources() -> dict[str, dict[str, Any]]:
    return _load("sources.yaml")["sources"]
