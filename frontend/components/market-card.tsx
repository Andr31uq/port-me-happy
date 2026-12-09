import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { BRAND_OPTIONS } from "@/lib/filters";
import { formatCalendarDate, formatInteger, formatMillions } from "@/lib/format";
import { brandColor } from "@/lib/labels";
import type { components } from "@/types/api";

type Market = components["schemas"]["Market"];

const SEGMENT_COLUMNS: ReadonlyArray<readonly [key: "b2c" | "b2b" | "prepay_active", label: string]> = [
  ["b2c", "B2C"],
  ["b2b", "B2B"],
  ["prepay_active", "Preplătit activ"],
];

function operatorLabel(id: string): string {
  return BRAND_OPTIONS.find((b) => b.id === id)?.label ?? id;
}

/** Brand colour only for known brands (data series); anything else stays neutral. */
function seriesColor(id: string): string {
  return BRAND_OPTIONS.some((b) => b.id === id) || id === "telekom"
    ? brandColor(id)
    : "var(--muted-foreground)";
}

function MarketBody({ market }: { market: Market }) {
  const customers = Object.entries(market.mobile_customers_total);
  const segments = Object.entries(market.segments_end_2025);
  const maxCustomers = Math.max(...customers.map(([, c]) => c.value), 0);
  const meta = market.segments_meta;

  if (customers.length === 0 && segments.length === 0) {
    return (
      <p className="text-sm text-muted-foreground" role="status">
        Încă nu avem date de piață.
      </p>
    );
  }

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section aria-labelledby="market-customers" className="flex flex-col gap-3">
        <h3 className="text-sm font-medium" id="market-customers">
          Clienți de telefonie mobilă
        </h3>
        {customers.length === 0 ? (
          <p className="text-sm text-muted-foreground">Încă nu avem date.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {customers.map(([id, count]) => (
              <li className="flex flex-col gap-1" key={id}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-sm">{operatorLabel(id)}</span>
                  <span className="font-semibold tabular-nums">{formatMillions(count.value)}</span>
                </div>
                <div aria-hidden="true" className="h-2 rounded-full bg-muted">
                  <div
                    className="h-2 rounded-full"
                    style={{
                      background: seriesColor(id),
                      width: `${maxCustomers > 0 ? (count.value / maxCustomers) * 100 : 0}%`,
                    }}
                  />
                </div>
                <span className="text-xs text-muted-foreground">
                  la {formatCalendarDate(count.as_of)} · {count.source}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section aria-labelledby="market-segments" className="flex flex-col gap-3">
        <h3 className="text-sm font-medium" id="market-segments">
          Segmente la finalul lui 2025
        </h3>
        {segments.length === 0 ? (
          <p className="text-sm text-muted-foreground">Încă nu avem date.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs text-muted-foreground">
                  <th className="py-1 pr-2 text-left font-normal" scope="col">
                    Operator
                  </th>
                  {SEGMENT_COLUMNS.map(([key, label]) => (
                    <th className="px-2 py-1 text-right font-normal" key={key} scope="col">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {segments.map(([id, counts]) => (
                  <tr className="border-t" key={id}>
                    <th className="py-1.5 pr-2 text-left font-normal" scope="row">
                      <span className="inline-flex items-center gap-2">
                        <span
                          aria-hidden="true"
                          className="size-2.5 rounded-full"
                          style={{ background: seriesColor(id) }}
                        />
                        {operatorLabel(id)}
                      </span>
                    </th>
                    {SEGMENT_COLUMNS.map(([key]) => (
                      <td className="px-2 py-1.5 text-right tabular-nums" key={key}>
                        {formatInteger(counts[key])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {meta ? (
          <span className="text-xs text-muted-foreground">
            {meta.source} · la {formatCalendarDate(meta.as_of)} · unitate: {meta.unit}
          </span>
        ) : null}
      </section>
    </div>
  );
}

function MarketShell({ children }: { children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Date de piață</CardTitle>
        <CardDescription>
          Cifre oficiale și estimări de piață, nu mențiuni. Nu depinde de filtre.
        </CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

export function MarketCardSkeleton() {
  return (
    <MarketShell>
      <div aria-busy="true" className="grid gap-6 lg:grid-cols-2" role="status">
        <span className="sr-only">Se încarcă datele de piață</span>
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    </MarketShell>
  );
}

/** Market reference figures from GET /api/market; independent of the global filters. */
export async function MarketCard() {
  const result = await apiGet("/api/market");
  return (
    <MarketShell>
      {result.ok ? (
        <MarketBody market={result.data} />
      ) : (
        <p className="text-sm" role="alert">
          <span className="font-medium">Nu am putut încărca datele de piață. </span>
          <span className="text-muted-foreground">{result.error.message}</span>
        </p>
      )}
    </MarketShell>
  );
}
