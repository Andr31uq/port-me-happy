"use client";

import { ChevronDownIcon, FilterXIcon } from "lucide-react";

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

function MultiSelect({
  label,
  allLabel,
  options,
  selected,
  onChange,
}: {
  label: string;
  allLabel: string;
  options: readonly Option[];
  selected: string[];
  onChange: (next: string[]) => void;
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
            onCheckedChange={(checked) =>
              onChange(
                options
                  .map((o) => o.id)
                  .filter((id) =>
                    id === option.id ? checked : selected.includes(id)
                  )
              )
            }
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
              onClick={() => onChange([])}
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
        <Input
          aria-label="Perioadă: de la"
          className="h-7 w-36 px-2 text-xs scheme-dark"
          max={filters.to ?? undefined}
          onChange={(event) => update({ from: event.target.value || null })}
          type="date"
          value={filters.from ?? ""}
        />
      </label>
      <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
        până la
        <Input
          aria-label="Perioadă: până la"
          className="h-7 w-36 px-2 text-xs scheme-dark"
          min={filters.from ?? undefined}
          onChange={(event) => update({ to: event.target.value || null })}
          type="date"
          value={filters.to ?? ""}
        />
      </label>
      <MultiSelect
        allLabel="toate"
        label="Branduri"
        onChange={(brands) => update({ brands })}
        options={BRAND_OPTIONS}
        selected={filters.brands}
      />
      <MultiSelect
        allLabel="toate"
        label="Surse"
        onChange={(sources) => update({ sources })}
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
