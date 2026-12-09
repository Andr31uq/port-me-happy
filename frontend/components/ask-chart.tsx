"use client";

import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ClampedText, SourceLink } from "@/components/mention-item";
import type { CountyShape } from "@/components/viz/county-shapes";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  cellText,
  columnLabel,
  countyColumn,
  isBrand,
  isCutCell,
  isMentionIdColumn,
  rankedColumn,
  sampleColumn,
  timeColumn,
  type Answer,
  type ResultTable,
} from "@/lib/ask-data";
import { formatCount } from "@/lib/format";
import { seriesColor } from "@/lib/labels";
import { cn } from "@/lib/utils";

const NEG = "#be123c";
const POS = "#0f766e";
const MID = "#262626";
const NEUTRAL = "#a3a3a3";
// Lines that are not operators; more than these and the table is easier to read than the chart.
const HUES = ["#b08900", "#8e7cf0", "#1a9e8f"] as const;
const MAX_BARS = 15;
const MAX_TABLE_ROWS = 50;
/** Points on one line above which the dots shrink. */
const MAX_DOTS = 30;
const MAX_LABEL_CHARS = 60;
/** Texts longer than this fold in the table, so one comment does not fill the screen. */
const MAX_CELL_CHARS = 300;

const num = (value: unknown): number | null => (typeof value === "number" ? value : null);

type Plan =
  | { kind: "table" }
  | { kind: "bar"; value: number }
  | { kind: "line"; x: number; series: number | null; value: number }
  | { kind: "map"; county: number; value: number };

/** The chart the model asked for, when the result really has the columns it needs; otherwise the next best. */
export function planChart(chart: Answer["chart"], table: ResultTable): Plan {
  const value = rankedColumn(table);
  const labels = table.text.length;
  // Comments, links and the like are read in a table, not on an axis.
  const wordy = table.rows.some((row) =>
    table.text.some((i) => typeof row[i] === "string" && row[i].length > MAX_LABEL_CHARS)
  );
  if (
    chart === "table" ||
    value === undefined ||
    labels === 0 ||
    labels > 2 ||
    wordy ||
    table.rows.length < 2
  ) {
    return { kind: "table" };
  }
  if (chart === "map") {
    const county = countyColumn(table);
    if (county >= 0 && labels === 1) return { kind: "map", county, value };
  }
  if (chart === "line") {
    const x = timeColumn(table);
    const series = table.text.find((i) => i !== x);
    const names = series === undefined ? [] : [...new Set(table.rows.map((r) => r[series]))];
    if (x >= 0 && (names.every(isBrand) || names.length <= HUES.length)) {
      return { kind: "line", x, series: series ?? null, value: table.numeric[0] };
    }
  }
  return { kind: "bar", value };
}

/** Colour of a row: its operator, when the row speaks about exactly one. */
function rowColor(table: ResultTable, row: unknown[], value: number): string {
  const brands = table.text.map((i) => row[i]).filter(isBrand);
  if (brands.length === 1) return seriesColor(brands[0]);
  return value < 0 ? NEG : NEUTRAL;
}

