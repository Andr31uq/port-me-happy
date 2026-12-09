"""GET /api/matrix - average opinion sentiment per brand x category."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import Conn, FiltersDep

router = APIRouter()


class MatrixCell(BaseModel):
    brand: str
    category: str
    avg_sentiment: float | None  # -1..1; null when it cannot be computed
    n: int  # opinions behind the average


@router.get("/matrix", response_model=list[MatrixCell])
def matrix(conn: Conn, f: FiltersDep) -> list[MatrixCell]:
    """Mean of `opinions.sentiment` per (brand, category) for orange, yoxo, digi, vodafone (§8).

    Only cells with at least one opinion are returned (n >= 1); the interface fills the rest of the
    brand x category grid as "n/a". Relevant mentions only. Sorted by brand, then category.
    The interface should fade cells with n < 10.
    """
    brands = f.kpi_brands()
    if not brands:
        return []
    cond, params = f.clauses()
    where = " AND ".join(["a.is_relevant = 1", f"o.brand IN ({','.join('?' * len(brands))})", *cond])
    rows = conn.execute(
        f"""SELECT o.brand, o.category, AVG(o.sentiment) AS avg_s, COUNT(*) AS n
            FROM opinions o JOIN raw_mentions m ON m.id = o.mention_id JOIN analyses a ON a.mention_id = o.mention_id
            WHERE {where} GROUP BY o.brand, o.category ORDER BY o.brand, o.category""",
        [*brands, *params],
    )
    return [
        MatrixCell(brand=r["brand"], category=r["category"], avg_sentiment=round(r["avg_s"], 3), n=r["n"])
        for r in rows
    ]
