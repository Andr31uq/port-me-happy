"use client";

import { ExternalLinkIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { apiGet } from "@/lib/api";
import { BRAND_OPTIONS, SOURCE_OPTIONS, type GlobalFilters } from "@/lib/filters";
import { formatCount, formatDateTime } from "@/lib/format";
import { categoryLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

type Mention = components["schemas"]["MentionOut"];
type Opinion = components["schemas"]["OpinionOut"];

export type QuoteCell = { brand: string; category: string };

const PAGE_SIZE = 10;

const DRIVER_LABELS: Record<string, string> = {
  PUSH: "PUSH",
  PULL: "PULL",
  STAY: "STAY",
  BARRIER: "BARRIER",
  NONE: "fără driver",
};

function brandLabel(id: string): string {
  return BRAND_OPTIONS.find((b) => b.id === id)?.label ?? id;
}

function sourceLabel(id: string): string {
  return SOURCE_OPTIONS.find((s) => s.id === id)?.label ?? id;
}

function formatSentiment(value: number): string {
  return new Intl.NumberFormat("ro-RO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  }).format(value);
}

export type State =
  | { status: "loading"; items: Mention[]; total: number; page: number; pages: number }
  | { status: "ready"; items: Mention[]; total: number; page: number; pages: number }
  | { status: "error"; items: Mention[]; total: number; page: number; pages: number; message: string };

const INITIAL: State = { status: "loading", items: [], total: 0, page: 0, pages: 0 };

function MatchingOpinion({ opinion }: { opinion: Opinion }) {
  const tone =
    opinion.sentiment < -0.05
      ? "border-rose-700/60 bg-rose-950/40"
      : opinion.sentiment > 0.05
        ? "border-teal-700/60 bg-teal-950/40"
        : "border-border bg-muted/30";
  return (
    <div className={`flex flex-col gap-1 rounded-md border p-2 text-xs ${tone}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {brandLabel(opinion.brand)} · {categoryLabel(opinion.category)}
        </span>
        <span className="tabular-nums">sentiment {formatSentiment(opinion.sentiment)}</span>
        <Badge variant="outline">{DRIVER_LABELS[opinion.driver] ?? opinion.driver}</Badge>
      </div>
      {opinion.evidence ? (
        <p className="text-muted-foreground">„{opinion.evidence}”</p>
      ) : null}
    </div>
  );
}

function MentionItem({ mention, cell }: { mention: Mention; cell: QuoteCell }) {
  const matching = mention.opinions.filter(
    (o) => o.brand === cell.brand && o.category === cell.category
  );
  const [expanded, setExpanded] = useState(false);
  // The text is clamped to six lines; the button appears only when something is really cut off,
  // which depends on the panel width, so it is measured instead of guessed from the length.
  const [clipped, setClipped] = useState(false);
  const textRef = useRef<HTMLParagraphElement | null>(null);
  useEffect(() => {
    const element = textRef.current;
    if (!element || expanded) return;
    const observer = new ResizeObserver(() => {
      setClipped(element.scrollHeight > element.clientHeight + 1);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [expanded, mention.text]);
  return (
    <li className="flex flex-col gap-2 rounded-lg border p-3">
      <p
        className={cn("text-sm whitespace-pre-line", !expanded && "line-clamp-6")}
        ref={textRef}
      >
        {mention.text}
      </p>
      {clipped || expanded ? (
        <button
          aria-expanded={expanded}
          className="self-start text-xs text-primary underline-offset-2 hover:underline focus-visible:underline"
          onClick={() => setExpanded((value) => !value)}
          type="button"
        >
          {expanded ? "Arată mai puțin" : "Arată tot textul"}
        </button>
      ) : null}
      {matching.map((opinion, index) => (
        <MatchingOpinion
          key={`${opinion.service ?? "-"}-${index}`}
          opinion={opinion}
        />
      ))}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>{sourceLabel(mention.source)}</span>
        <time dateTime={mention.created_at}>
          {formatDateTime(mention.created_at)}
          {mention.created_at_estimated ? " (dată estimată)" : ""}
        </time>
        {mention.url ? (
          <a
            className="inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline focus-visible:underline"
            href={mention.url}
            rel="noopener noreferrer"
            target="_blank"
          >
            Deschide originalul
            <ExternalLinkIcon aria-hidden="true" className="size-3" />
          </a>
        ) : null}
      </div>
    </li>
  );
}

/** Loading state for the quotes panel; requests start from event handlers, stale ones are aborted. */
export function useCellQuotes(filters: GlobalFilters) {
  const [cell, setCell] = useState<QuoteCell | null>(null);
  const [state, setState] = useState<State>(INITIAL);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(
    async (target: QuoteCell, page: number, append: boolean) => {
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      setState((prev) =>
        append
          ? { ...prev, status: "loading" }
          : { status: "loading", items: [], total: 0, page: 0, pages: 0 }
      );
      const result = await apiGet("/api/mentions", {
        filters,
        query: {
          brand: target.brand,
          category: target.category,
          page,
          page_size: PAGE_SIZE,
        },
        signal: current.signal,
      });
      // A newer request (other cell, closed panel) replaced this one: drop the late answer.
      if (controller.current !== current || current.signal.aborted) return;
      if (!result.ok) {
        setState((prev) => ({
          status: "error",
          items: append ? prev.items : [],
          total: append ? prev.total : 0,
          page: append ? prev.page : 0,
          pages: append ? prev.pages : 0,
          message: result.error.message,
        }));
        return;
      }
      const data = result.data;
      setState((prev) => ({
        status: "ready",
        items: append ? [...prev.items, ...data.items] : data.items,
        total: data.total,
        page: data.page,
        pages: data.pages,
      }));
    },
    [filters]
  );

  // Abort an in-flight request when the page unmounts.
  useEffect(() => () => controller.current?.abort(), []);

  const open = useCallback(
    (target: QuoteCell) => {
      setCell(target);
      void load(target, 1, false);
    },
    [load]
  );

  const close = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    setCell(null);
  }, []);

  const more = useCallback(() => {
    if (cell) void load(cell, state.page + 1, true);
  }, [cell, load, state.page]);

  const retry = useCallback(() => {
    if (cell) void load(cell, state.items.length > 0 ? state.page + 1 : 1, state.items.length > 0);
  }, [cell, load, state.items.length, state.page]);

  return { cell, state, open, close, more, retry };
}

/** Side panel with the real mentions behind one brand x category cell of the matrix. */
export function CellQuotesSheet({
  cell,
  state,
  onClose,
  onMore,
  onRetry,
  returnFocusTo,
}: {
  cell: QuoteCell | null;
  state: State;
  onClose: () => void;
  onMore: () => void;
  onRetry: () => void;
  returnFocusTo: React.RefObject<HTMLElement | null>;
}) {
  return (
    <Sheet
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      open={cell !== null}
    >
      <SheetContent
        className="data-[side=right]:sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocusTo.current?.focus();
        }}
      >
        <SheetHeader>
          <SheetTitle>
            {cell ? `${brandLabel(cell.brand)} · ${categoryLabel(cell.category)}` : "Citate"}
          </SheetTitle>
          <SheetDescription>
            {state.status === "ready" || state.items.length > 0
              ? state.total > 0
                ? `${formatCount(state.total, "mențiune", "mențiuni")}, cele mai recente întâi. Se aplică filtrele globale.`
                : "Se aplică filtrele globale."
              : "Mențiuni reale cu o opinie despre acest brand și această categorie."}
          </SheetDescription>
        </SheetHeader>
        <div
          aria-busy={state.status === "loading"}
          className="flex flex-1 flex-col gap-3 overflow-y-auto px-4 pb-4"
        >
          {state.items.length > 0 ? (
            <ul className="flex flex-col gap-3">
              {cell
                ? state.items.map((mention) => (
                    <MentionItem cell={cell} key={mention.id} mention={mention} />
                  ))
                : null}
            </ul>
          ) : null}
          {state.status === "loading" ? (
            <div className="flex flex-col gap-3" role="status">
              <span className="sr-only">Se încarcă citatele</span>
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
            </div>
          ) : null}
          {state.status === "ready" && state.items.length === 0 ? (
            <p className="rounded-lg border p-4 text-center text-sm text-muted-foreground" role="status">
              Nicio mențiune pentru filtrele alese
            </p>
          ) : null}
          {state.status === "error" ? (
            <div className="flex flex-col items-start gap-2 rounded-lg border border-destructive/50 p-3 text-sm" role="alert">
              <p className="font-medium">Nu am putut încărca citatele</p>
              <p className="text-muted-foreground">{state.message}</p>
              <Button onClick={onRetry} size="sm" variant="outline">
                Reîncearcă
              </Button>
            </div>
          ) : null}
          {state.status === "ready" && state.page < state.pages ? (
            <Button onClick={onMore} size="sm" variant="outline">
              Mai multe
            </Button>
          ) : null}
        </div>
      </SheetContent>
    </Sheet>
  );
}