function Bars({ table, value }: { table: ResultTable; value: number }) {
  const rows = table.rows.slice(0, MAX_BARS);
  const sample = sampleColumn(table, value);
  // The axis always contains 0; with values on both sides, negative bars grow to the left of it.
  const low = Math.min(0, ...rows.map((row) => num(row[value]) ?? 0));
  const high = Math.max(0, ...rows.map((row) => num(row[value]) ?? 0));
  const percent = (part: number) => `${(part / (high - low || 1)) * 100}%`;
  return (
    <figure>
      <figcaption className="mb-2 text-xs text-muted-foreground">
        {columnLabel(table.columns[value])}
        {table.rows.length > MAX_BARS ? ` · primele ${MAX_BARS} din ${table.rows.length}` : ""}
      </figcaption>
      <ul className="flex flex-col gap-2">
        {rows.map((row, index) => {
          const n = num(row[value]);
          return (
            <li
              className="grid grid-cols-[minmax(8rem,16rem)_1fr_4rem] items-center gap-3 text-sm"
              key={index}
            >
              <span className="line-clamp-2 break-words" title={rowName(table, row)}>
                {rowName(table, row)}
                {sample >= 0 ? (
                  <span className="text-muted-foreground"> · n={cellText("", row[sample])}</span>
                ) : null}
              </span>
              <span aria-hidden="true" className="relative h-3">
                <span
                  className={cn("absolute h-3", (n ?? 0) < 0 ? "rounded-l-sm" : "rounded-r-sm")}
                  style={{
                    background: rowColor(table, row, n ?? 0),
                    left: percent(Math.min(n ?? 0, 0) - low),
                    width: percent(Math.abs(n ?? 0)),
                  }}
                />
                {low < 0 ? (
                  <span
                    className="absolute -top-1 -bottom-1 w-px bg-neutral-500"
                    style={{ left: percent(-low) }}
                  />
                ) : null}
              </span>
              <span className="text-right tabular-nums">
                {cellText(table.columns[value], row[value])}
              </span>
            </li>
          );
        })}
      </ul>
    </figure>
  );
}

function rowName(table: ResultTable, row: unknown[]): string {
  return table.text.map((i) => cellText(table.columns[i], row[i])).join(" · ");
}

