import type { Metadata } from "next";
import { Suspense } from "react";

import { MarketCard, MarketCardSkeleton } from "@/components/market-card";
import { KpiCards } from "@/components/kpi-cards";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { TrendChart } from "@/components/trend-chart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { apiGet } from "@/lib/api";
import { formatInteger, formatPercent } from "@/lib/format";
import { categoryLabel } from "@/lib/labels";
import { filtersFromPage, type PageSearchParams } from "@/lib/search-params";
import type { components } from "@/types/api";

export const metadata: Metadata = { title: "Overview" };

type Totals = components["schemas"]["Totals"];
type RisingTopic = components["schemas"]["RisingTopic"];
type RisingWindow = components["schemas"]["RisingWindow"];

const dayFormat = new Intl.DateTimeFormat("ro-RO", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

function day(iso: string): string {
  return dayFormat.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
}

function PipelineStatus({ totals }: { totals: Totals }) {
  const steps: Array<[string, number]> = [
    ["Colectate", totals.collected],
    ["Candidate", totals.candidates],
    ["Analizate", totals.analyzed],
    ["Relevante", totals.relevant],
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Starea datelor</CardTitle>
        <CardDescription>
          Colectate, apoi candidate (brand și limba română), apoi analizate de Claude, apoi relevante.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ol className="grid grid-cols-2 gap-4 md:grid-cols-4">
          {steps.map(([label, value]) => (
            <li className="flex flex-col" key={label}>
              <span className="text-xs text-muted-foreground">{label}</span>
              <span className="text-2xl font-semibold tabular-nums">
                {formatInteger(value)}
              </span>
            </li>
          ))}
        </ol>
        {totals.collected === 0 ? (
          <p className="rounded-lg border p-3 text-sm" role="status">
            Nicio mențiune colectată nu corespunde filtrelor selectate.
          </p>
        ) : totals.analyzed === 0 ? (
          <p className="rounded-lg border border-primary/40 bg-primary/10 p-3 text-sm" role="status">
            Datele sunt colectate, dar analiza nu a rulat încă. KPI-urile, trendul și
            subiectele apar după ce mențiunile sunt analizate.
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}

function RisingTopics({
  topics,
  window,
}: {
  topics: RisingTopic[];
  window: RisingWindow | null;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Subiecte în creștere</CardTitle>
        <CardDescription>
          {window
            ? `${day(window.current_from)} – ${day(window.current_to)}, față de ${day(window.previous_from)} – ${day(window.previous_to)}`
            : "Compară ultima perioadă cu cea dinaintea ei."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {topics.length === 0 ? (
          <EmptyState title="Încă nu există subiecte în creștere" />
        ) : (
          <ul className="divide-y">
            {topics.map((topic) => (
              <li className="flex items-center justify-between gap-4 py-2" key={topic.category}>
                <div className="flex flex-col">
                  <span className="font-medium">{categoryLabel(topic.category)}</span>
                  <span className="text-xs text-muted-foreground">
                    {formatInteger(topic.n_current)} față de {formatInteger(topic.n_previous)} mențiuni
                  </span>
                </div>
                {topic.change_pct === null ? (
                  <Badge variant="outline">subiect nou</Badge>
                ) : (
                  <span className="tabular-nums">
                    {topic.change_pct > 0 ? "+" : ""}
                    {formatPercent(topic.change_pct, 0)}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const result = await apiGet("/api/overview", { filters });

  if (!result.ok) {
    return (
      <ScreenPage path="/">
        <ErrorNotice message={result.error.message} />
        <Suspense fallback={<MarketCardSkeleton />}>
          <MarketCard />
        </Suspense>
      </ScreenPage>
    );
  }

  const data = result.data;
  return (
    <ScreenPage path="/">
      <PipelineStatus totals={data.totals} />
      <KpiCards kpis={data.kpis} relevantTotal={data.relevant_total} />
      <Card>
        <CardHeader>
          <CardTitle>Trend săptămânal</CardTitle>
          <CardDescription>Mențiuni relevante pe săptămână, pe brand.</CardDescription>
        </CardHeader>
        <CardContent>
          {data.trend.length === 0 ? (
            <EmptyState title="Încă nu există date pentru trend" />
          ) : (
            <TrendChart trend={data.trend} />
          )}
        </CardContent>
      </Card>
      <RisingTopics topics={data.rising_topics} window={data.rising_window} />
      <Suspense fallback={<MarketCardSkeleton />}>
        <MarketCard />
      </Suspense>
    </ScreenPage>
  );
}
