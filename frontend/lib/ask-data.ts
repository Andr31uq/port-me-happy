import { formatCalendarDate } from "@/lib/format";
import { brandLabel, categoryLabel, countyLabel, driverLabel, sourceLabel } from "@/lib/labels";
import { BRAND_OPTIONS, COUNTY_OPTIONS } from "@/lib/filters";
import type { components } from "@/types/api";

export type Answer = components["schemas"]["AskResponse"];

/** The result table of one question: the columns are whatever the generated SQL selected. */
export type ResultTable = {
  columns: string[];
  rows: unknown[][];
  /** Indexes of the columns that hold only numbers (and nulls). */
  numeric: number[];
  /** Indexes of the other columns. */
  text: number[];
};

const numberFormat = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 2 });

const COLUMN_LABELS: Record<string, string> = {
  avg_sentiment: "Sentiment mediu",
  brand: "Operator",
  category: "Categorie",
  churn_intent: "Intenție de plecare",
  count: "Număr",
  county: "Județ",
  created_at: "Dată",
  day: "Zi",
  driver: "Driver",
  emotion: "Emoție",
  evidence: "Citat",
  mention_id: "Mențiune",
  mentions: "Mențiuni",
  migration_from: "De la",
  migration_to: "La",
  month: "Lună",
  n: "Număr",
  opinions: "Opinii",
  pct: "Procent",
  sentiment: "Sentiment",
  service: "Serviciu",
  source: "Sursă",
  summary: "Rezumat",
  text: "Text",
  total: "Total",
  url: "Link",
  week: "Săptămână",
};

const BRAND_IDS = new Set<string>([...BRAND_OPTIONS.map((b) => b.id), "telekom"]);
const COUNTY_IDS = new Set(COUNTY_OPTIONS.map((c) => c.id));

export function toTable({ columns, rows }: Pick<Answer, "columns" | "rows">): ResultTable {
  const indexes = columns.map((_, index) => index);
  const numeric = indexes.filter(
    (i) =>
      rows.some((row) => typeof row[i] === "number") &&
      rows.every((row) => row[i] === null || typeof row[i] === "number")
  );
  return { columns, rows, numeric, text: indexes.filter((i) => !numeric.includes(i)) };
}

export function columnLabel(name: string): string {
  const known = COLUMN_LABELS[name.toLowerCase()];
  if (known) return known;
  const spaced = name.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function isBrand(value: unknown): value is string {
  return typeof value === "string" && BRAND_IDS.has(value);
}

/** The column whose values are all county codes; -1 when there is none. */
export function countyColumn(table: ResultTable): number {
  return (
    table.text.find(
      (i) =>
        table.rows.some((row) => row[i] !== null) &&
        table.rows.every(
          (row) => row[i] === null || (typeof row[i] === "string" && COUNTY_IDS.has(row[i]))
        )
    ) ?? -1
  );
}

/** One value as Romanian text: ids become their labels, numbers get Romanian separators. */
export function cellText(column: string, value: unknown): string {
  if (value === null || value === undefined) return "n/a";
  if (typeof value === "number") return numberFormat.format(value);
  if (typeof value !== "string") return String(value);
  const name = column.toLowerCase();
  if (isBrand(value) || /brand|operator|migration_(from|to)/.test(name)) return brandLabel(value);
  if (/county|jude/.test(name)) return countyLabel(value);
  if (/source|sursa/.test(name)) return sourceLabel(value);
  if (/driver/.test(name) && /^[A-Z]+$/.test(value)) return `${value} · ${driverLabel(value)}`;
  if (/^\d{4}-\d{2}-\d{2}(T|$)/.test(value)) return formatCalendarDate(value);
  return categoryLabel(value); // a category key becomes its label; any other text stays as it is
}
