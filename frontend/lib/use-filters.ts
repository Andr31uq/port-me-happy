"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo } from "react";

import {
  EMPTY_FILTERS,
  filtersToSearch,
  parseFilters,
  type GlobalFilters,
} from "@/lib/filters";

const GLOBAL_KEYS = ["from", "to", "brands", "sources", "county"];

/** Filters already sent to the router but not in the URL yet, so two quick clicks add up instead of the last one winning. */
const pending: { filters: GlobalFilters | null } = { filters: null };

/** Reads the global filters from the URL and exposes setters that write back to it. */
export function useGlobalFilters() {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();

  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);

  // The URL moved: what was pending is either in it or no longer wanted.
  useEffect(() => {
    pending.filters = null;
  }, [pathname, searchParams]);

  /** Writes new global filters, keeping the page's own parameters except `page` (a new filter = first page). */
  const write = useCallback(
    (next: GlobalFilters) => {
      pending.filters = next;
      const own = new URLSearchParams(searchParams.toString());
      for (const key of [...GLOBAL_KEYS, "page"]) own.delete(key);
      const kept = own.toString().replace(/%2C/g, ","); // readable commas, as in the filters
      const search = [filtersToSearch(next), kept].filter(Boolean).join("&");
      router.replace(search ? `${pathname}?${search}` : pathname, {
        scroll: false,
      });
    },
    [pathname, router, searchParams]
  );

  /** The patch may depend on the filters in force, e.g. to add one brand to the list. */
  const update = useCallback(
    (patch: Partial<GlobalFilters> | ((current: GlobalFilters) => Partial<GlobalFilters>)) => {
      const current = pending.filters ?? filters;
      write({ ...current, ...(typeof patch === "function" ? patch(current) : patch) });
    },
    [filters, write]
  );

  const reset = useCallback(() => write(EMPTY_FILTERS), [write]);

  /** Query string (with leading "?" or empty) to append to internal links. */
  const search = useMemo(() => {
    const value = filtersToSearch(filters);
    return value ? `?${value}` : "";
  }, [filters]);

  return { filters, update, reset, search };
}
