"use client";

import { GitCompareArrowsIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { CountyShape } from "@/components/viz/county-shapes";
import { COMPARE_MAX } from "@/lib/filters";
import { formatCount, formatInteger, formatPercent, formatSentiment, isSmallSample } from "@/lib/format";
import { categoryLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Geo = components["schemas"]["Geo"];
export type CountyStats = components["schemas"]["CountyStats"];
export type Metric = "sentiment" | "churn" | "category";

const METRICS: ReadonlyArray<readonly [id: Metric, label: string]> = [
  ["sentiment", "Sentiment"],
  ["churn", "% churn"],
  ["category", "Problema dominantă"],
];

// Same diverging scale as the matrix screen: rose <- neutral grey -> teal.
const NEG = "#be123c";
const POS = "#0f766e";
const MID = "#262626";
// Three hues that stay apart on a map for colour-blind readers too; everything else is grey.
const CATEGORY_HUES = ["#b08900", "#8e7cf0", "#1a9e8f"] as const;
const OTHER = "#737373";
const NO_DATA = "#0f0f0f";

type Scale = {
  color: (stats: CountyStats) => string | null;
  /** The sentiment at both ends of the colour scale. */
  sentimentMax: number;
  churnMax: number;
  categories: Array<{ key: string; color: string }>;
  hasOther: boolean;
};

function buildScale(counties: CountyStats[], metric: Metric): Scale {
  const highest = Math.max(0, ...counties.map((c) => c.churn_pct ?? 0));
  const churnMax = Math.max(10, Math.ceil(highest / 10) * 10);
  // County averages stay close to 0: stretch the scale to what is there, judged on solid samples only.
  const solid = counties.filter((c) => !isSmallSample(c.n));
  const strongest = Math.max(
    0,
    ...(solid.length > 0 ? solid : counties).map((c) => Math.abs(c.avg_sentiment ?? 0))
  );
  const sentimentMax = Math.min(1, Math.max(3, Math.ceil(strongest * 10)) / 10);
  const counts = new Map<string, number>();
  for (const { top_negative_category: key, top_negative_n: n } of counties) {
    if (key) counts.set(key, (counts.get(key) ?? 0) + n);
  }
  const ranked = [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([key]) => key);
  const categories = CATEGORY_HUES.flatMap((color, i) =>
    ranked[i] ? [{ key: ranked[i], color }] : []
  );
  const color = (stats: CountyStats): string | null => {
    if (metric === "sentiment") {
      if (stats.avg_sentiment === null) return null;
      const t = Math.round(Math.min(1, Math.abs(stats.avg_sentiment) / sentimentMax) * 100);
      return `color-mix(in oklab, ${MID}, ${stats.avg_sentiment < 0 ? NEG : POS} ${t}%)`;
    }
    if (metric === "churn") {
      if (stats.churn_pct === null) return null;
      const t = Math.round((stats.churn_pct / churnMax) * 100);
      return `color-mix(in oklab, ${MID}, ${NEG} ${t}%)`;
    }
    if (!stats.top_negative_category) return MID; // mentions, but none negative: not the same as no data
    return categories.find((c) => c.key === stats.top_negative_category)?.color ?? OTHER;
  };
  return { color, sentimentMax, churnMax, categories, hasOther: ranked.length > CATEGORY_HUES.length };
}

/** The sample behind the colour: for the dominant problem, only the mentions that complain about it. */
export function sampleSize(
  stats: Pick<CountyStats, "n" | "top_negative_n">,
  metric: Metric
): number {
  return metric === "category" ? stats.top_negative_n : stats.n;
}

function Swatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden="true" className="size-3 rounded-sm" style={{ background: color }} />
      {label}
    </span>
  );
}

function Legend({ metric, scale }: { metric: Metric; scale: Scale }) {
  const sentiment = metric === "sentiment";
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      {metric === "category" ? (
        <>
          {scale.categories.map((c) => (
            <Swatch color={c.color} key={c.key} label={categoryLabel(c.key)} />
          ))}
          {scale.hasOther ? <Swatch color={OTHER} label="Alte probleme" /> : null}
          <Swatch color={MID} label="Nicio mențiune negativă" />
        </>
      ) : (
        <>
          <span>{sentiment ? `Negativ (${formatSentiment(-scale.sentimentMax)})` : "0%"}</span>
          <span
            aria-hidden="true"
            className="h-3 w-32 rounded-sm"
            style={{
              background: sentiment
                ? `linear-gradient(to right, ${NEG}, ${MID}, ${POS})`
                : `linear-gradient(to right, ${MID}, ${NEG})`,
            }}
          />
          <span>
            {sentiment ? `Pozitiv (${formatSentiment(scale.sentimentMax)})` : `${scale.churnMax}%`}
          </span>
        </>
      )}
      <span>
        {metric === "category"
          ? "Cu cod: cel puțin 10 mențiuni negative despre problemă. Estompat: sub 10. Negru: fără date."
          : "Cu cod: n de cel puțin 10. Estompat: n sub 10. Negru: fără date."}
      </span>
    </div>
  );
}

