"""Collector interface, registry and `sources.yaml` loading (docs/ARHITECTURE.md §3-§4).

A collector is any object with a `source` name and `collect(since, limit)` that yields `RawMention`.
Collectors catch their own network errors per page/request and keep going; whatever still escapes is
caught by the runner (`collectors/runner.py`), which never lets one source stop the others.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any, Protocol

import yaml

from db.models import RawMention
from settings import CONFIG_DIR

SOURCES_YAML = CONFIG_DIR / "sources.yaml"


class Collector(Protocol):
    source: str

    def collect(self, since: datetime, limit: int) -> Iterator[RawMention]: ...


class CollectorUnavailable(RuntimeError):
    """The collector cannot start (missing key, source not implemented, source disabled).

    The message is shown to the user as is, so it names the missing setting and nothing else.
    """


# source name -> (module, factory function). Imported lazily so a missing optional dependency of one
# collector does not break the others.
_FACTORIES: dict[str, tuple[str, str]] = {
    "facebook": ("collectors.facebook", "build"),
    "google_maps": ("collectors.google_maps", "build"),
    "instagram": ("collectors.instagram", "build"),
    "reddit": ("collectors.reddit", "build"),
    "softpedia": ("collectors.softpedia", "build"),
    "trustpilot": ("collectors.trustpilot", "build"),
    "youtube": ("collectors.youtube", "build"),
}
# Extra factories registered at runtime (tests, future collectors).
_REGISTERED: dict[str, Callable[[dict[str, Any]], Collector]] = {}


def register(source: str, factory: Callable[[dict[str, Any]], Collector]) -> None:
    _REGISTERED[source] = factory


def implemented_sources() -> list[str]:
    return sorted(set(_FACTORIES) | set(_REGISTERED))


def get_collector(source: str, config: dict[str, Any] | None = None) -> Collector:
    """Build the collector for `source` from its `sources.yaml` block (or the given config)."""
    if config is None:
        config = source_config(source)
    if config.get("paused"):  # a paused source cannot be started by any caller (CLI, worker)
        raise CollectorUnavailable(f"source '{source}' is paused: {config['paused']}")
    if source in _REGISTERED:
        return _REGISTERED[source](config)
    if source not in _FACTORIES:
        raise CollectorUnavailable(f"source '{source}' is not implemented yet")
    module_name, func_name = _FACTORIES[source]
    module = importlib.import_module(module_name)
    return getattr(module, func_name)(config)


# --- sources.yaml -----------------------------------------------------------


def load_sources_config() -> dict[str, Any]:
    return yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8")) or {}


def source_config(source: str) -> dict[str, Any]:
    cfg = load_sources_config()
    block = (cfg.get("sources") or {}).get(source)
    if block is None:
        raise CollectorUnavailable(f"source '{source}' is not configured in config/sources.yaml")
    return {**(cfg.get("defaults") or {}), **block}


def enabled_sources() -> list[str]:
    cfg = load_sources_config()
    return [name for name, block in (cfg.get("sources") or {}).items() if block.get("enabled")]


def paused_sources() -> list[str]:
    """Sources with a `paused` reason in sources.yaml. They are not collected, and what was already collected
    from them stays in the local database only: it is left out of snapshots and of the gold sample."""
    cfg = load_sources_config()
    return [name for name, block in (cfg.get("sources") or {}).items() if block.get("paused")]
