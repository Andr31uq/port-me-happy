import type { Metadata } from "next";

import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { MigrationView } from "@/components/viz/migration-view";
import { apiGet } from "@/lib/api";
import { filtersFromPage, type PageSearchParams } from "@/lib/search-params";

export const metadata: Metadata = { title: "Migrare" };

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const result = await apiGet("/api/migrations", { filters });

  return (
    <ScreenPage path="/migrare">
      {!result.ok ? (
        <ErrorNotice message={result.error.message} />
      ) : result.data.flows.length === 0 ? (
        <EmptyState
          hint="Fluxurile apar când cineva spune explicit că a trecut sau vrea să treacă de la un operator la altul."
          title="Nicio migrare declarată în filtrul ales"
        />
      ) : (
        <MigrationView data={result.data} />
      )}
    </ScreenPage>
  );
}
