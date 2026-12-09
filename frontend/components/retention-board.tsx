"use client";

import { QuoteIcon } from "lucide-react";
import { useRef } from "react";

import { SourceLink } from "@/components/mention-item";
import { MentionsSheet, useMentionsSheet } from "@/components/mentions-sheet";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatCount, formatDateTime, formatPercent, isSmallSample } from "@/lib/format";
import { categoryLabel, sourceLabel } from "@/lib/labels";
import { useGlobalFilters } from "@/lib/use-filters";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Retention = components["schemas"]["Retention"];
type Reason = components["schemas"]["Reason"];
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
const SECTIONS: readonly Section[] = [
  {
    driver: "PUSH",
    title: "De ce pleacă",
    hint: (brand) => `Ce îi împinge pe clienții ${brand} spre alt operator.`,
    bar: "bg-rose-700",
    reasons: (data) => data.push,
    total: (data) => data.push_n,
  },
  {
    driver: "STAY",
    title: "De ce rămân",
    hint: (brand) => `Ce apreciază clienții ${brand} la operatorul lor.`,
    bar: "bg-teal-700",
    reasons: (data) => data.stay,
    total: (data) => data.stay_n,
  },
  {
    driver: "PULL",
    title: "Ce îi atrage",
    hint: (brand) => `Ce îi atrage la ${brand} pe clienții altor operatori.`,
    bar: "bg-teal-700",
    reasons: (data) => data.pull,
    total: (data) => data.pull_n,
  },
  {
    driver: "BARRIER",
    title: "Ce îi ține",
    hint: (brand) => `Ce îi oprește pe clienții ${brand} să plece, deși ar vrea.`,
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

/** The four lists of PRD §6.3 for one operator; every reason has its n, a real quote and the mentions behind it. */
export function RetentionBoard({ data }: { data: Retention }) {
  const { filters } = useGlobalFilters();
  const sheet = useMentionsSheet(filters);
  const lastTrigger = useRef<HTMLElement | null>(null);

  return (
    <>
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
                    Niciun motiv de acest fel în mențiunile din filtru.
                  </p>
                ) : (
                  <>
                    <ul className="divide-y">{reasons.slice(0, TOP).map(row)}</ul>
                    {reasons.length > TOP ? (
                      <details className="mt-3 border-t pt-3">
                        <summary className="cursor-pointer text-xs text-primary">
                          Încă {formatCount(reasons.length - TOP, "motiv", "motive")}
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
