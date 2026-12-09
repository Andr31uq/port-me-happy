import type { Metadata } from "next";

import { OperatorTabs } from "@/components/operator-tabs";
import { RetentionBoard } from "@/components/retention-board";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { apiGet } from "@/lib/api";
import { BRAND_OPTIONS } from "@/lib/filters";
import { formatCount } from "@/lib/format";
import { filtersFromPage, pageParam, type PageSearchParams } from "@/lib/search-params";

export const metadata: Metadata = { title: "Rămân / Pleacă" };

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const wanted = await pageParam(searchParams, "operator");
  const operators =
    filters.brands.length > 0
      ? BRAND_OPTIONS.filter((b) => filters.brands.includes(b.id))
      : BRAND_OPTIONS;
  const operator = operators.find((b) => b.id === wanted) ?? operators[0];
  const [result, migrations] = await Promise.all([
    apiGet("/api/retention", { filters, query: { brand: operator.id } }),
    apiGet("/api/migrations", { filters: { ...filters, brands: [operator.id] } }),
  ]);

  return (
    <ScreenPage path="/retentie">
      <OperatorTabs options={operators} selected={operator.id} />
      {!result.ok ? (
        <ErrorNotice message={result.error.message} />
      ) : result.data.n === 0 ? (
        <EmptyState
          hint="Subiectele apar după ce mențiunile colectate sunt analizate. Dacă ai filtre active, încearcă o perioadă mai lungă."
          title={`Nicio mențiune analizată despre ${operator.label} în filtrul ales`}
        />
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            Din {formatCount(result.data.n, "mențiune", "mențiuni")} cu opinii despre {operator.label}.
            În liste, procentul e ponderea subiectului în lista lui. Click pe un subiect: toate
            mențiunile.
          </p>
          <RetentionBoard
            data={result.data}
            flows={migrations.ok ? migrations.data.flows : null}
          />
        </>
      )}
    </ScreenPage>
  );
}