function CountyDetails({
  shape,
  stats,
  comparing,
}: {
  shape: CountyShape | null;
  stats: CountyStats | null;
  comparing: boolean;
}) {
  if (!shape) {
    return (
      <p className="text-sm text-muted-foreground">
        Treci cu mouse-ul peste un județ pentru cifre. Click:{" "}
        {comparing ? "îl adaugi la comparație sau îl scoți." : "comentariile din județ."}
      </p>
    );
  }
  if (!stats) {
    return (
      <>
        <p className="font-medium">{shape.name}</p>
        <p className="text-sm text-muted-foreground">Nicio mențiune din acest județ.</p>
      </>
    );
  }
  const rows: Array<[string, string]> = [
    ["Mențiuni", `${formatInteger(stats.n)}${isSmallSample(stats.n) ? " (eșantion mic)" : ""}`],
    ["Sentiment", formatSentiment(stats.avg_sentiment)],
    ["% churn", formatPercent(stats.churn_pct)],
    [
      "Problema dominantă",
      stats.top_negative_category
        ? `${categoryLabel(stats.top_negative_category)} (n = ${stats.top_negative_n})`
        : "n/a",
    ],
  ];
  return (
    <>
      <p className="font-medium">{shape.name}</p>
      <dl className="mt-1 flex flex-col gap-1 text-sm">
        {rows.map(([label, value]) => (
          <div className="flex justify-between gap-3" key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-right tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

/** Choropleth of Romania plus the panel that reads out the county under the pointer. */
export function CountyMap({
  data,
  shapes,
  viewBox,
  county,
  onSelect,
  metric,
  onMetric,
  comparing,
  onComparing,
  picked,
  onPick,
}: {
  data: Geo;
  /** County chosen in the global filter; the coverage figure ignores it. */
  county: string | null;
  shapes: CountyShape[];
  viewBox: string;
  /** A click outside the compare mode. */
  onSelect: (county: string, trigger: Element) => void;
  metric: Metric;
  onMetric: (metric: Metric) => void;
  /** In the compare mode a click adds the county to the comparison or takes it out. */
  comparing: boolean;
  onComparing: (on: boolean) => void;
  /** Counties being compared. */
  picked: string[];
  onPick: (county: string) => void;
}) {
  const [active, setActive] = useState<string | null>(null);

  const byCode = new Map(data.counties.map((c) => [c.county, c]));
  const scale = buildScale(data.counties, metric);

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center justify-between gap-2">
            <h2>Harta județelor</h2>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Button
                aria-pressed={comparing}
                className={cn(comparing && "border-foreground/60 bg-accent")}
                onClick={() => onComparing(!comparing)}
                size="sm"
                variant="outline"
              >
                <GitCompareArrowsIcon />
                Compară
              </Button>
              <div aria-label="Ce arată harta" className="flex gap-1" role="group">
                {METRICS.map(([id, label]) => (
                  <button
                    aria-pressed={metric === id}
                    className={cn(
                      "rounded-md border px-2 py-1 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      metric === id
                        ? "border-foreground/40 bg-accent"
                        : "text-muted-foreground hover:bg-accent"
                    )}
                    key={id}
                    onClick={() => onMetric(id)}
                    type="button"
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <svg
            aria-label="Harta României pe județe"
            className="mx-auto h-auto max-h-[60vh] w-full"
            onPointerLeave={() => setActive(null)}
            role="group"
            viewBox={viewBox}
          >
            {shapes.map((shape) => {
              const stats = byCode.get(shape.code) ?? null;
              const fill = stats ? scale.color(stats) : null;
              const name = stats
                ? `${shape.name}: ${formatCount(stats.n, "mențiune", "mențiuni")}, sentiment ${formatSentiment(stats.avg_sentiment)}, churn ${formatPercent(stats.churn_pct)}`
                : `${shape.name}: fără date`;
              const chosen = picked.includes(shape.code);
              const blocked = comparing && !chosen && picked.length >= COMPARE_MAX;
              // Any county can be compared, even one without data: the panel then says so.
              const clickable = comparing || stats !== null;
              const act = (target: Element) =>
                comparing ? onPick(shape.code) : onSelect(shape.code, target);
              const interactive = clickable
                ? {
                    "aria-disabled": blocked || undefined,
                    "aria-pressed": comparing ? chosen : undefined,
                    onClick: (event: React.MouseEvent) => act(event.currentTarget),
                    onKeyDown: (event: React.KeyboardEvent) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        act(event.currentTarget);
                      }
                    },
                    role: "button",
                    tabIndex: 0,
                  }
                : { role: "img" };
              return (
                <path
                  aria-label={
                    comparing
                      ? `${name}. Compară.`
                      : stats
                        ? `${name}. Deschide comentariile.`
                        : name
                  }
                  className={cn(
                    "outline-none",
                    clickable && (blocked ? "cursor-not-allowed" : "cursor-pointer")
                  )}
                  d={shape.d}
                  fill={fill ?? NO_DATA}
                  fillOpacity={
                    // Neutral grey means "nothing negative"; it is not a small sample of something.
                    fill && fill !== MID && stats && isSmallSample(sampleSize(stats, metric))
                      ? 0.45
                      : 1
                  }
                  key={shape.code}
                  onBlur={() => setActive(null)}
                  onFocus={() => setActive(shape.code)}
                  onPointerEnter={() => setActive(shape.code)}
                  stroke={active === shape.code ? "#ffffff" : "#3f3f3f"}
                  strokeLinejoin="round"
                  strokeWidth={active === shape.code ? 1.8 : 0.8}
                  {...interactive}
                />
              );
            })}
            {/* Above every county, or the neighbours would draw over half of the outline. */}
            {shapes
              .filter((shape) => picked.includes(shape.code))
              .map((shape) => (
                <path
                  aria-hidden="true"
                  className="pointer-events-none"
                  d={shape.d}
                  fill="none"
                  key={shape.code}
                  stroke="#ffffff"
                  strokeLinejoin="round"
                  strokeWidth={3}
                />
              ))}
            {/* Codes only where the sample is solid, so the eye goes there first, and on the compared counties. */}
            {shapes.map((shape) => {
              const stats = byCode.get(shape.code);
              const solid = stats && !isSmallSample(sampleSize(stats, metric));
              return solid || picked.includes(shape.code) ? (
                <text
                  aria-hidden="true"
                  className="pointer-events-none"
                  dominantBaseline="central"
                  fill="#ffffff"
                  fontSize={11}
                  fontWeight={600}
                  key={shape.code}
                  paintOrder="stroke"
                  stroke="#0a0a0a"
                  strokeOpacity={0.7}
                  strokeWidth={3}
                  textAnchor="middle"
                  x={shape.center[0]}
                  y={shape.center[1]}
                >
                  {shape.code}
                </text>
              ) : null;
            })}
          </svg>
          <Legend metric={metric} scale={scale} />
          {picked.length > 0 ? (
            <p className="text-xs text-muted-foreground">
              Contur alb gros: județ ales pentru comparație.
            </p>
          ) : null}
          <p className="text-xs text-muted-foreground">
            Contururile județelor: geoBoundaries (CC BY 4.0), simplificate.
          </p>
        </CardContent>
      </Card>
      <div className="flex flex-col gap-4">
        <Card>
          <CardHeader>
            <CardTitle>Mențiuni cu județ cunoscut</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-3xl font-semibold tabular-nums">{formatPercent(data.coverage.pct)}</p>
            <p className="text-xs text-muted-foreground">
              {formatInteger(data.coverage.with_county)} din {formatInteger(data.coverage.relevant)}.
              Județul se pune doar când e spus în text sau vine din adresa magazinului; nu se
              ghicește.{county ? " Cifra e pe toată țara, nu doar pe județul ales." : ""}
            </p>
          </CardContent>
        </Card>
        <Card className="min-h-44">
          <CardHeader>
            <CardTitle>Județ</CardTitle>
          </CardHeader>
          <CardContent>
            <CountyDetails
              comparing={comparing}
              shape={shapes.find((s) => s.code === active) ?? null}
              stats={active ? (byCode.get(active) ?? null) : null}
            />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
