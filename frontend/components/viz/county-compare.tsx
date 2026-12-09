"use client";

import { XIcon } from "lucide-react";

import { ErrorNotice } from "@/components/screen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { isSmall, sampleSize, type CountyStats, type Metric } from "@/components/viz/county-map";
import { CountyPicker } from "@/components/viz/county-picker";
import type { ApiResult } from "@/lib/api";
import { COMPARE_MAX, COMPARE_MIN } from "@/lib/filters";
import {
  formatInteger,
  formatPercent,
  formatSentiment,
  MIN_SAMPLE,
} from "@/lib/format";
import { brandColor, categoryLabel, countyLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Area = components["schemas"]["CompareArea"];
type OperatorStats = components["schemas"]["OperatorStats"];
export type Comparison = ApiResult<components["schemas"]["GeoCompare"]>;

const NO_DATA = "fără date";
const NO_COMPLAINT = "nicio mențiune negativă";

function areaLabel(area: Area): string {
  return area.county === null ? "România" : countyLabel(area.county);
}

function hasData(area: Area): boolean {
  return area.operators.some((o) => o.n > 0);
}

/** Marks a figure read from a small sample: a star, explained by the note under the chart. */
function SmallMark() {
  return (
    <span title={`Eșantion mic (n sub ${MIN_SAMPLE})`}>
      *<span className="sr-only"> eșantion mic</span>
    </span>
  );
}

function Sample({ n }: { n: number }) {
  return <span className="text-xs text-muted-foreground"> · n = {formatInteger(n)}</span>;
}

type Row = {
  label: string;
  /** Which sample stands behind the figure. */
  metric: Metric;
  figure: (o: OperatorStats) => React.ReactNode;
  /** How many mentions say it, where the figure alone does not tell. */
  count?: (o: OperatorStats) => number;
};

const ROWS: readonly Row[] = [
  { label: "Mențiuni", metric: "sentiment", figure: (o) => formatInteger(o.n) },
  { label: "Sentiment mediu", metric: "sentiment", figure: (o) => formatSentiment(o.avg_sentiment) },
  {
    label: "% negative",
    metric: "sentiment",
    figure: (o) => formatPercent(o.negative_pct),
    count: (o) => o.negative_n,
  },
  {
    label: "Semnale de plecare",
    metric: "churn",
    figure: (o) => formatPercent(o.churn_pct),
    count: (o) => o.churn_n,
  },
  {
    label: "Cele mai multe plângeri",
    metric: "category",
    figure: (o) => (o.top_negative_category ? categoryLabel(o.top_negative_category) : NO_COMPLAINT),
    count: (o) => o.top_negative_n,
  },
];

function CompareTable({ areas, onRemove }: { areas: Area[]; onRemove: (county: string) => void }) {
  const [first] = areas;
  // The benchmark is set apart from the counties it is compared with.
  const column = (area: Area) => cn("text-right", area.county === null && "border-l bg-muted/60");
  return (
    <Table>
      <caption className="sr-only">
        Cifrele fiecărui operator în județele alese și în toată țara
      </caption>
      <TableHeader>
        <TableRow>
          <TableHead>
            <span className="sr-only">Operator și cifră</span>
          </TableHead>
          {areas.map((area) => {
            const { county } = area;
            return (
              <TableHead
                className={cn(column(area), "h-auto min-w-36 py-2")}
                key={county ?? "ro"}
                scope="col"
              >
                <span className="inline-flex items-center gap-1">
                  {areaLabel(area)}
                  {county !== null ? (
                    <button
                      aria-label={`Scoate ${areaLabel(area)} din comparație`}
                      className="cursor-pointer rounded-sm p-0.5 text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                      onClick={() => onRemove(county)}
                      type="button"
                    >
                      <XIcon aria-hidden="true" className="size-3.5" />
                    </button>
                  ) : null}
                </span>
                {hasData(area) ? null : (
                  <span className="block text-xs font-normal text-muted-foreground">{NO_DATA}</span>
                )}
              </TableHead>
            );
          })}
        </TableRow>
      </TableHeader>
      {first.operators.map((operator, index) => (
        <TableBody className="border-b last:border-b-0" key={operator.brand}>
          <TableRow className="border-b-0 hover:bg-transparent">
            <TableHead className="h-9 pt-2" scope="rowgroup">
              <span className="inline-flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="size-2.5 shrink-0 rounded-full"
                  style={{ background: brandColor(operator.brand) }}
                />
                {operator.label}
              </span>
            </TableHead>
            {areas.map((area) => (
              <TableCell className={column(area)} key={area.county ?? "ro"} />
            ))}
          </TableRow>
          {ROWS.map((row, line) => (
            <TableRow className="border-b-0" key={row.label}>
              <TableHead
                className="h-auto py-1.5 pl-6 font-normal text-muted-foreground"
                scope="row"
              >
                {row.label}
              </TableHead>
              {areas.map((area) => {
                const o = area.operators[index];
                const key = area.county ?? "ro";
                if (o.n === 0) {
                  // One "fără date" for the operator, instead of five figures that do not exist.
                  return line === 0 ? (
                    <TableCell
                      className={cn(column(area), "align-top text-muted-foreground")}
                      key={key}
                      rowSpan={ROWS.length}
                    >
                      {NO_DATA}
                    </TableCell>
                  ) : null;
                }
                const small = isSmall(o, row.metric);
                const count = row.count?.(o) ?? 0;
                return (
                  <TableCell
                    className={cn(
                      column(area),
                      "py-1.5 tabular-nums",
                      small && "text-muted-foreground"
                    )}
                    key={key}
                  >
                    {row.figure(o)}
                    {small ? <SmallMark /> : null}
                    {count > 0 ? <Sample n={count} /> : null}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      ))}
    </Table>
  );
}

type Measure = {
  title: string;
  /** null = cannot be computed, so there is no bar. */
  value: (o: OperatorStats) => number | null;
  text: (o: OperatorStats) => string;
  axis: (value: number) => string;
};

const wholePercent = (value: number) => formatPercent(value, 0);

/** Share of the operator's mentions that complain about its main problem: a count would only tell how big a county is. */
const complaintShare = (o: OperatorStats) => (o.n > 0 ? (100 * o.top_negative_n) / o.n : null);

const MEASURES: Record<Metric, Measure> = {
  sentiment: {
    title: "Sentiment mediu",
    value: (o) => o.avg_sentiment,
    text: (o) => formatSentiment(o.avg_sentiment),
    axis: formatSentiment,
  },
  churn: {
    title: "% churn: mențiuni cu semnale de plecare",
    value: (o) => o.churn_pct,
    text: (o) => formatPercent(o.churn_pct),
    axis: wholePercent,
  },
  category: {
    title: "Problema dominantă: % din mențiuni care o reclamă",
    value: complaintShare,
    text: (o) =>
      o.top_negative_category
        ? `${categoryLabel(o.top_negative_category)}, ${formatPercent(complaintShare(o))}`
        : NO_COMPLAINT,
    axis: wholePercent,
  },
};

const BAR_COLUMNS = "grid grid-cols-[4.5rem_minmax(4rem,1fr)_8rem] items-center gap-3 sm:grid-cols-[4.5rem_minmax(4rem,1fr)_16rem]";

/** Grouped bars: one group per county, one bar per operator, all on the same axis. */
function CompareBars({ areas, metric }: { areas: Area[]; metric: Metric }) {
  const measure = MEASURES[metric];
  const largest = Math.max(
    0,
    ...areas.flatMap((area) => area.operators.map((o) => Math.abs(measure.value(o) ?? 0)))
  );
  const signed = metric === "sentiment";
  const high = signed
    ? Math.min(1, Math.max(3, Math.ceil(largest * 10)) / 10)
    : Math.max(10, Math.ceil(largest / 10) * 10);
  const low = signed ? -high : 0;
  const percent = (part: number) => `${(part / (high - low)) * 100}%`;

  return (
    <figure className="max-w-5xl">
      <figcaption className="mb-3">
        <h3 className="font-medium">{measure.title}</h3>
        <p className="text-xs text-muted-foreground">
          Pe județ și operator. Cifra se schimbă din butoanele de pe hartă.
        </p>
      </figcaption>
      <ul className="flex flex-col gap-4">
        {areas.map((area) => (
          <li className={cn(area.county === null && "border-t pt-3")} key={area.county ?? "ro"}>
            <p className="mb-1 text-sm font-medium">{areaLabel(area)}</p>
            <ul>
              {area.operators.map((o) => {
                const value = measure.value(o);
                const small = isSmall(o, metric);
                return (
                  <li className={cn(BAR_COLUMNS, "text-xs")} key={o.brand}>
                    <span>{o.label}</span>
                    <span aria-hidden="true" className="relative h-5">
                      {value !== null ? (
                        <span
                          className={cn(
                            "absolute inset-y-px",
                            value < 0 ? "rounded-l-sm" : "rounded-r-sm"
                          )}
                          style={{
                            background: brandColor(o.brand),
                            left: percent(Math.min(value, 0) - low),
                            opacity: small ? 0.45 : 1,
                            width: percent(Math.abs(value)),
                          }}
                        />
                      ) : null}
                      <span
                        className="absolute inset-y-0 w-px bg-neutral-500"
                        style={{ left: percent(-low) }}
                      />
                    </span>
                    {value === null ? (
                      <span className="text-muted-foreground">{NO_DATA}</span>
                    ) : (
                      <span className={cn("tabular-nums", small && "text-muted-foreground")}>
                        {measure.text(o)}
                        {small ? <SmallMark /> : null}
                        <Sample n={sampleSize(o, metric) || o.n} />
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ul>
      <div aria-hidden="true" className={cn(BAR_COLUMNS, "mt-1 text-xs text-muted-foreground")}>
        <span />
        <span className="flex justify-between tabular-nums">
          <span>{measure.axis(low)}</span>
          {signed ? <span>0</span> : null}
          <span>{measure.axis(high)}</span>
        </span>
        <span />
      </div>
    </figure>
  );
}

function hint(chosen: number): string {
  if (chosen >= COMPARE_MAX) {
    return `Ai ales ${COMPARE_MAX} județe, maximul. Scoate unul ca să adaugi altul.`;
  }
  if (chosen === 0) {
    return `Alege între ${COMPARE_MIN} și ${COMPARE_MAX} județe, cu click pe hartă sau din listă.`;
  }
  if (chosen < COMPARE_MIN) return "Mai alege cel puțin un județ.";
  return `Poți compara până la ${COMPARE_MAX} județe.`;
}

/** Comparison of the chosen counties, next to the whole country. */
export function CountyCompare({
  picked,
  result,
  metric,
  counties,
  countyFilter,
  shopReviews,
  pending,
  onToggle,
  onClear,
}: {
  picked: string[];
  result: Comparison | null;
  metric: Metric;
  /** Counties with data on the map. */
  counties: CountyStats[];
  /** County chosen in the global filter, which the comparison cannot follow. */
  countyFilter: string | null;
  /** Most mentions with a county are shop reviews, which the whole country is not made of. */
  shopReviews: boolean;
  /** A new choice is on its way; the figures on screen are still the previous ones. */
  pending: boolean;
  onToggle: (county: string) => void;
  onClear: () => void;
}) {
  const areas = result?.ok ? [...result.data.counties, result.data.national] : null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Comparație între județe</h2>
        </CardTitle>
        <CardDescription>
          Se aplică filtrele globale și operatorul ales.
          {countyFilter
            ? " Filtrul de județ nu se aplică aici: comparația arată județele alese, iar harta doar județul din filtru."
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <CountyPicker
            mentions={countyFilter ? null : new Map(counties.map((c) => [c.county, c.n]))}
            onToggle={onToggle}
            picked={picked}
          />
          {picked.map((county) => (
            <Button
              aria-label={`Scoate ${countyLabel(county)} din comparație`}
              key={county}
              onClick={() => onToggle(county)}
              size="sm"
              variant="secondary"
            >
              {countyLabel(county)}
              <XIcon />
            </Button>
          ))}
          {picked.length > 0 ? (
            <Button onClick={onClear} size="sm" variant="ghost">
              Golește
            </Button>
          ) : null}
          <p aria-live="polite" className="text-xs text-muted-foreground">
            {hint(picked.length)}
          </p>
        </div>
        {result && !result.ok ? <ErrorNotice message={result.error.message} /> : null}
        {areas && picked.length >= COMPARE_MIN ? (
          <div
            aria-busy={pending}
            className={cn("flex flex-col gap-6", pending && "opacity-60")}
          >
            <CompareTable areas={areas} onRemove={onToggle} />
            <CompareBars areas={areas} metric={metric} />
            <p className="text-xs text-muted-foreground">
              * Eșantion mic: sub {MIN_SAMPLE} mențiuni (la plângeri, sub {MIN_SAMPLE} mențiuni care
              reclamă problema). România: toate mențiunile despre operator din filtrul ales, inclusiv
              cele fără județ cunoscut.
            </p>
            {shopReviews ? (
              <p className="rounded-lg border px-3 py-2 text-xs text-muted-foreground">
                <span className="font-medium text-foreground">Atenție la comparația cu România:</span>{" "}
                cifrele județelor vin mai ales din recenzii de magazine (Google Maps), iar cele pe țară
                din toate sursele. Pentru aceeași bază, alege doar Google Maps la „Surse”.
              </p>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
