"use client";

import { QuoteIcon } from "lucide-react";
import Link from "next/link";
import { useRef } from "react";

import { SourceLink } from "@/components/mention-item";
import { MentionsSheet, useMentionsSheet } from "@/components/mentions-sheet";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatCount, formatDateTime, formatPercent, isSmallSample } from "@/lib/format";
import { brandLabel, categoryLabel, seriesColor, sourceLabel } from "@/lib/labels";
import { useGlobalFilters } from "@/lib/use-filters";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Retention = components["schemas"]["Retention"];
type Reason = components["schemas"]["Reason"];
type Flow = components["schemas"]["MigrationFlow"];
type Driver = "PUSH" | "STAY" | "PULL" | "BARRIER";

/** Reasons shown before the rest of the list is folded. */
const TOP = 4;

type Section = {
  driver: Driver;
  title: string;
  hint: (brand: string) => string;
  bar: string;
  reasons: (data: Retention) => Reason[];
  total: (data: Retention) => number;
};

// Red/green would read as good/bad brands; these hues are the sentiment scale of the matrix screen.
// The texts follow the drivers of prompt v2 (docs/ARHITECTURE.md §6): PUSH is any complaint, not a departure.
const SECTIONS: readonly Section[] = [
  {
    driver: "PUSH",
    title: "Ce reclamă",
    hint: (brand) =>
      `Plângeri și experiențe proaste cu ${brand}. Cine se plânge nu spune neapărat că pleacă.`,
    bar: "bg-rose-700",
    reasons: (data) => data.push,
    total: (data) => data.push_n,
  },
  {
    driver: "STAY",
    title: "Ce îi mulțumește",
    hint: (brand) => `Ce laudă la ${brand} cei care îl folosesc deja.`,
    bar: "bg-teal-700",
    reasons: (data) => data.stay,
    total: (data) => data.stay_n,
  },
  {
    driver: "PULL",
    title: "Ce îi atrage",
    hint: (brand) => `De ce e ales ${brand}: recomandări, oferte lăudate, comparații câștigate.`,
    bar: "bg-teal-700",
    reasons: (data) => data.pull,
    total: (data) => data.pull_n,
  },
  {
    driver: "BARRIER",
    title: "Ce îi împiedică să schimbe",
    hint: (brand) =>
      `Ce îi oprește să plece de la ${brand} (contract, rate) sau să vină la ${brand} (acoperire, preț).`,
    bar: "bg-neutral-500",
    reasons: (data) => data.barrier,
    total: (data) => data.barrier_n,
  },
];

function ReasonRow({
  reason,
  bar,
  onOpen,
}: {
  reason: Reason;
  bar: string;
  onOpen: (trigger: HTMLElement) => void;
}) {
  const small = isSmallSample(reason.n);
  return (
    <li className="flex flex-col gap-1.5 py-3 first:pt-0 last:pb-0">
      <button
        className="group flex cursor-pointer flex-col gap-1 rounded-md text-left outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={(event) => onOpen(event.currentTarget)}
        title={small ? "Eșantion mic (n sub 10). Deschide toate mențiunile." : "Deschide toate mențiunile"}
        type="button"
      >
        <span className="flex items-baseline justify-between gap-3">
          <span className="font-medium underline-offset-2 group-hover:underline">
            {categoryLabel(reason.category)}
          </span>
          <span className={cn("shrink-0 tabular-nums", small && "text-muted-foreground")}>
            <span className="font-semibold">{formatPercent(reason.pct, 0)}</span>
            <span className="text-xs text-muted-foreground"> · n = {reason.n}</span>
          </span>
        </span>
        <span aria-hidden="true" className="h-1.5 w-full rounded-full bg-neutral-800">
          <span
            className={cn("block h-1.5 rounded-full", bar, small && "opacity-50")}
            style={{ width: `${reason.pct}%` }}
          />
        </span>
      </button>
      {reason.quote ? (
        <figure className="flex gap-2">
          <QuoteIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
          <div className="min-w-0">
            <blockquote className="line-clamp-3 text-sm break-words" title={reason.quote}>
              „{reason.quote}”
            </blockquote>
            <figcaption className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              {reason.source ? <span>{sourceLabel(reason.source)}</span> : null}
              {reason.created_at ? (
                <time dateTime={reason.created_at}>
                  {formatDateTime(reason.created_at)}
                  {reason.created_at_estimated ? " (dată estimată)" : ""}
                </time>
              ) : null}
              <SourceLink url={reason.url} />
            </figcaption>
          </div>
        </figure>
      ) : null}
    </li>
  );
}

/** Declared moves on one side of the operator: where its customers go, or where they come from. */
function Moves({ label, moves }: { label: string; moves: Array<{ brand: string; n: number }> }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <dt className="w-24 shrink-0 text-muted-foreground">{label}</dt>
      <dd className="flex flex-1 flex-wrap gap-x-4 gap-y-1">
        {moves.length === 0 ? <span className="text-muted-foreground">niciun caz</span> : null}
        {moves.map(({ brand, n }) => (
          <span className="inline-flex items-center gap-1.5" key={brand}>
            <span
              aria-hidden="true"
              className="size-2.5 shrink-0 rounded-full"
              style={{ background: seriesColor(brand) }}
            />
            {brandLabel(brand)}
            <span className="tabular-nums text-muted-foreground">{n}</span>
          </span>
        ))}
      </dd>
    </div>
  );
}

