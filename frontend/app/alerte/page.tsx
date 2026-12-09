import type { Metadata } from "next";

import { SourceLink } from "@/components/mention-item";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { UrlTabs } from "@/components/url-tabs";
import { apiGet } from "@/lib/api";
import { formatCount, formatDateTime } from "@/lib/format";
import { brandLabel, categoryLabel, countyLabel, sourceLabel } from "@/lib/labels";
import { filtersFromPage, pageParam, type PageSearchParams } from "@/lib/search-params";
import type { components } from "@/types/api";

export const metadata: Metadata = { title: "Alerte" };

type Alert = components["schemas"]["AlertOut"];

/** URL value -> hours asked from the API; the last one is the API's maximum (two years). */
const INTERVALS = [
  { id: null, label: "Ultimele 24 de ore", hours: 24 },
  { id: "7z", label: "7 zile", hours: 24 * 7 },
  { id: "30z", label: "30 de zile", hours: 24 * 30 },
  { id: "tot", label: "Tot istoricul", hours: 24 * 366 * 2 },
] as const;

const decimal = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 1 });

function number(value: number | null): string {
  return value === null ? "n/a" : decimal.format(value);
}

function title(alert: Alert): string {
  return [
    alert.brand ? brandLabel(alert.brand) : null,
    alert.category ? categoryLabel(alert.category) : null,
    alert.county ? countyLabel(alert.county) : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function AlertCard({ alert }: { alert: Alert }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2">
          <h2>{title(alert) || "Anomalie"}</h2>
          <Badge title="De câte abateri standard depășește numărul obișnuit" variant="outline">
            z = {number(alert.z)}
          </Badge>
        </CardTitle>
        <CardDescription>
          {alert.window_start ? formatDateTime(alert.window_start) : "?"} –{" "}
          {alert.window_end ? formatDateTime(alert.window_end) : "?"}
          {alert.neg_count !== null
            ? ` · ${formatCount(alert.neg_count, "opinie negativă", "opinii negative")}, față de o medie de ${number(alert.baseline_mean)}`
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {alert.summary ? <p className="text-sm">{alert.summary}</p> : null}
        {alert.quotes.length > 0 ? (
          <ul className="flex flex-col gap-2">
            {alert.quotes.map((quote) => (
              <li className="rounded-lg border p-3 text-sm" key={quote.mention_id}>
                <blockquote className="break-words">„{quote.quote}”</blockquote>
                <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
                  <span>{sourceLabel(quote.source)}</span>
                  <time dateTime={quote.created_at}>{formatDateTime(quote.created_at)}</time>
                  <SourceLink url={quote.url} />
                </p>
              </li>
            ))}
          </ul>
        ) : null}
        {alert.mentions_n > alert.quotes.length ? (
          <p className="text-xs text-muted-foreground">
            Alerta se bazează pe {formatCount(alert.mentions_n, "mențiune", "mențiuni")}.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const wanted = await pageParam(searchParams, "interval");
  const interval = INTERVALS.find((i) => i.id === wanted) ?? INTERVALS[0];
  const filtered = filters.brands.length > 0 || filters.county !== null;
  const result = await apiGet("/api/alerts", { filters, query: { hours: interval.hours } });

  return (
    <ScreenPage path="/alerte">
      <UrlTabs
        label="Interval"
        param="interval"
        selected={interval.id}
        tabs={INTERVALS.map(({ id, label }) => ({ id, label }))}
      />
      {!result.ok ? (
        <ErrorNotice message={result.error.message} />
      ) : result.data.items.length === 0 ? (
        <EmptyState
          hint={
            result.data.older_n > 0
              ? `Există ${formatCount(result.data.older_n, "alertă", "alerte")} în afara intervalului: alege „Tot istoricul”.`
              : filters.county !== null
                ? "Cu un județ ales apar doar alertele din acel județ, nu și cele pe subiecte, care sunt pe toată țara. Renunță la filtrul de județ ca să le vezi."
                : filtered
                  ? "Filtrul de branduri se aplică și aici. Renunță la el ca să vezi toate alertele."
                  : "O alertă apare când plângerile pe un subiect sau într-un județ sar mult peste nivelul obișnuit."
          }
          title={
            result.data.older_n > 0
              ? "Nicio alertă în acest interval"
              : filtered
                ? "Nicio alertă pentru filtrele alese"
                : "Nicio alertă"
          }
        />
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            {formatCount(result.data.items.length, "alertă", "alerte")}, cele mai puternice întâi. Se
            aplică doar filtrele de brand și județ.
          </p>
          <div className="grid gap-4 lg:grid-cols-2">
            {result.data.items.map((alert) => (
              <AlertCard alert={alert} key={alert.id} />
            ))}
          </div>
        </>
      )}
    </ScreenPage>
  );
}
