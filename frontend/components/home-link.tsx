"use client";

import Link from "next/link";

import { useGlobalFilters } from "@/lib/use-filters";

/** Link to the first screen that keeps the global filters, like the rest of the menu. */
export function HomeLink(props: Omit<React.ComponentProps<typeof Link>, "href">) {
  const { search } = useGlobalFilters();
  return <Link {...props} href={`/${search}`} />;
}
