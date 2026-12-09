"""GET /api/market - the content of config/market.yaml, typed."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from .. import config

router = APIRouter()


class CustomerCount(BaseModel):
    value: float  # millions of mobile customers
    as_of: str  # YYYY-MM-DD; reference dates differ between operators
    source: str


class SegmentCounts(BaseModel):
    b2c: int
    b2b: int
    prepay_active: int


class Market(BaseModel):
    mobile_customers_total: dict[str, CustomerCount]
    segments_end_2025: dict[str, SegmentCounts]


@router.get("/market", response_model=Market)
def market() -> Market:
    """Operator customer counts (with date and source) and segment split from ANCOM, end of 2025."""
    data = config.market()
    return Market(
        mobile_customers_total={
            brand: CustomerCount(value=v["value"], as_of=str(v["as_of"]), source=v["source"])
            for brand, v in data.get("mobile_customers_total", {}).items()
        },
        segments_end_2025={
            brand: SegmentCounts(**v) for brand, v in data.get("segments_end_2025", {}).items()
        },
    )
