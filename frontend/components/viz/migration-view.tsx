"use client";

import { useRef } from "react";

import { MentionsSheet, useMentionsSheet } from "@/components/mentions-sheet";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { MigrationSankey } from "@/components/viz/migration-sankey";
import { formatCount, formatInteger, isSmallSample } from "@/lib/format";
import { brandLabel, categoryLabel, seriesColor } from "@/lib/labels";
import { useGlobalFilters } from "@/lib/use-filters";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Migrations = components["schemas"]["Migrations"];
type Flow = components["schemas"]["MigrationFlow"];

function BrandCell({ brand, label }: { brand: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span
        aria-hidden="true"
        className="size-2.5 shrink-0 rounded-full"
        style={{ background: seriesColor(brand) }}
      />
      {label}
    </span>
  );
}

/** Why a declared move is listed but not drawn. */
function leftOut(flow: Flow): string | null {
  if (flow.in_chart || flow.status !== "declared") return null;
  if (flow.from_brand === "unknown" || flow.to_brand === "unknown") return "operator nenumit";
  if (flow.from_brand === flow.to_brand) return "același operator";
  return "doar în tabel";
}

/** Sankey of declared moves, plus the table with everything; both open the source comments. */
export function MigrationView({ data }: { data: Migrations }) {
  const { filters } = useGlobalFilters();
  const sheet = useMentionsSheet(filters);
  const lastTrigger = useRef<HTMLElement | null>(null);

  const open = (from: string, to: string, status: string, trigger: Element) => {
    // SVG elements take focus too; only the type is narrower.
    lastTrigger.current = trigger as HTMLElement;
    sheet.open({
      title: `${brandLabel(from)} → ${brandLabel(to)}`,
      query: { migration_from: from, migration_to: to, migration_status: status },
      // The flow already names its operators; the `brands` filter works on opinions, not on moves.
      filters: { brands: [] },
    });
  };

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Cine pleacă și unde ajunge</h2>
          </CardTitle>
          <CardDescription>
            {formatCount(data.in_chart_n, "migrare declarată", "migrări declarate")} în grafic
            {data.declared_n > data.in_chart_n
              ? `, din ${formatInteger(data.declared_n)} (restul sunt în tabel)`
              : ""}
            . Grosimea benzii e numărul de cazuri; eticheta e motivul dominant și câți îl
            spun. Click pe o bandă:
            comentariile sursă.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {data.links.length === 0 ? (
            <p className="py-10 text-center text-sm text-muted-foreground" role="status">
              Nicio migrare declarată cu ambii operatori numiți în filtrul ales.
            </p>
          ) : (
            <MigrationSankey
              data={data}
              onSelect={(link, trigger) =>
                open(link.from_brand, link.to_brand, "declared", trigger)
              }
            />
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Toate migrările</h2>
          </CardTitle>
          <CardDescription>
            Doar ce spun oamenii explicit:{" "}
            {formatCount(data.declared_n, "migrare declarată", "migrări declarate")} și{" "}
            {formatCount(data.considering_n, "migrare în considerare", "migrări în considerare")}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>De la</TableHead>
                <TableHead>La</TableHead>
                <TableHead className="text-right">Cazuri</TableHead>
                <TableHead>Motiv dominant</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>
                  <span className="sr-only">Comentarii</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.flows.map((flow) => {
                const note = leftOut(flow);
                const small = isSmallSample(flow.n);
                return (
                  <TableRow key={`${flow.from_brand}-${flow.to_brand}-${flow.status}`}>
                    <TableCell>
                      <BrandCell brand={flow.from_brand} label={flow.from_label} />
                    </TableCell>
                    <TableCell>
                      <BrandCell brand={flow.to_brand} label={flow.to_label} />
                    </TableCell>
                    <TableCell
                      className={cn("text-right tabular-nums", small && "text-muted-foreground")}
                      title={small ? "Eșantion mic (n sub 10)" : undefined}
                    >
                      {formatInteger(flow.n)}
                    </TableCell>
                    <TableCell>
                      {flow.top_reason ? (
                        <>
                          {categoryLabel(flow.top_reason)}
                          <span className="text-xs text-muted-foreground">
                            {" "}
                            · n = {flow.top_reason_n}
                          </span>
                        </>
                      ) : (
                        <span className="text-muted-foreground">n/a</span>
                      )}
                    </TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-2">
                        <Badge variant="outline">
                          {flow.status === "declared" ? "declarată" : "în considerare"}
                        </Badge>
                        {note ? (
                          <span className="text-xs text-muted-foreground">{note}</span>
                        ) : null}
                      </span>
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        aria-label={`Comentariile pentru ${flow.from_label} → ${flow.to_label}`}
                        onClick={(event) =>
                          open(flow.from_brand, flow.to_brand, flow.status, event.currentTarget)
                        }
                        size="xs"
                        variant="ghost"
                      >
                        Comentarii
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <MentionsSheet
        onClose={sheet.close}
        onMore={sheet.more}
        onRetry={sheet.retry}
        returnFocusTo={lastTrigger}
        state={sheet.state}
        target={sheet.target}
      />
    </>
  );
}
