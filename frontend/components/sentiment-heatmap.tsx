"use client";

import { useRef } from "react";

import { MentionsSheet, useMentionsSheet } from "@/components/mentions-sheet";
import { useGlobalFilters } from "@/lib/use-filters";
import { BRAND_OPTIONS } from "@/lib/filters";
import { formatInteger, formatSentiment, isSmallSample } from "@/lib/format";
import { CATEGORY_LABELS } from "@/lib/labels";
import type { components } from "@/types/api";
import { cn } from "@/lib/utils";

type MatrixCell = components["schemas"]["MatrixCell"];

// Diverging scale for sentiment (-1..1): rose <- neutral grey -> teal.
// Brand colours are deliberately not used here.
const NEG = "#be123c";
const POS = "#0f766e";
const MID = "#262626";

function cellColor(sentiment: number): string {
  const t = Math.min(1, Math.abs(sentiment));
  return `color-mix(in oklab, ${MID}, ${sentiment < 0 ? NEG : POS} ${Math.round(t * 100)}%)`;
}

export function SentimentHeatmap({ cells }: { cells: MatrixCell[] }) {
  const { filters } = useGlobalFilters();
  const quotes = useMentionsSheet(filters);
  // Remembers the clicked cell so focus can return to it when the panel closes.
  const lastTrigger = useRef<HTMLElement | null>(null);
  const brands = BRAND_OPTIONS.filter(
    (b) => filters.brands.length === 0 || filters.brands.includes(b.id)
  );
  const find = (brand: string, category: string) =>
    cells.find((c) => c.brand === brand && c.category === category);

  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] border-separate border-spacing-0.5 text-sm">
          <caption className="sr-only">
            Sentimentul mediu și numărul de opinii pe brand și categorie
          </caption>
          <thead>
            <tr>
              <th className="p-2 text-left font-medium text-muted-foreground" scope="col">
                Categorie
              </th>
              {brands.map((brand) => (
                <th className="p-2 text-center font-medium" key={brand.id} scope="col">
                  {brand.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {CATEGORY_LABELS.map(([key, label]) => (
              <tr key={key}>
                <th className="p-2 text-left font-normal" scope="row">
                  {label}
                </th>
                {brands.map((brand) => {
                  const cell = find(brand.id, key);
                  if (!cell || cell.avg_sentiment === null) {
                    return (
                      <td
                        className="rounded-md border border-dashed p-2 text-center text-muted-foreground"
                        key={brand.id}
                        title="Nu există date"
                      >
                        n/a
                      </td>
                    );
                  }
                  const small = isSmallSample(cell.n);
                  const brandName = brand.label;
                  return (
                    <td className="p-0" key={brand.id}>
                      <button
                        aria-label={`${brandName}, ${label}: sentiment mediu ${formatSentiment(cell.avg_sentiment)}, ${formatInteger(cell.n)} opinii${small ? ", eșantion mic" : ""}. Deschide citatele.`}
                        className={cn(
                          "w-full cursor-pointer rounded-md p-2 text-center outline-none transition-opacity hover:ring-2 hover:ring-white/40 focus-visible:ring-2 focus-visible:ring-ring",
                          small && "opacity-45"
                        )}
                        onClick={(event) => {
                          lastTrigger.current = event.currentTarget;
                          quotes.open({
                            title: `${brandName} · ${label}`,
                            query: { brand: brand.id, category: key },
                            matches: (o) => o.brand === brand.id && o.category === key,
                          });
                        }}
                        style={{ background: cellColor(cell.avg_sentiment) }}
                        title={
                          small
                            ? `Eșantion mic (n = ${cell.n}, sub 10)`
                            : `n = ${cell.n}`
                        }
                        type="button"
                      >
                        <span className="font-semibold tabular-nums">
                          {formatSentiment(cell.avg_sentiment)}
                        </span>
                        <span className="block text-xs text-white/80">
                          n = {formatInteger(cell.n)}
                        </span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
        <span>Negativ</span>
        <span
          aria-hidden="true"
          className="h-3 w-40 rounded-sm"
          style={{ background: `linear-gradient(to right, ${NEG}, ${MID}, ${POS})` }}
        />
        <span>Pozitiv</span>
        <span className="ml-2">Estompat: eșantion mic (n sub 10). n/a: fără date. Click pe o celulă: citatele.</span>
      </div>
      <MentionsSheet
        onClose={quotes.close}
        onMore={quotes.more}
        onRetry={quotes.retry}
        state={quotes.state}
        returnFocusTo={lastTrigger}
        target={quotes.target}
      />
    </div>
  );
}
