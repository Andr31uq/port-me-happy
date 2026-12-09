import type { Metadata } from "next";

import { SourceLink } from "@/components/mention-item";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { UrlTabs } from "@/components/url-tabs";
import { apiGet } from "@/lib/api";
import { formatAgo, formatCount, formatDateTime, formatWindow } from "@/lib/format";
import { brandLabel, categoryLabel, countyLabel, sourceLabel } from "@/lib/labels";
import { filtersFromPage, pageParam, type PageSearchParams } from "@/lib/search-params";
import type { components } from "@/types/api";

export const metadata: Metadata = { title: "Alerte" };

type Alert = components["schemas"]["AlertOut"];

/** The API's maximum (two years). The page always asks for everything and splits it by the interval. */
const ALL_HOURS = 24 * 366 * 2;

/** URL value -> length of the interval; `phrase` is how the empty interval is named in a sentence. */
const INTERVALS = [
  { id: null, label: "Ultimele 24 de ore", phrase: "în ultimele 24 de ore", hours: 24 },
  { id: "7z", label: "7 zile", phrase: "în ultimele 7 zile", hours: 24 * 7 },
  { id: "30z", label: "30 de zile", phrase: "în ultimele 30 de zile", hours: 24 * 30 },
  { id: "tot", label: "Tot istoricul", phrase: "în tot istoricul", hours: ALL_HOURS },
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

/** The end of the alert's window: an alert is as old as the comments it speaks about. */
function endOf(alert: Alert): string {
  return alert.window_end ?? alert.created_at ?? "";
}

/**
 * "7 mențiuni negative, față de 0,9 pe săptămână de obicei": both figures count mentions, the second one
 * in an average window of the same length (analysis/anomalies.py).
 */
function comparison(alert: Alert): string | null {
  if (alert.neg_count === null) return null;
  const count = formatCount(alert.neg_count, "mențiune negativă", "mențiuni negative");
  if (alert.baseline_mean === null || !alert.window_start || !alert.window_end) return count;
  const hours = (Date.parse(alert.window_end) - Date.parse(alert.window_start)) / 3_600_000;
  const unit = hours === 168 ? "pe săptămână" : hours === 24 ? "pe zi" : `la ${number(hours)} ore`;
  return `${count}, față de ${number(alert.baseline_mean)} ${unit} de obicei`;
}

function AlertCard({ alert, now }: { alert: Alert; now: string }) {
  const facts = [
    alert.window_start && alert.window_end
      ? formatWindow(alert.window_start, alert.window_end)
      : null,
    comparison(alert),
  ].filter(Boolean);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center justify-between gap-2">
          <h3>{title(alert) || "Anomalie"}</h3>
          <span className="flex flex-wrap items-center gap-2">
            {endOf(alert) ? (
              <span className="text-xs font-normal text-muted-foreground">
                {formatAgo(endOf(alert), now)}
              </span>
            ) : null}
            <Badge title="De câte abateri standard depășește numărul obișnuit" variant="outline">
              z = {number(alert.z)}
            </Badge>
          </span>
        </CardTitle>
        <CardDescription>{facts.join(" · ")}</CardDescription>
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
            {alert.quotes.length > 0
              ? `${formatCount(alert.quotes.length, "citat", "citate")} din ${formatCount(alert.mentions_n, "mențiune", "mențiuni")}.`
              : `Alerta se bazează pe ${formatCount(alert.mentions_n, "mențiune", "mențiuni")}.`}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function AlertList({ alerts, now }: { alerts: Alert[]; now: string }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {alerts.map((alert) => (
        <AlertCard alert={alert} key={alert.id} now={now} />
      ))}
    </div>
  );
}

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const wanted = await pageParam(searchParams, "interval");
  const interval = INTERVALS.find((i) => i.id === wanted) ?? INTERVALS[0];
  const filtered = filters.brands.length > 0 || filters.county !== null;
  const result = await apiGet("/api/alerts", { filters, query: { hours: ALL_HOURS } });
  const now = result.ok ? result.data.as_of : "";
  const since = Date.parse(now) - interval.hours * 3_600_000;
  const all = result.ok ? result.data.items : [];
  // Strongest first inside the interval (the API's order), newest first among the older ones.
  const recent = all.filter((alert) => Date.parse(endOf(alert)) >= since);
  const older = all
    .filter((alert) => !recent.includes(alert))
    .sort((a, b) => endOf(b).localeCompare(endOf(a)) || (b.z ?? 0) - (a.z ?? 0));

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
      ) : all.length === 0 ? (
        <EmptyState
          hint={
            filters.county !== null
              ? "Cu un județ ales apar doar alertele din acel județ, nu și cele pe subiecte, care sunt pe toată țara. Renunță la filtrul de județ ca să le vezi."
              : filtered
                ? "Filtrul de branduri se aplică și aici. Renunță la el ca să vezi toate alertele."
                : "O alertă apare când plângerile pe un subiect sau într-un județ sar mult peste nivelul obișnuit."
          }
          title={filtered ? "Nicio alertă pentru filtrele alese" : "Nicio alertă"}
        />
      ) : (
        <>
          {recent.length > 0 ? (
            <section className="flex flex-col gap-3">
              <div>
                <h2 className="font-semibold">
                  {formatCount(recent.length, "alertă", "alerte")} {interval.phrase}
                </h2>
                <p className="text-sm text-muted-foreground">
                  Cele mai puternice întâi. Se aplică doar filtrele de brand și județ.
                </p>
              </div>
              <AlertList alerts={recent} now={now} />
            </section>
          ) : (
            <p className="rounded-lg border px-4 py-3 text-sm" role="status">
              <span className="font-medium">Nicio alertă {interval.phrase}.</span>{" "}
              <span className="text-muted-foreground">
                Cea mai recentă s-a încheiat {formatAgo(endOf(older[0]), now)}.
              </span>
            </p>
          )}
          {older.length > 0 ? (
            <section className="flex flex-col gap-3">
              <div>
                <h2 className="font-semibold">
                  {formatCount(older.length, "alertă mai veche", "alerte mai vechi")}
                </h2>
                <p className="text-sm text-muted-foreground">
                  Cele mai recente întâi. Se aplică doar filtrele de brand și județ.
                </p>
              </div>
              <AlertList alerts={older} now={now} />
            </section>
          ) : null}
        </>
      )}
    </ScreenPage>
  );
}
