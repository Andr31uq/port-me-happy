"""CONTRACT — shared data models.

Owned by the orchestrator (Lane 0). Mirrors `schema.sql` and docs/ARHITECTURE.md §4–§7.
Other lanes import from here; they do not redefine these types.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

# --- vocabularies -----------------------------------------------------------

Source = Literal[
    "youtube", "reddit", "trustpilot", "google_maps", "facebook", "instagram", "brand24", "softpedia"
]
Brand = Literal["orange", "yoxo", "digi", "vodafone", "telekom", "other"]
Service = Literal[
    "mobile", "5g", "fixed_internet", "fiber", "tv", "roaming", "esim", "app", "store", "general"
]
Category = Literal[
    "pricing",
    "network_quality",
    "internet_quality",
    "customer_care",
    "loyalty_benefits",
    "trust",
    "contract_flexibility",
    "billing",
    "commercial_offers",
    "roaming",
    "convergence",
    "digital_experience",
    "convenience",
    "family_social",
    "installation_support",
]
Driver = Literal["PUSH", "PULL", "STAY", "BARRIER", "NONE"]
Emotion = Literal[
    "anger", "frustration", "disappointment", "confusion", "neutral", "satisfaction", "joy"
]
ChurnIntent = Literal["none", "considering", "decided", "done"]
MigrationStatus = Literal["none", "considering", "declared"]
Segment = Literal["b2c", "b2b", "prepay", "unknown"]
LifeStage = Literal["student", "parent", "retiree", "unknown"]
AnalysisStatus = Literal["pending", "done", "failed", "skipped"]
SkipReason = Literal["too_short", "not_romanian", "no_brand", "duplicate"]
LlmPurpose = Literal["extract", "chat", "alert_summary", "eval"]
RunStatus = Literal["running", "done", "failed"]
RequestStatus = Literal["queued", "running", "done", "failed"]

SOURCES: tuple[str, ...] = get_args(Source)
BRANDS: tuple[str, ...] = get_args(Brand)
CATEGORIES: tuple[str, ...] = get_args(Category)
DRIVERS: tuple[str, ...] = get_args(Driver)

# Gold set (ARHITECTURE §5): one row per field, describing the main opinion of the mention.
GOLD_FIELDS: tuple[str, ...] = ("is_relevant", "brand", "category", "sentiment", "driver", "migration")
SENTIMENT_NEG_BELOW = -0.3
SENTIMENT_POS_ABOVE = 0.3


def sentiment_class(value: float) -> Literal["neg", "neu", "pos"]:
    """Three-class sentiment used by the gold set, the anomaly detector and the UI."""
    if value < SENTIMENT_NEG_BELOW:
        return "neg"
    if value > SENTIMENT_POS_ABOVE:
        return "pos"
    return "neu"


# --- collectors (Lane 1) ----------------------------------------------------


class RawMention(BaseModel):
    """What a collector yields. The runner (`scripts/collect.py`) turns it into a `raw_mentions` row:
    it computes `id`, `author_hash`, `text_norm_hash`, `lang`, `is_candidate` and stores `raw` as `raw_json`.
    """

    source: Source
    external_id: str
    text: str
    created_at: datetime  # timezone-aware; the runner converts to UTC
    created_at_estimated: bool = False
    url: str | None = None
    parent_url: str | None = None
    parent_title: str | None = None
    author_id: str | None = None  # hashed by the runner, never stored as-is in a column
    rating: float | None = None
    likes: int | None = None
    replies: int | None = None
    place_county: str | None = None  # county code from config/geo_ro.yaml (Google Maps only)
    place_city: str | None = None
    brand_hint: Brand | None = None
    query: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


# --- analysis (Lane 2) ------------------------------------------------------


class Opinion(BaseModel):
    brand: Brand
    service: Service = "general"
    category: Category
    sentiment: float = Field(ge=-1, le=1)
    driver: Driver
    evidence: str  # exact fragment of the mention text; the opinion is dropped if it is not found


class Migration(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_brand: Brand | None = Field(default=None, alias="from")
    to_brand: Brand | None = Field(default=None, alias="to")
    status: MigrationStatus = "none"


class MentionAnalysis(BaseModel):
    """LLM output for one mention (ARHITECTURE §7.2)."""

    id: str
    is_relevant: bool
    language: str
    emotion: Emotion = "neutral"
    urgency: int = Field(default=1, ge=1, le=5)
    churn_intent: ChurnIntent = "none"
    migration: Migration = Field(default_factory=Migration)
    segment: Segment = "unknown"
    life_stage: LifeStage = "unknown"
    location_mentioned: str | None = None
    sarcasm: bool = False
    summary: str = ""
    confidence: float = Field(default=0.0, ge=0, le=1)
    opinions: list[Opinion] = Field(default_factory=list)


class BatchAnalysis(BaseModel):
    """LLM output for one batch of mentions."""

    analyses: list[MentionAnalysis]