/** Who says they leave: the declared intent (`churn_intent`, `migration_*`), kept apart from the complaints. */
function LeavingCard({
  data,
  flows,
  search,
  onOpen,
}: {
  data: Retention;
  /** Moves that start from or arrive at the operator; null when they could not be read. */
  flows: Flow[] | null;
  /** Global filters, for the link to the Migrare screen. */
  search: string;
  onOpen: (trigger: HTMLElement) => void;
}) {
  const { leaving } = data;
  const declared = (flows ?? []).filter(
    (f) => f.status === "declared" && f.from_brand !== f.to_brand
  );
  const out = declared.filter((f) => f.from_brand === data.brand);
  const into = declared.filter((f) => f.to_brand === data.brand);
  const stages: ReadonlyArray<readonly [label: string, n: number]> = [
    ["se gândesc să plece", leaving.considering_n],
    ["s-au hotărât", leaving.decided_n],
    ["au plecat deja", leaving.done_n],
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Cine spune că pleacă de la {data.label}</h2>
        </CardTitle>
        <CardDescription>
          Doar cei care o spun: au plecat, s-au hotărât sau se gândesc să plece. O plângere simplă nu
          intră aici.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-2">
        <div className="flex flex-col items-start gap-3">
          <p>
            <span className="text-3xl font-semibold tabular-nums">{formatPercent(leaving.pct)}</span>{" "}
            <span className="text-sm text-muted-foreground">
              {leaving.n} din {formatCount(data.n, "mențiune", "mențiuni")}
              {isSmallSample(leaving.n) ? " (eșantion mic)" : ""}
            </span>
          </p>
          {leaving.n > 0 ? (
            <>
              <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                {stages.map(([label, n]) => (
                  <li key={label}>
                    <span className="font-medium tabular-nums">{n}</span>{" "}
                    <span className="text-muted-foreground">{label}</span>
                  </li>
                ))}
              </ul>
              <Button onClick={(event) => onOpen(event.currentTarget)} size="sm" variant="outline">
                Vezi mențiunile
              </Button>
            </>
          ) : null}
        </div>
        {flows ? (
          <div className="flex flex-col gap-3 text-sm">
            <h3 className="font-medium">Migrări declarate</h3>
            <dl className="flex flex-col gap-2">
              <Moves label="Pleacă la" moves={out.map((f) => ({ brand: f.to_brand, n: f.n }))} />
              <Moves label="Vin de la" moves={into.map((f) => ({ brand: f.from_brand, n: f.n }))} />
            </dl>
            <Link
              className="self-start text-xs text-primary underline-offset-2 hover:underline focus-visible:underline"
              href={`/migrare${search}`}
            >
              Vezi ecranul Migrare
            </Link>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

/**
 * Who leaves the operator, then the four lists of PRD §6.3; every reason has its n, a real quote and the
 * mentions behind it.
 */
export function RetentionBoard({ data, flows }: { data: Retention; flows: Flow[] | null }) {
  const { filters, search } = useGlobalFilters();
  const sheet = useMentionsSheet(filters);
  const lastTrigger = useRef<HTMLElement | null>(null);

  return (
    <>
      <LeavingCard
        data={data}
        flows={flows}
        onOpen={(trigger) => {
          lastTrigger.current = trigger;
          sheet.open({
            title: `${data.label} · Cine spune că pleacă`,
            query: { leaving: data.brand },
            filters: { brands: [] },
          });
        }}
        search={search}
      />
      <div className="grid gap-4 lg:grid-cols-2">
        {SECTIONS.map((section) => {
          const reasons = section.reasons(data);
          const row = (reason: Reason) => (
            <ReasonRow
              bar={section.bar}
              key={reason.category}
              onOpen={(trigger) => {
                lastTrigger.current = trigger;
                sheet.open({
                  title: `${data.label} · ${section.title} · ${categoryLabel(reason.category)}`,
                  query: { brand: data.brand, category: reason.category, driver: section.driver },
                  // One operator at a time: a `brands` filter from another screen must not empty the list.
                  filters: { brands: [] },
                  matches: (o) =>
                    o.brand === data.brand && o.category === reason.category && o.driver === section.driver,
                });
              }}
              reason={reason}
            />
          );
          return (
            <Card key={section.driver}>
              <CardHeader>
                <CardTitle className="flex items-baseline justify-between gap-2">
                  <h2>
                    {section.title}{" "}
                    <span className="text-xs font-normal text-muted-foreground">{section.driver}</span>
                  </h2>
                  <span className="text-xs font-normal text-muted-foreground">
                    {formatCount(section.total(data), "mențiune", "mențiuni")}
                  </span>
                </CardTitle>
                <CardDescription>{section.hint(data.label)}</CardDescription>
              </CardHeader>
              <CardContent>
                {reasons.length === 0 ? (
                  <p className="py-6 text-center text-sm text-muted-foreground" role="status">
                    Nicio opinie de acest fel în mențiunile din filtru.
                  </p>
                ) : (
                  <>
                    <ul className="divide-y">{reasons.slice(0, TOP).map(row)}</ul>
                    {reasons.length > TOP ? (
                      <details className="mt-3 border-t pt-3">
                        <summary className="cursor-pointer text-xs text-primary">
                          Încă {formatCount(reasons.length - TOP, "subiect", "subiecte")}
                        </summary>
                        <ul className="mt-3 divide-y">{reasons.slice(TOP).map(row)}</ul>
                      </details>
                    ) : null}
                  </>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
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
