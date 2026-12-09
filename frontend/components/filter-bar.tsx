"use client";

import { ChevronDownIcon, FilterXIcon } from "lucide-react";
import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  BRAND_OPTIONS,
  COUNTY_OPTIONS,
  SOURCE_OPTIONS,
  hasActiveFilters,
  type Option,
} from "@/lib/filters";
import { useGlobalFilters } from "@/lib/use-filters";

const ALL_COUNTIES = "all";
const ALL_COUNTIES_LABEL = "Toate județele";

/** How long the date may rest before it is applied, so that typing it digit by digit is one change. */
const TYPING_MS = 800;

/**
 * A date that can be typed: the browser's field keeps its own text (uncontrolled), because writing the URL
 * value back into it after every digit would wipe the half-typed date.
 */
function DateField({
  label,
  value,
  min,
  max,
  onCommit,
}: {
  label: string;
  value: string | null;
  min?: string;
  max?: string;
  onCommit: (value: string | null) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const committed = useRef(value ?? "");
  const timer = useRef<number | undefined>(undefined);

  // The URL changed elsewhere (reset, back button, link): show it, unless the user is typing here.
  useEffect(() => {
    const next = value ?? "";
    if (next === committed.current || document.activeElement === input.current) return;
    committed.current = next;
    if (input.current) input.current.value = next;
  }, [value]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const commit = () => {
    window.clearTimeout(timer.current);
    const field = input.current;
    // Half-typed ("15.1_.____") or on the way to a year ("0020"): wait.
    if (!field || field.validity.badInput) return;
    const next = field.value;
    if (next === committed.current || (next !== "" && next < "2000")) return;
    committed.current = next;
    onCommit(next || null);
  };

  return (
    <Input
      aria-label={label}
      className="h-7 w-36 px-2 text-xs scheme-dark"
      defaultValue={value ?? ""}
      max={max}
      min={min}
      onBlur={commit}
      onChange={() => {
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(commit, TYPING_MS);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
      }}
      ref={input}
      type="date"
    />
  );
}

function MultiSelect({
  label,
  allLabel,
  options,
  selected,
  onToggle,
  onClear,
}: {
  label: string;
  allLabel: string;
  options: readonly Option[];
  selected: string[];
  onToggle: (id: string, checked: boolean) => void;
  onClear: () => void;
}) {
  const summary =
    selected.length === 0
      ? allLabel
      : selected.length <= 2
        ? options
            .filter((o) => selected.includes(o.id))
            .map((o) => o.label)
            .join(", ")
        : `${selected.length} selectate`;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          aria-label={label}
          className="justify-between font-normal"
          size="sm"
          variant="outline"
        >
          <span className="text-muted-foreground">{label}:</span>
          <span>{summary}</span>
          <ChevronDownIcon className="text-muted-foreground" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-52">
        <DropdownMenuLabel>{label}</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {options.map((option) => (
          <DropdownMenuCheckboxItem
            checked={selected.includes(option.id)}
            key={option.id}
            onCheckedChange={(checked) => onToggle(option.id, checked)}
            onSelect={(event) => event.preventDefault()}
          >
            {option.label}
          </DropdownMenuCheckboxItem>
        ))}
        {selected.length > 0 ? (
          <>
            <DropdownMenuSeparator />
            <Button
              className="w-full justify-start"
              onClick={onClear}
              size="xs"
              variant="ghost"
            >
              Arată toate
            </Button>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The list with one id added or removed, in the order of the menu. */
function toggled(
  options: readonly Option[],
  selected: string[],
  id: string,
  checked: boolean
): string[] {
  return options
    .map((o) => o.id)
    .filter((other) => (other === id ? checked : selected.includes(other)));
}

/** Global filters (period, brands, sources, county). State lives in the URL. */
export function FilterBar() {
  const { filters, update, reset } = useGlobalFilters();
  const selectedCountyLabel =
    COUNTY_OPTIONS.find((county) => county.id === filters.county)?.label ??
    ALL_COUNTIES_LABEL;

  return (
    <div
      aria-label="Filtre globale"
      className="flex flex-wrap items-center gap-2"
      role="group"
    >
      <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
        De la
        <DateField
          label="Perioadă: de la"
          max={filters.to ?? undefined}
          onCommit={(from) => update({ from })}
          value={filters.from}
        />
      </label>
      <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
        până la
        <DateField
          label="Perioadă: până la"
          min={filters.from ?? undefined}
          onCommit={(to) => update({ to })}
          value={filters.to}
        />
      </label>
      <MultiSelect
        allLabel="toate"
        label="Branduri"
        onClear={() => update({ brands: [] })}
        onToggle={(id, checked) =>
          update((now) => ({ brands: toggled(BRAND_OPTIONS, now.brands, id, checked) }))
        }
        options={BRAND_OPTIONS}
        selected={filters.brands}
      />
      <MultiSelect
        allLabel="toate"
        label="Surse"
        onClear={() => update({ sources: [] })}
        onToggle={(id, checked) =>
          update((now) => ({ sources: toggled(SOURCE_OPTIONS, now.sources, id, checked) }))
        }
        options={SOURCE_OPTIONS}
        selected={filters.sources}
      />
      <Select
        onValueChange={(value) =>
          update({ county: value === ALL_COUNTIES ? null : value })
        }
        value={filters.county ?? ALL_COUNTIES}
      >
        <SelectTrigger aria-label="Județ" size="sm">
          <span className="text-muted-foreground">Județ:</span>
          {/* Explicit children: Radix only knows item labels after the list mounts, so SSR rendered an empty value. */}
          <SelectValue>{selectedCountyLabel}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL_COUNTIES}>{ALL_COUNTIES_LABEL}</SelectItem>
          {COUNTY_OPTIONS.map((county) => (
            <SelectItem key={county.id} value={county.id}>
              {county.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {hasActiveFilters(filters) ? (
        <Button onClick={reset} size="sm" variant="ghost">
          <FilterXIcon />
          Resetează
        </Button>
      ) : null}
    </div>
  );
}
