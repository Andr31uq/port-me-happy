"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useOptimistic, useRef, useState, useTransition } from "react";

import { MentionsSheet, useMentionsSheet } from "@/components/mentions-sheet";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CountyCompare, type Comparison } from "@/components/viz/county-compare";
import { CountyMap, type CountyStats, type Metric } from "@/components/viz/county-map";
import type { CountyShape } from "@/components/viz/county-shapes";
import { BRAND_OPTIONS, COMPARE_MAX } from "@/lib/filters";
import {
  formatInteger,
  formatPercent,
  formatSentiment,
  isSmallSample,
  MIN_SAMPLE,
} from "@/lib/format";
import { brandColor, brandLabel, categoryLabel, countyLabel } from "@/lib/labels";
import { useGlobalFilters } from "@/lib/use-filters";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Geo = components["schemas"]["Geo"];
type BrandProblems = components["schemas"]["BrandProblems"];

/** Says in words that a row rests on too few mentions; the grey text alone is easy to miss. */
function SmallSample() {
  return (
    <Badge title={`Sub ${MIN_SAMPLE} mențiuni: cifrele sunt orientative`} variant="outline">
      eșantion mic
    </Badge>
  );
}

function ProblemsCard({
  brand,
  onOpen,
}: {
  brand: BrandProblems;
  onOpen: (county: string, trigger: Element) => void;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="size-2.5 shrink-0 rounded-full"
            style={{ background: brandColor(brand.brand) }}
          />
          <h2>{brand.label}: județe cu probleme</h2>
        </CardTitle>
        <CardDescription>După numărul de mențiuni negative. Click: toate mențiunile din județ.</CardDescription>
      </CardHeader>
      <CardContent>
        {brand.counties.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nicio mențiune negativă cu județ cunoscut.
          </p>
        ) : (
          <ol className="divide-y">
            {brand.counties.map((county) => (
              <li key={county.county}>
                <button
                  className="flex w-full cursor-pointer flex-col rounded-md py-2 text-left outline-none hover:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring"
                  onClick={(event) => onOpen(county.county, event.currentTarget)}
                  type="button"
                >
                  <span className="flex w-full items-baseline justify-between gap-2">
                    <span className="inline-flex flex-wrap items-baseline gap-2 font-medium">
                      {countyLabel(county.county)}
                      {isSmallSample(county.n) ? <SmallSample /> : null}
                    </span>
                    <span
                      className={cn(
                        "shrink-0 text-xs tabular-nums",
                        isSmallSample(county.n) && "text-muted-foreground"
                      )}
                    >
                      {formatInteger(county.negative_n)}{" "}
                      {county.negative_n === 1 ? "negativă" : "negative"} din {formatInteger(county.n)}
                    </span>
                  </span>
                  {county.top_negative_category ? (
                    <span className="text-xs text-muted-foreground">
                      {categoryLabel(county.top_negative_category)} · n = {county.top_negative_n}
                    </span>
                  ) : null}
                </button>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

function CountyTable({ counties }: { counties: CountyStats[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Toate județele cu date</h2>
        </CardTitle>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Județ</TableHead>
              <TableHead className="text-right">Mențiuni</TableHead>
              <TableHead className="text-right">Sentiment</TableHead>
              <TableHead className="text-right">% churn</TableHead>
              <TableHead className="text-right">% negative</TableHead>
              <TableHead>Problema dominantă</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {counties.map((c) => (
              <TableRow
                className={cn(isSmallSample(c.n) && "text-muted-foreground")}
                key={c.county}
              >
                <TableCell>
                  <span className="inline-flex flex-wrap items-center gap-2">
                    {countyLabel(c.county)}
                    {isSmallSample(c.n) ? <SmallSample /> : null}
                  </span>
                </TableCell>
                <TableCell className="text-right tabular-nums">{formatInteger(c.n)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatSentiment(c.avg_sentiment)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatPercent(c.churn_pct)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatPercent(c.negative_pct)}
                </TableCell>
                <TableCell>
                  {c.top_negative_category ? (
                    <>
                      {categoryLabel(c.top_negative_category)}
                      <span className="text-xs text-muted-foreground"> · n = {c.top_negative_n}</span>
                    </>
                  ) : (
                    "n/a"
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export function GeoView({
  data,
  compare,
  comparison,
  shapes,
  viewBox,
  operator,
}: {
  data: Geo;
  /** Counties being compared, from the URL. */
  compare: string[];
  /** Their figures; null while fewer than two are chosen. */
  comparison: Comparison | null;
  shapes: CountyShape[];
  viewBox: string;
  /** Operator on screen; null = all of them. */
  operator: string | null;
}) {
  const { filters } = useGlobalFilters();
  const sheet = useMentionsSheet(filters);
  const lastTrigger = useRef<HTMLElement | null>(null);
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [metric, setMetric] = useState<Metric>("sentiment");
  const [comparing, setComparing] = useState(compare.length > 0);
  // The map answers a click at once; the figures follow when the server has them.
  const [picked, setPicked] = useOptimistic(compare);
  const [pending, startTransition] = useTransition();

  const pick = (next: string[]) => {
    const params = new URLSearchParams(searchParams.toString());
    if (next.length > 0) params.set("compare", next.join(","));
    else params.delete("compare");
    const search = params.toString().replace(/%2C/g, ",");
    startTransition(() => {
      setPicked(next);
      router.replace(search ? `${pathname}?${search}` : pathname, { scroll: false });
    });
  };

  const toggle = (county: string) => {
    if (picked.includes(county)) pick(picked.filter((code) => code !== county));
    else if (picked.length < COMPARE_MAX) pick([...picked, county]);
  };

  const open = (county: string, brand: string | null, trigger: Element) => {
    // SVG elements take focus too; only the type is narrower.
    lastTrigger.current = trigger as HTMLElement;
    sheet.open({
      title: brand ? `${countyLabel(county)} · ${brandLabel(brand)}` : countyLabel(county),
      query: brand ? { brand } : {},
      filters: {
        county,
        // The same mentions the map counts: about at least one of the four operators.
        brands: brand
          ? []
          : filters.brands.length > 0
            ? filters.brands
            : BRAND_OPTIONS.map((b) => b.id),
      },
      matches: brand ? (o) => o.brand === brand : undefined,
    });
  };

  return (
    <>
      <CountyMap
        comparing={comparing}
        county={filters.county}
        data={data}
        metric={metric}
        onComparing={setComparing}
        onMetric={setMetric}
        onPick={toggle}
        onSelect={(county, trigger) => open(county, operator, trigger)}
        picked={picked}
        shapes={shapes}
        viewBox={viewBox}
      />
      {comparing || picked.length > 0 ? (
        <CountyCompare
          counties={data.counties}
          countyFilter={filters.county}
          metric={metric}
          onClear={() => pick([])}
          onToggle={toggle}
          pending={pending}
          picked={picked}
          result={comparison}
          shopReviews={
            filters.sources.length === 0 && data.coverage.by_source.at(0)?.source === "google_maps"
          }
        />
      ) : null}
      <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-4">
        {data.problems.map((brand) => (
          <ProblemsCard
            brand={brand}
            key={brand.brand}
            onOpen={(county, trigger) => open(county, brand.brand, trigger)}
          />
        ))}
      </div>
      {data.counties.length > 0 ? <CountyTable counties={data.counties} /> : null}
      <MentionsSheet
        onClose={sheet.close}
        onMore={sheet.more}
        onRetry={sheet.retry}
        returnFocusTo={lastTrigger}
        state={sheet.state}
        target={sheet.target}
      />
    </>
  );
}
