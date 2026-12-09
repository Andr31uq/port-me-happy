"use client";

import { sankey, sankeyLinkHorizontal, type SankeyLink, type SankeyNode } from "d3-sankey";
import { useId, useMemo } from "react";

import { formatCount } from "@/lib/format";
import { brandLabel, categoryLabel, seriesColor } from "@/lib/labels";
import type { components } from "@/types/api";

type Migrations = components["schemas"]["Migrations"];
export type MigrationLink = components["schemas"]["MigrationLink"];

type NodeData = { id: string; brand: string; label: string; side: string };
type LinkData = { link: MigrationLink };
type LayoutNode = SankeyNode<NodeData, LinkData>;
type LayoutLink = SankeyLink<NodeData, LinkData>;

const WIDTH = 1040;
const LABEL_GUTTER = 165;
const NODE_WIDTH = 14;
const NODE_GAP = 22;
/** A band thinner than this has no room for its own label; the tooltip and the table still carry it. */
const LABEL_MIN_WIDTH = 16;

/** Origin on the left, destination on the right: the same operator can be on both sides without a cycle. */
export function MigrationSankey({
  data,
  onSelect,
}: {
  data: Migrations;
  onSelect: (link: MigrationLink, trigger: Element) => void;
}) {
  const gradientPrefix = useId();
  const perSide = Math.max(
    data.nodes.filter((n) => n.side === "from").length,
    data.nodes.filter((n) => n.side === "to").length
  );
  const height = Math.max(220, perSide * 76);

  const graph = useMemo(() => {
    const layout = sankey<NodeData, LinkData>()
      .nodeId((node) => node.id)
      .nodeWidth(NODE_WIDTH)
      .nodePadding(NODE_GAP)
      .extent([
        [LABEL_GUTTER, 8],
        [WIDTH - LABEL_GUTTER, height - 8],
      ]);
    // d3-sankey writes positions into its input, so it gets copies.
    return layout({
      nodes: data.nodes.map(({ id, brand, label, side }) => ({ id, brand, label, side })),
      links: data.links.map((link) => ({
        source: link.source,
        target: link.target,
        value: link.value,
        link,
      })),
    });
  }, [data, height]);

  const path = sankeyLinkHorizontal<NodeData, LinkData>();
  const brandOf = (end: LayoutLink["source"]) =>
    typeof end === "object" ? (end as LayoutNode).brand : "other";

  return (
    <div className="overflow-x-auto">
      <svg
        aria-label="Fluxuri de migrare declarate, de la operatorul părăsit la cel ales"
        className="h-auto w-full min-w-[720px]"
        role="group"
        viewBox={`0 0 ${WIDTH} ${height}`}
      >
        <defs>
          {graph.links.map((l, index) => (
            <linearGradient
              gradientUnits="userSpaceOnUse"
              id={`${gradientPrefix}-${index}`}
              key={`${l.link.source}-${l.link.target}`}
              x1={LABEL_GUTTER + NODE_WIDTH}
              x2={WIDTH - LABEL_GUTTER - NODE_WIDTH}
            >
              <stop offset="0%" stopColor={seriesColor(brandOf(l.source))} />
              <stop offset="100%" stopColor={seriesColor(brandOf(l.target))} />
            </linearGradient>
          ))}
        </defs>
        {graph.links.map((l, index) => {
          const reason = l.link.top_reason ? categoryLabel(l.link.top_reason) : null;
          const name = `${brandLabel(l.link.from_brand)} → ${brandLabel(l.link.to_brand)}: ${formatCount(l.link.value, "caz", "cazuri")}${reason ? `, motiv dominant: ${reason} (n = ${l.link.top_reason_n})` : ""}`;
          return (
            <path
              aria-label={`${name}. Deschide comentariile.`}
              className="cursor-pointer opacity-45 outline-none transition-opacity hover:opacity-80 focus-visible:opacity-90"
              d={path(l) ?? undefined}
              fill="none"
              key={`${l.link.source}-${l.link.target}`}
              onClick={(event) => onSelect(l.link, event.currentTarget)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(l.link, event.currentTarget);
                }
              }}
              role="button"
              stroke={`url(#${gradientPrefix}-${index})`}
              strokeWidth={Math.max(3, l.width ?? 0)}
              tabIndex={0}
            >
              <title>{name}</title>
            </path>
          );
        })}
        {graph.nodes.map((node) => {
          const left = node.side === "from";
          const x0 = node.x0 ?? 0;
          const x1 = node.x1 ?? 0;
          const y0 = node.y0 ?? 0;
          const y1 = node.y1 ?? 0;
          return (
            <g key={node.id}>
              <rect
                fill={seriesColor(node.brand)}
                height={Math.max(3, y1 - y0)}
                rx={2}
                width={x1 - x0}
                x={x0}
                y={y0}
              />
              <text
                dominantBaseline="middle"
                fill="var(--foreground)"
                fontSize={14}
                textAnchor={left ? "end" : "start"}
                x={left ? x0 - 10 : x1 + 10}
                y={(y0 + y1) / 2}
              >
                {node.label}
                <tspan fill="var(--muted-foreground)"> · {node.value}</tspan>
              </text>
            </g>
          );
        })}
        {/* Labels sit where the bands leave the origin: there they never cross. */}
        {graph.links.map((l) =>
          (l.width ?? 0) < LABEL_MIN_WIDTH || !l.link.top_reason ? null : (
            <text
              className="pointer-events-none"
              dominantBaseline="middle"
              fill="var(--foreground)"
              fontSize={12}
              key={`${l.link.source}-${l.link.target}`}
              paintOrder="stroke"
              stroke="#0a0a0a"
              strokeLinejoin="round"
              strokeOpacity={0.75}
              strokeWidth={3}
              x={LABEL_GUTTER + NODE_WIDTH + 10}
              y={l.y0}
            >
              {categoryLabel(l.link.top_reason)} · {l.link.top_reason_n}
            </text>
          )
        )}
      </svg>
    </div>
  );
}
