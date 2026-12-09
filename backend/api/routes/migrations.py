"""GET /api/migrations - explicitly stated moves between operators (PRD §6.4)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from .. import config
from ..deps import Conn, FiltersDep

router = APIRouter()

UNKNOWN = "unknown"  # a side of the move the author did not name (NULL in the database)


class MigrationNode(BaseModel):
    id: str  # "from:<brand>" or "to:<brand>": two columns, so orange->digi and digi->orange are not a cycle
    brand: str
    label: str
    side: Literal["from", "to"]
    value: int  # declared moves leaving from / arriving at the brand, in the chart


class MigrationLink(BaseModel):
    source: str  # node id
    target: str  # node id
    from_brand: str
    to_brand: str
    value: int  # mentions
    top_reason: str | None  # category key; null when the mentions give no PUSH/PULL reason
    top_reason_n: int  # mentions giving that reason


class MigrationFlow(BaseModel):
    from_brand: str  # brand id, or "unknown"
    to_brand: str
    from_label: str
    to_label: str
    status: Literal["declared", "considering"]
    n: int  # mentions
    top_reason: str | None
    top_reason_n: int
    in_chart: bool


class Migrations(BaseModel):
    nodes: list[MigrationNode]
    links: list[MigrationLink]  # declared moves with two different, known operators
    flows: list[MigrationFlow]  # the table: everything, including what the chart leaves out
    declared_n: int  # declared moves in the filter
    considering_n: int
    in_chart_n: int  # declared moves drawn in the chart


def _label(brand: str) -> str:
    if brand == UNKNOWN:
        return "Nespecificat"
    if brand == "other":
        return "Alt operator"
    return config.brands().get(brand, {}).get("label", brand)


@router.get("/migrations", response_model=Migrations)
def migrations(conn: Conn, f: FiltersDep) -> Migrations:
    """Moves grouped by (from, to, status), with the dominant reason (§8).

    The chart (`nodes`, `links`) holds only `declared` moves between two different, known operators.
    Loops (from = to), moves with an unnamed side and moves *to* Telekom (taken over, origin only) stay
    in `flows`, with `in_chart = false`; so do the `considering` moves.
    Dominant reason = the category found in most of the flow's mentions among PUSH opinions about the
    operator left and PULL opinions about the operator chosen; ties go to the first key in alphabetical order.
    The `brands` filter keeps flows that start from or arrive at one of the brands.
    """
    cond, params = f.clauses(m="m", a="m")
    cond.insert(0, "m.migration_status IN ('declared', 'considering')")
    if f.brands:
        marks = ",".join("?" * len(f.brands))
        cond.append(f"(m.migration_from IN ({marks}) OR m.migration_to IN ({marks}))")
        params += [*f.brands, *f.brands]
    where = " AND ".join(cond)

    key = "COALESCE(m.migration_from, 'unknown') AS f, COALESCE(m.migration_to, 'unknown') AS t, m.migration_status AS s"
    rows = conn.execute(
        f"SELECT {key}, COUNT(*) AS n FROM v_mentions m WHERE {where} GROUP BY f, t, s", params
    ).fetchall()
    reasons: dict[tuple[str, str, str], tuple[str, int]] = {}
    for r in conn.execute(
        f"""SELECT {key}, o.category, COUNT(DISTINCT m.id) AS n
            FROM v_mentions m JOIN v_opinions o ON o.mention_id = m.id
            WHERE {where} AND ((o.driver = 'PUSH' AND o.brand = m.migration_from)
                            OR (o.driver = 'PULL' AND o.brand = m.migration_to))
            GROUP BY f, t, s, o.category ORDER BY n DESC, o.category""",
        params,
    ):
        reasons.setdefault((r["f"], r["t"], r["s"]), (r["category"], r["n"]))

    flows: list[MigrationFlow] = []
    for r in rows:
        src, dst, status = r["f"], r["t"], r["s"]
        in_chart = (
            status == "declared" and src != dst and UNKNOWN not in (src, dst)
            and not config.brands().get(dst, {}).get("legacy", False)
        )  # fmt: skip
        reason, reason_n = reasons.get((src, dst, status), (None, 0))
        flows.append(
            MigrationFlow(
                from_brand=src, to_brand=dst, from_label=_label(src), to_label=_label(dst), status=status,
                n=r["n"], top_reason=reason, top_reason_n=reason_n, in_chart=in_chart,
            )  # fmt: skip
        )
    flows.sort(key=lambda x: (x.status != "declared", -x.n, x.from_brand, x.to_brand))

    charted = [x for x in flows if x.in_chart]
    links = [
        MigrationLink(
            source=f"from:{x.from_brand}", target=f"to:{x.to_brand}", from_brand=x.from_brand,
            to_brand=x.to_brand, value=x.n, top_reason=x.top_reason, top_reason_n=x.top_reason_n,
        )  # fmt: skip
        for x in charted
    ]
    totals: dict[tuple[str, str], int] = {}
    for x in charted:
        totals[("from", x.from_brand)] = totals.get(("from", x.from_brand), 0) + x.n
        totals[("to", x.to_brand)] = totals.get(("to", x.to_brand), 0) + x.n
    nodes = [
        MigrationNode(id=f"{side}:{brand}", brand=brand, label=_label(brand), side=side, value=value)
        for (side, brand), value in totals.items()
    ]
    nodes.sort(key=lambda node: (node.side, -node.value, node.brand))

    return Migrations(
        nodes=nodes,
        links=links,
        flows=flows,
        declared_n=sum(x.n for x in flows if x.status == "declared"),
        considering_n=sum(x.n for x in flows if x.status == "considering"),
        in_chart_n=sum(x.n for x in charted),
    )
