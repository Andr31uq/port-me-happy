"use client";

import { SearchIcon, XIcon } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, useTransition } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { CATEGORY_LABELS, DRIVER_LABELS } from "@/lib/labels";

const ALL = "all";

/** Explorer filters on top of the global ones: text search, category, driver. State lives in the URL. */
export function ExplorerControls({
  q,
  category,
  driver,
}: {
  q: string;
  category: string | null;
  driver: string | null;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [text, setText] = useState(q);
  // A new search in the URL (a link, the back button) also changes the text box.
  const [seen, setSeen] = useState(q);
  if (q !== seen) {
    setSeen(q);
    setText(q);
  }
  const [pending, startTransition] = useTransition();

  const set = (patch: Record<string, string | null>) => {
    const params = new URLSearchParams(searchParams.toString());
    params.delete("page"); // another filter starts again from the first page
    for (const [key, value] of Object.entries(patch)) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    const search = params.toString().replace(/%2C/g, ",");
    startTransition(() => {
      router.replace(search ? `${pathname}?${search}` : pathname, { scroll: false });
    });
  };

  const categoryText = CATEGORY_LABELS.find(([key]) => key === category)?.[1] ?? "Toate categoriile";
  const driverText = driver ?? "Orice driver";

  return (
    <div aria-busy={pending} className="flex flex-wrap items-center gap-2" role="search">
      <form
        className="flex items-center gap-1"
        onSubmit={(event) => {
          event.preventDefault();
          set({ q: text.trim() || null });
        }}
      >
        <Input
          aria-label="Caută în text"
          className="h-8 w-64"
          onChange={(event) => setText(event.target.value)}
          placeholder="Caută în text, fără diacritice"
          type="search"
          value={text}
        />
        <Button aria-label="Caută" size="icon" type="submit" variant="outline">
          <SearchIcon />
        </Button>
      </form>
      <Select
        onValueChange={(value) => set({ category: value === ALL ? null : value })}
        value={category ?? ALL}
      >
        <SelectTrigger aria-label="Categorie">
          <SelectValue>{categoryText}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>Toate categoriile</SelectItem>
          {CATEGORY_LABELS.map(([key, label]) => (
            <SelectItem key={key} value={key}>
              {label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Select
        onValueChange={(value) => set({ driver: value === ALL ? null : value })}
        value={driver ?? ALL}
      >
        <SelectTrigger aria-label="Driver">
          <SelectValue>{driverText}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL}>Orice driver</SelectItem>
          {DRIVER_LABELS.map(([key, label]) => (
            <SelectItem key={key} value={key}>
              {key} · {label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {q || category || driver ? (
        <Button
          onClick={() => {
            setText("");
            set({ q: null, category: null, driver: null });
          }}
          size="sm"
          variant="ghost"
        >
          <XIcon />
          Șterge
        </Button>
      ) : null}
    </div>
  );
}
