"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { cn } from "@/lib/utils";

export type UrlTab = {
  /** Value of the URL parameter; null = the default tab, which removes the parameter. */
  id: string | null;
  label: string;
  /** Colour dot in front of the label (data series only). */
  color?: string;
};

/** Tabs kept in one URL parameter, next to the global filters, so a screen can be linked and reloaded. */
export function UrlTabs({
  param,
  label,
  tabs,
  selected,
}: {
  param: string;
  label: string;
  tabs: readonly UrlTab[];
  selected: string | null;
}) {
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const href = (id: string | null) => {
    const params = new URLSearchParams(searchParams.toString());
    if (id === null) params.delete(param);
    else params.set(param, id);
    const search = params.toString().replace(/%2C/g, ",");
    return search ? `${pathname}?${search}` : pathname;
  };

  return (
    <nav aria-label={label} className="flex flex-wrap gap-1.5">
      {tabs.map((tab) => {
        const active = tab.id === selected;
        return (
          <Link
            aria-current={active ? "page" : undefined}
            className={cn(
              "inline-flex h-8 items-center gap-2 rounded-lg border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active
                ? "border-foreground/40 bg-accent font-medium"
                : "text-muted-foreground hover:bg-accent"
            )}
            href={href(tab.id)}
            key={tab.id ?? "default"}
            scroll={false}
          >
            {tab.color ? (
              <span
                aria-hidden="true"
                className="size-2.5 rounded-full"
                style={{ background: tab.color }}
              />
            ) : null}
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
