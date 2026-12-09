import type { Metadata } from "next";

import { SentimentHeatmap } from "@/components/sentiment-heatmap";
import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { Card, CardContent } from "@/components/ui/card";
import { apiGet } from "@/lib/api";
import { filtersFromPage, type PageSearchParams } from "@/lib/search-params";

export const metadata: Metadata = { title: "Matrice competitivă" };

export default async function Page({ searchParams }: { searchParams: PageSearchParams }) {
  const filters = await filtersFromPage(searchParams);
  const result = await apiGet("/api/matrix", { filters });

  if (!result.ok) {
    return (
      <ScreenPage path="/competitie">
        <ErrorNotice message={result.error.message} />
      </ScreenPage>
    );
  }

  return (
    <ScreenPage path="/competitie">
      {result.data.length === 0 ? (
        <EmptyState hint="Matricea apare după ce mențiunile sunt analizate și au opinii pe categorii." />
      ) : (
        <Card>
          <CardContent className="pt-6">
            <SentimentHeatmap cells={result.data} />
          </CardContent>
        </Card>
      )}
    </ScreenPage>
  );
}
