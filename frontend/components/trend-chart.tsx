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

import type { components } from "@/types/api";
import { BRAND_OPTIONS } from "@/lib/filters";
import { formatInteger } from "@/lib/format";
import { brandColor } from "@/lib/labels";

type TrendPoint = components["schemas"]["TrendPoint"];

const dayFormat = new Intl.DateTimeFormat("ro-RO", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

function weekLabel(iso: string): string {
  return dayFormat.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
}

/** Weekly volume of relevant mentions per brand (one line per brand). */
export function TrendChart({ trend }: { trend: TrendPoint[] }) {
  const brands = BRAND_OPTIONS.filter((b) =>
    trend.some((p) => p.brand === b.id)
  );
  const weeks = [...new Set(trend.map((p) => p.week_start))].sort();
  const rows = weeks.map((week) => {
    const row: Record<string, string | number | null> = { week };
    for (const brand of brands) {
      const point = trend.find(
        (p) => p.week_start === week && p.brand === brand.id
      );
      row[brand.id] = point ? point.n : null;
    }
    return row;
  });

  return (
    <div
      aria-label="Evoluția săptămânală a mențiunilor pe brand"
      className="h-72 w-full"
      role="img"
    >
      <ResponsiveContainer height="100%" width="100%">
        <LineChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="#262626" vertical={false} />
          <XAxis
            dataKey="week"
            stroke="#a3a3a3"
            tick={{ fontSize: 12 }}
            tickFormatter={weekLabel}
            tickLine={false}
          />
          <YAxis
            allowDecimals={false}
            axisLine={false}
            stroke="#a3a3a3"
            tick={{ fontSize: 12 }}
            tickFormatter={(v: number) => formatInteger(v)}
            tickLine={false}
            width={40}
          />
          <Tooltip
            contentStyle={{
              background: "#141414",
              border: "1px solid #262626",
              borderRadius: 8,
              color: "#fff",
            }}
            formatter={(value, name) => [
              formatInteger(typeof value === "number" ? value : null),
              String(name),
            ]}
            labelFormatter={(label) => `Săptămâna de la ${weekLabel(String(label))}`}
          />
          <Legend />
          {brands.map((brand) => (
            <Line
              connectNulls={false}
              dataKey={brand.id}
              dot={{ r: 4, strokeWidth: 2, stroke: "#0a0a0a" }}
              key={brand.id}
              name={brand.label}
              stroke={brandColor(brand.id)}
              strokeWidth={2}
              type="monotone"
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
