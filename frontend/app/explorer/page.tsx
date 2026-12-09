import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { ExplorerControls } from "@/components/explorer-controls";
import { ExplorerTable } from "@/components/explorer-table";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { apiGet } from "@/lib/api";
import { filtersToSearch } from "@/lib/filters";
import { formatCount, formatInteger } from "@/lib/format";
import { CATEGORY_LABELS, DRIVER_LABELS } from "@/lib/labels";
import { filtersFromPage, pageParam, type PageSearchParams } from "@/lib/search-params";

export const metadata: Metadata = { title: "Explorer" };

const PAGE_SIZE = 25;

/** Keeps a URL value only when the API knows it, so a stale link never turns into an error. */
function known(value: string | null, list: ReadonlyArray<readonly [string, string]>): string | null {
  return list.some(([key]) => key === value) ? value : null;
}

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const q = ((await pageParam(searchParams, "q")) ?? "").trim();
  const category = known(await pageParam(searchParams, "category"), CATEGORY_LABELS);
  const driver = known(await pageParam(searchParams, "driver"), DRIVER_LABELS);
  const page = Math.max(1, Number.parseInt((await pageParam(searchParams, "page")) ?? "1", 10) || 1);
  const result = await apiGet("/api/mentions", {
    filters,
    query: { q, category, driver, page, page_size: PAGE_SIZE },
  });

  const href = (target: number) => {
    const own = new URLSearchParams();
    if (q) own.set("q", q);
    if (category) own.set("category", category);
    if (driver) own.set("driver", driver);
    if (target > 1) own.set("page", String(target));
    const search = [filtersToSearch(filters), own.toString()].filter(Boolean).join("&");
    return search ? `/explorer?${search}` : "/explorer";
  };

  // A link saved when there were more results: show the last page instead of an empty table.
  if (result.ok && result.data.pages > 0 && page > result.data.pages) {
    redirect(href(result.data.pages));
  }

  return (
    <ScreenPage path="/explorer">
      {/* A new search in the URL (a link, the back button) must also reset the text box. */}
      <ExplorerControls category={category} driver={driver} key={q} q={q} />
      {!result.ok ? (
        <ErrorNotice message={result.error.message} />
      ) : result.data.total === 0 ? (
        <EmptyState
          hint="Aici apar mențiunile analizate. Dacă ai filtre active, încearcă o perioadă mai lungă sau altă căutare."
          title="Nicio mențiune pentru filtrele alese"
        />
      ) : (
        <Card>
          <CardContent className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
              <p>
                {formatCount(result.data.total, "mențiune", "mențiuni")}, cele mai noi întâi
                {result.data.pages > 1
                  ? ` · pagina ${formatInteger(result.data.page)} din ${formatInteger(result.data.pages)}`
                  : ""}
              </p>
              {result.data.pages > 1 ? (
                <nav aria-label="Pagini" className="flex gap-2">
                  {result.data.page > 1 ? (
                    <Button asChild size="sm" variant="outline">
                      <Link href={href(result.data.page - 1)}>Înapoi</Link>
                    </Button>
                  ) : null}
                  {result.data.page < result.data.pages ? (
                    <Button asChild size="sm" variant="outline">
                      <Link href={href(result.data.page + 1)}>Înainte</Link>
                    </Button>
                  ) : null}
                </nav>
              ) : null}
            </div>
            <ExplorerTable items={result.data.items} key={result.data.page} />
          </CardContent>
        </Card>
      )}
    </ScreenPage>
  );
}
