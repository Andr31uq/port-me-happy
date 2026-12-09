import type { Metadata } from "next";

import { OperatorTabs } from "@/components/operator-tabs";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { countyShapes, MAP_HEIGHT, MAP_WIDTH } from "@/components/viz/county-shapes";
import { GeoView } from "@/components/viz/geo-view";
import { apiGet } from "@/lib/api";
import { BRAND_OPTIONS, COMPARE_MIN, parseCompare } from "@/lib/filters";
import { filtersFromPage, pageParam, type PageSearchParams } from "@/lib/search-params";

export const metadata: Metadata = { title: "Geografie" };

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const wanted = await pageParam(searchParams, "operator");
  const operators =
    filters.brands.length > 0
      ? BRAND_OPTIONS.filter((b) => filters.brands.includes(b.id))
      : BRAND_OPTIONS;
  const operator = operators.find((b) => b.id === wanted)?.id ?? null;
  const compare = parseCompare(await pageParam(searchParams, "compare"));
  const [result, comparison, shapes] = await Promise.all([
    apiGet("/api/geo", { filters, query: { brand: operator } }),
    compare.length >= COMPARE_MIN
      ? apiGet("/api/geo/compare", {
          filters,
          query: { brand: operator, counties: compare.join(",") },
        })
      : null,
    countyShapes(),
  ]);

  return (
    <ScreenPage path="/geografie">
      <OperatorTabs allLabel="Toți operatorii" options={operators} selected={operator} />
      {!result.ok ? (
        <ErrorNotice message={result.error.message} />
      ) : result.data.coverage.relevant === 0 ? (
        <EmptyState
          hint="Harta se colorează după ce mențiunile colectate sunt analizate și unele spun din ce județ vin."
          title="Nicio mențiune analizată în filtrul ales"
        />
      ) : (
        <GeoView
          compare={compare}
          comparison={comparison}
          data={result.data}
          operator={operator}
          shapes={shapes}
          viewBox={`0 0 ${MAP_WIDTH} ${MAP_HEIGHT}`}
        />
      )}
    </ScreenPage>
  );
}
