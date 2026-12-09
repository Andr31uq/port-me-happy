"use client";

import { CheckIcon, PlusIcon, SearchIcon } from "lucide-react";
import { Popover } from "radix-ui";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { COMPARE_MAX, COUNTY_OPTIONS } from "@/lib/filters";
import { formatCount } from "@/lib/format";
import { cn } from "@/lib/utils";

const BY_NAME = [...COUNTY_OPTIONS].sort((a, b) => a.label.localeCompare(b.label, "ro"));

/** Lower case, without diacritics: "iasi" finds "Iași". */
function plain(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

/** Searchable list of counties; a click adds one to the comparison or takes it out. */
export function CountyPicker({
  picked,
  mentions,
  onToggle,
}: {
  picked: string[];
  /** Mentions per county code, as on the map; null = not known, so nothing is shown. */
  mentions: ReadonlyMap<string, number> | null;
  onToggle: (county: string) => void;
}) {
  const [query, setQuery] = useState("");
  const wanted = plain(query.trim());
  const found = BY_NAME.filter((c) => plain(c.label).includes(wanted) || plain(c.id) === wanted);
  const full = picked.length >= COMPARE_MAX;
  const blocked = (id: string) => full && !picked.includes(id);

  return (
    <Popover.Root
      onOpenChange={(open) => {
        if (!open) setQuery("");
      }}
    >
      <Popover.Trigger asChild>
        <Button size="sm" variant="outline">
          <PlusIcon />
          Alege județe
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          aria-label="Alege județele de comparat"
          className="z-40 w-72 rounded-lg bg-popover p-2 text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 outline-none"
          collisionPadding={8}
          sideOffset={4}
        >
          <form
            className="relative"
            onSubmit={(event) => {
              event.preventDefault();
              const first = found.find((c) => !blocked(c.id));
              if (!wanted || !first) return;
              onToggle(first.id);
              setQuery("");
            }}
          >
            <SearchIcon
              aria-hidden="true"
              className="pointer-events-none absolute top-2 left-2.5 size-4 text-muted-foreground"
            />
            <Input
              aria-label="Caută un județ"
              className="pl-8"
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Caută un județ"
              value={query}
            />
          </form>
          <ul aria-label="Județe" className="mt-2 max-h-64 overflow-y-auto">
            {found.map((county) => {
              const chosen = picked.includes(county.id);
              const n = mentions?.get(county.id) ?? 0;
              return (
                <li key={county.id}>
                  <button
                    aria-pressed={chosen}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset disabled:cursor-not-allowed disabled:opacity-50",
                      chosen && "font-medium"
                    )}
                    disabled={blocked(county.id)}
                    onClick={() => onToggle(county.id)}
                    type="button"
                  >
                    <CheckIcon
                      aria-hidden="true"
                      className={cn("size-4 shrink-0", !chosen && "invisible")}
                    />
                    <span className="flex-1">{county.label}</span>
                    {mentions ? (
                      <span className="text-xs font-normal text-muted-foreground tabular-nums">
                        {n > 0 ? formatCount(n, "mențiune", "mențiuni") : "fără date"}
                      </span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
          <p aria-live="polite" className="px-2 pt-2 text-xs text-muted-foreground">
            {found.length === 0
              ? "Niciun județ cu acest nume."
              : full
                ? `Ai ales ${COMPARE_MAX} județe, maximul.`
                : "Enter: primul județ din listă."}
          </p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
