"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import {
  EMPTY_FILTERS,
  filtersToSearch,
  parseFilters,
  type GlobalFilters,
} from "@/lib/filters";

const GLOBAL_KEYS = ["from", "to", "brands", "sources", "county"];

/** Reads the global filters from the URL and exposes setters that write back to it. */
export function useGlobalFilters() {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();

  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);

  /** Writes new global filters, keeping the page's own parameters except `page` (a new filter = first page). */
  const write = useCallback(
    (next: GlobalFilters) => {
      const own = new URLSearchParams(searchParams.toString());
      for (const key of [...GLOBAL_KEYS, "page"]) own.delete(key);
      const search = [filtersToSearch(next), own.toString()].filter(Boolean).join("&");
      router.replace(search ? `${pathname}?${search}` : pathname, {
        scroll: false,
      });
    },
    [pathname, router, searchParams]
  );

  const update = useCallback(
    (patch: Partial<GlobalFilters>) => write({ ...filters, ...patch }),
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
