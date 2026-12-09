"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import {
  filtersToSearch,
  parseFilters,
  type GlobalFilters,
} from "@/lib/filters";

/** Reads the global filters from the URL and exposes setters that write back to it. */
export function useGlobalFilters() {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();

  const filters = useMemo(() => parseFilters(searchParams), [searchParams]);

  const update = useCallback(
    (patch: Partial<GlobalFilters>) => {
      const search = filtersToSearch({ ...filters, ...patch });
      router.replace(search ? `${pathname}?${search}` : pathname, {
        scroll: false,
      });
    },
    [filters, pathname, router]
  );

  const reset = useCallback(() => {
    router.replace(pathname, { scroll: false });
  }, [pathname, router]);

  /** Query string (with leading "?" or empty) to append to internal links. */
  const search = useMemo(() => {
    const value = filtersToSearch(filters);
    return value ? `?${value}` : "";
  }, [filters]);

  return { filters, update, reset, search };
}