function Lines({
  table,
  x,
  series,
  value,
}: {
  table: ResultTable;
  x: number;
  series: number | null;
  value: number;
}) {
  const names =
    series === null ? [""] : [...new Set(table.rows.map((row) => String(row[series] ?? "")))];
  const points = new Map<string, Record<string, string | number | null>>();
  for (const row of table.rows) {
    const at = String(row[x] ?? "");
    const point = points.get(at) ?? { at };
    point[`s${names.indexOf(series === null ? "" : String(row[series] ?? ""))}`] = num(row[value]);
    points.set(at, point);
  }
  const data = [...points.values()].sort((a, b) => String(a.at).localeCompare(String(b.at)));
  const label = (raw: unknown) => cellText(table.columns[x], raw);
  return (
    <figure>
      <figcaption className="mb-2 text-xs text-muted-foreground">
        {columnLabel(table.columns[value])}
      </figcaption>
      <div className="h-64 w-full">
        <ResponsiveContainer height="100%" initialDimension={{ width: 1, height: 1 }} width="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="#262626" vertical={false} />
            <XAxis
              dataKey="at"
              stroke="#a3a3a3"
              tick={{ fontSize: 12 }}
              tickFormatter={label}
              tickLine={false}
            />
            <YAxis axisLine={false} stroke="#a3a3a3" tick={{ fontSize: 12 }} tickLine={false} width={44} />
            <Tooltip
              contentStyle={{
                background: "#141414",
                border: "1px solid #262626",
                borderRadius: 8,
                color: "#fff",
              }}
              formatter={(v, name) => [cellText("", v), String(name)]}
              labelFormatter={label}
            />
            {names.length > 1 ? <Legend /> : null}
            {names.map((name, index) => {
              const color = isBrand(name)
                ? seriesColor(name)
                : names.length === 1
                  ? NEUTRAL
                  : HUES[index];
              return (
                <Line
                  connectNulls={false}
                  dataKey={`s${index}`}
                  // Over many weeks full dots would hide the lines; small ones still show a lone week.
                  dot={
                    data.length > MAX_DOTS
                      ? { r: 1.5, fill: color, strokeWidth: 0 }
                      : { r: 4, fill: color, strokeWidth: 2, stroke: "#0a0a0a" }
                  }
                  isAnimationActive={false}
                  key={name}
                  name={
                    series === null
                      ? columnLabel(table.columns[value])
                      : cellText(table.columns[series], name)
                  }
                  stroke={color}
                  strokeWidth={2}
                  type="monotone"
                />
              );
            })}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

function CountyResult({
  table,
  county,
  value,
  shapes,
  viewBox,
}: {
  table: ResultTable;
  county: number;
  value: number;
  shapes: CountyShape[];
  viewBox: string;
}) {
  const values = new Map(table.rows.map((row) => [row[county], num(row[value])]));
  const max = Math.max(...[...values.values()].map((v) => Math.abs(v ?? 0))) || 1;
  const signed = [...values.values()].some((v) => v !== null && v < 0);
  const high = cellText("", max);
  // A count of negative opinions must not look like good news.
  const up = /negativ/i.test(table.columns[value]) ? NEG : POS;
  return (
    <figure>
      <figcaption className="mb-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {columnLabel(table.columns[value])}
        <span>{signed ? `-${high}` : "0"}</span>
        <span
          aria-hidden="true"
          className="h-3 w-28 rounded-sm"
          style={{
            background: `linear-gradient(to right, ${signed ? `${NEG}, ` : ""}${MID}, ${up})`,
          }}
        />
        <span>{signed ? `+${high}` : high}</span>
        <span>Negru: fără date.</span>
      </figcaption>
      <svg
        aria-label={`Harta județelor: ${columnLabel(table.columns[value])}`}
        className="h-auto max-h-96 w-full"
        role="img"
        viewBox={viewBox}
      >
        {shapes.map((shape) => {
          const v = values.get(shape.code) ?? null;
          return (
            <path
              d={shape.d}
              fill={
                v === null
                  ? "#0f0f0f"
                  : `color-mix(in oklab, ${MID}, ${v < 0 ? NEG : up} ${Math.round((Math.abs(v) / max) * 100)}%)`
              }
              key={shape.code}
              stroke="#3f3f3f"
              strokeWidth={0.8}
            >
              <title>{`${shape.name}: ${cellText("", v)}`}</title>
            </path>
          );
        })}
      </svg>
    </figure>
  );
}

function isLink(value: unknown): value is string {
  return typeof value === "string" && /^https?:\/\//.test(value);
}

/** One value of the table. Long texts fold to a few lines; a text the engine cut says so. */
function Cell({ column, value }: { column: string; value: unknown }) {
  if (isLink(value)) return <SourceLink url={value} />;
  const text = cellText(column, value);
  if (text.length <= MAX_CELL_CHARS) return text;
  return (
    <div className="flex min-w-64 flex-col gap-1">
      <ClampedText text={text} />
      {isCutCell(value) ? (
        <p className="text-xs text-muted-foreground">
          Text tăiat: aici e doar începutul, primele 4.000 de caractere.
        </p>
      ) : null}
    </div>
  );
}

export function ResultRows({ table }: { table: ResultTable }) {
  const { columns, numeric } = table;
  const shown = columns.map((_, i) => i).filter((i) => !isMentionIdColumn(table, i));
  const rows = table.rows.slice(0, MAX_TABLE_ROWS);
  return (
    <>
      <Table>
        <TableHeader>
          <TableRow>
            {shown.map((i) => (
              <TableHead className={cn(numeric.includes(i) && "text-right")} key={i}>
                {columnLabel(columns[i])}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row, r) => (
            <TableRow key={r}>
              {shown.map((i) => (
                <TableCell
                  className={cn(
                    "align-top",
                    numeric.includes(i)
                      ? "text-right tabular-nums"
                      : "max-w-md break-words whitespace-normal"
                  )}
                  key={i}
                >
                  <Cell column={columns[i]} value={row[i]} />
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {table.rows.length > MAX_TABLE_ROWS ? (
        <p className="mt-2 text-xs text-muted-foreground">
          Primele {MAX_TABLE_ROWS} din {formatCount(table.rows.length, "rând", "rânduri")}.
        </p>
      ) : null}
    </>
  );
}

/** The chart of one answer; null when the table says it better. */
export function AskChart({
  plan,
  table,
  shapes,
  viewBox,
}: {
  plan: Plan;
  table: ResultTable;
  shapes: CountyShape[];
  viewBox: string;
}) {
  switch (plan.kind) {
    case "bar":
      return <Bars table={table} value={plan.value} />;
    case "line":
      return <Lines series={plan.series} table={table} value={plan.value} x={plan.x} />;
    case "map":
      return (
        <CountyResult
          county={plan.county}
          shapes={shapes}
          table={table}
          value={plan.value}
          viewBox={viewBox}
        />
      );
    default:
      return null;
  }
}
