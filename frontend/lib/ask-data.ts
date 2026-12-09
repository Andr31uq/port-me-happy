import { formatCalendarDate, formatMonth } from "@/lib/format";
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

/** Column names come from generated SQL: Romanian words without diacritics or the English names of the views. */
const COLUMN_WORDS: Record<string, string> = {
  avg: "medie",
  brand: "operator",
  category: "categorie",
  churn_intent: "intenție de plecare",
  count: "număr",
  county: "județ",
  created_at: "dată",
  data: "dată",
  day: "zi",
  emotie: "emoție",
  emotion: "emoție",
  evidence: "fragment",
  judet: "județ",
  luna: "lună",
  mentions: "mențiuni",
  mentiune: "mențiune",
  mentiuni: "mențiuni",
  migration_from: "de la",
  migration_to: "la",
  month: "lună",
  n: "număr",
  numar: "număr",
  nr: "nr.",
  pct: "%",
  perioada: "perioadă",
  procent: "%",
  saptamana: "săptămână",
  service: "serviciu",
  source: "sursă",
  sursa: "sursă",
  summary: "rezumat",
  url: "link",
  week: "săptămână",
};

/** Dictionary values that the views keep in English (docs/ARHITECTURE.md §5). */
const VALUE_LABELS: Record<string, string> = {
  anger: "furie",
  frustration: "frustrare",
  disappointment: "dezamăgire",
  confusion: "confuzie",
  neutral: "neutru",
  satisfaction: "satisfacție",
  joy: "bucurie",
  none: "niciuna",
  considering: "se gândește",
  decided: "hotărât",
  done: "a plecat deja",
  declared: "declarată",
  unknown: "nespecificat",
  mobile: "mobil",
  fixed_internet: "internet fix",
  fiber: "fibră",
  tv: "TV",
  esim: "eSIM",
  app: "aplicație",
  store: "magazin",
  b2c: "persoane fizice",
  b2b: "firme",
  prepay: "cartelă",
  parent: "părinte",
  retiree: "pensionar",
};

const MENTION_ID = /^[0-9a-f]{40}$/;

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

/** The engine cuts a text cell after this many characters and ends it with "…" (analysis/ask.py, ROW_CELL_CHARS). */
const CUT_CELL_CHARS = 4000;

/** True for a text the engine cut; a comment that merely ends with "…" is shorter than the limit. */
export function isCutCell(value: unknown): boolean {
  return typeof value === "string" && value.length > CUT_CELL_CHARS && value.endsWith("…");
}

/** The sentence the engine adds at the end of the answer when it cut the result (analysis/ask.py, MSG_ROWS_CUT). */
const ROWS_CUT = /\s*Notă: rezultatul a fost limitat la primele (\d+) (?:de )?rânduri[^.]*\.\s*$/;

/** The answer without that sentence, and how many rows were kept; `cutAt` is null when nothing was cut. */
export function splitAnswer(answer: string): { text: string; cutAt: number | null } {
  const note = ROWS_CUT.exec(answer);
  if (!note) return { text: answer, cutAt: null };
  return { text: answer.slice(0, note.index), cutAt: Number(note[1]) };
}

export function columnLabel(name: string): string {
  const key = name.toLowerCase();
  const text =
    COLUMN_WORDS[key] ??
    key
      .split(/[_\s]+/)
      .map((word) => COLUMN_WORDS[word] ?? brandLabel(word))
      .join(" ")
      .trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Ids of mentions are kept for the quotes; as a table column they mean nothing to the reader. */
export function isMentionIdColumn(table: ResultTable, index: number): boolean {
  return (
    table.rows.length > 0 &&
    table.rows.every((row) => typeof row[index] === "string" && MENTION_ID.test(row[index]))
  );
}

/** The column with days, weeks, months or years; -1 when there is none. */
export function timeColumn(table: ResultTable): number {
  return (
    table.text.find((i) =>
      table.rows.every((row) => typeof row[i] === "string" && /^(19|20)\d{2}(-|$)/.test(row[i]))
    ) ?? -1
  );
}

/** The numeric column the rows are sorted by (what the question ranks); the first one when none is sorted. */
export function rankedColumn(table: ResultTable): number | undefined {
  const sorted = table.numeric.find((i) => {
    const values = table.rows.map((row) => row[i]).filter((v) => typeof v === "number");
    const steps = values.slice(1).map((v, k) => v - values[k]);
    return steps.every((step) => step <= 0) || steps.every((step) => step >= 0);
  });
  return sorted ?? table.numeric[0];
}

/** The column that says how many mentions or opinions `value` rests on; -1 when there is none. */
export function sampleColumn(table: ResultTable, value: number): number {
  return (
    table.numeric.find(
      (i) => i !== value && /^(n|nr|numar|count|total)(_|$)/i.test(table.columns[i])
    ) ?? -1
  );
}

/**
 * A result with one column per operator (`nr_orange`, `nr_digi`, ...) turned into one row per operator, so
 * that a chart shows all of them. Any other result stays as it is.
 */
export function unpivotBrands(table: ResultTable): ResultTable {
  if (table.text.length > 1) return table;
  const parts = table.numeric.flatMap((index) => {
    const words = table.columns[index].toLowerCase().split("_");
    const brand = words.find((word) => BRAND_IDS.has(word));
    return brand ? [{ index, brand, rest: words.filter((word) => word !== brand).join("_") }] : [];
  });
  const brands = new Set(parts.map((part) => part.brand));
  const sameMeasure = new Set(parts.map((part) => part.rest)).size === 1;
  if (parts.length < 2 || brands.size !== parts.length || !sameMeasure) return table;
  const measure = ["", "n", "nr"].includes(parts[0].rest) ? "numar" : parts[0].rest;
  return toTable({
    columns: [...table.text.map((i) => table.columns[i]), "operator", measure],
    rows: table.rows.flatMap((row) =>
      parts.map((part) => [...table.text.map((i) => row[i]), part.brand, row[part.index]])
    ),
  });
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
  if (/^\d{4}-(0[1-9]|1[0-2])$/.test(value)) return formatMonth(value);
  // A dictionary key becomes its label; any other text stays as it is.
  return VALUE_LABELS[value] ?? categoryLabel(value);
}
