"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { MentionItem, type Mention, type Opinion } from "@/components/mention-item";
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
import { type GlobalFilters } from "@/lib/filters";
import { formatCount } from "@/lib/format";

/** Query parameters of GET /api/mentions this panel uses; the names are the API's. */
export type MentionsQuery = {
  brand?: string;
  category?: string;
  driver?: string;
  /** Operator whose declared leavers to show. */
  leaving?: string;
  migration_from?: string;
  migration_to?: string;
  migration_status?: string;
};

/** What the panel shows: its title, the query behind it and the opinions worth showing under each text. */
export type MentionsTarget = {
  title: string;
  query: MentionsQuery;
  /** Narrower or wider filters than the global ones, e.g. one county. */
  filters?: Partial<GlobalFilters>;
  matches?: (opinion: Opinion) => boolean;
};

const PAGE_SIZE = 10;

type State =
  | { status: "loading" | "ready"; items: Mention[]; total: number; page: number; pages: number }
  | { status: "error"; items: Mention[]; total: number; page: number; pages: number; message: string };

const INITIAL: State = { status: "loading", items: [], total: 0, page: 0, pages: 0 };

/** State of the mentions panel; requests start from event handlers, stale ones are aborted. */
export function useMentionsSheet(filters: GlobalFilters) {
  // The panel belongs to the URL it was opened on: the back button or another filter closes it.
  const url = useSearchParams().toString();
  const [opened, setOpened] = useState<{ target: MentionsTarget; url: string } | null>(null);
  const target = opened?.url === url ? opened.target : null;
  const [state, setState] = useState<State>(INITIAL);
  const controller = useRef<AbortController | null>(null);

  const load = useCallback(
    async (wanted: MentionsTarget, page: number, append: boolean) => {
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      setState((prev) =>
        append
          ? { ...prev, status: "loading" }
          : { status: "loading", items: [], total: 0, page: 0, pages: 0 }
      );
      const result = await apiGet("/api/mentions", {
        filters: { ...filters, ...wanted.filters },
        query: { ...wanted.query, page, page_size: PAGE_SIZE },
        signal: current.signal,
      });
      // A newer request (other target, closed panel) replaced this one: drop the late answer.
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
    (next: MentionsTarget) => {
      setOpened({ target: next, url });
      void load(next, 1, false);
    },
    [load, url]
  );

  const close = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    setOpened(null);
  }, []);

  const more = useCallback(() => {
    if (target) void load(target, state.page + 1, true);
  }, [target, load, state.page]);

  const retry = useCallback(() => {
    if (target) void load(target, state.items.length > 0 ? state.page + 1 : 1, state.items.length > 0);
  }, [target, load, state.items.length, state.page]);

  return { target, state, open, close, more, retry };
}

/** Side panel with the real mentions behind a figure on the screen. */
export function MentionsSheet({
  target,
  state,
  onClose,
  onMore,
  onRetry,
  returnFocusTo,
}: {
  target: MentionsTarget | null;
  state: State;
  onClose: () => void;
  onMore: () => void;
  onRetry: () => void;
  returnFocusTo: React.RefObject<HTMLElement | null>;
}) {
  // Kept while the panel slides out, so its title and quotes do not change on the way.
  const [shown, setShown] = useState(target);
  if (target !== null && target !== shown) setShown(target);

  return (
    <Sheet
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      open={target !== null}
    >
      <SheetContent
        className="data-[side=right]:sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocusTo.current?.focus();
        }}
      >
        <SheetHeader>
          <SheetTitle>{shown?.title ?? "Citate"}</SheetTitle>
          <SheetDescription>
            {state.status === "ready" || state.items.length > 0
              ? state.total > 0
                ? `${formatCount(state.total, "mențiune", "mențiuni")}, cele mai recente întâi. Se aplică filtrele globale.`
                : "Se aplică filtrele globale."
              : "Mențiunile reale din spatele acestei cifre."}
          </SheetDescription>
        </SheetHeader>
        <div
          aria-busy={state.status === "loading"}
          className="flex flex-1 flex-col gap-3 overflow-y-auto px-4 pb-4"
        >
          {state.items.length > 0 ? (
            <ul className="flex flex-col gap-3">
              {state.items.map((mention) => (
                <MentionItem key={mention.id} matches={shown?.matches} mention={mention} />
              ))}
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
