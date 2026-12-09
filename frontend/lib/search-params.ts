import { parseFilters, type GlobalFilters } from "@/lib/filters";

export type PageSearchParams = Promise<
  Record<string, string | string[] | undefined>
>;

/** Reads the global filters from a page's `searchParams` prop (server components). */
export async function filtersFromPage(
  searchParams: PageSearchParams
): Promise<GlobalFilters> {
  const raw = await searchParams;
  return parseFilters({
    get: (name) => {
      const value = raw[name];
      return Array.isArray(value) ? (value[0] ?? null) : (value ?? null);
    },
  });
}

/** One page-level parameter (not a global filter); repeated values keep the first. */
export async function pageParam(
  searchParams: PageSearchParams,
  name: string
): Promise<string | null> {
  const value = (await searchParams)[name];
  return (Array.isArray(value) ? value[0] : value) ?? null;
}
