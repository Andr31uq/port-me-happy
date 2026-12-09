import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { components } from "@/types/api";
import { formatInteger, formatPercent, isSmallSample } from "@/lib/format";
import { brandColor } from "@/lib/labels";
import { cn } from "@/lib/utils";

type BrandKpi = components["schemas"]["BrandKpi"];

const dateFormat = new Intl.DateTimeFormat("ro-RO", {
  dateStyle: "medium",
  timeZone: "UTC",
});

function formatSentiment(value: number | null): string {
  if (value === null) return "n/a";
  const text = new Intl.NumberFormat("ro-RO", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    signDisplay: "exceptZero",
  }).format(value);
  return text;
}

function Metric({
  label,
  value,
  note,
  dim,
}: {
  label: string;
  value: string;
  note?: ReactNode;
  dim: boolean;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd
        className={cn(
          "text-xl font-semibold tabular-nums",
          (dim || value === "n/a") && "text-muted-foreground"
        )}
      >
        {value}
      </dd>
      {note ? <dd className="text-xs text-muted-foreground">{note}</dd> : null}
    </div>
  );
}

function BrandBlock({
  kpi,
  relevantTotal,
}: {
  kpi: BrandKpi;
  relevantTotal: number;
}) {
  const small = isSmallSample(kpi.n);
  return (
    <section aria-label={kpi.label} className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full"
          style={{ background: brandColor(kpi.brand) }}
        />
        <h3 className="text-sm font-medium">{kpi.label}</h3>
        {small ? (
          <Badge title="Mai puțin de 10 mențiuni: valorile sunt orientative" variant="outline">
            {kpi.n === 0 ? "fără date" : "eșantion mic"}
          </Badge>
        ) : null}
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
        <Metric
          dim={small}
          label="Volum"
          note="mențiuni relevante"
          value={formatInteger(kpi.n)}
        />
        <Metric
          dim={small}
          label="Sentiment mediu"
          note={`n = ${formatInteger(kpi.opinions_n)} opinii`}
          value={formatSentiment(kpi.avg_sentiment)}
        />
        <Metric
          dim={small}
          label="% churn"
          note={`${formatInteger(kpi.churn_n)} din ${formatInteger(kpi.n)}`}
          value={formatPercent(kpi.churn_pct)}
        />
        <Metric
          dim={small}
          label="Share of voice"
          note={`${formatInteger(kpi.n)} din ${formatInteger(relevantTotal)}`}
          value={formatPercent(kpi.share_of_voice_pct)}
        />
        <Metric
          dim={small}
          label="Zgomot / 1M clienți"
          note={
            kpi.customers_m !== null && kpi.customers_as_of
              ? `${new Intl.NumberFormat("ro-RO").format(kpi.customers_m)} mil. clienți, la ${dateFormat.format(new Date(kpi.customers_as_of))}`
              : "Fără număr de clienți pentru acest brand (inclus în Orange)"
          }
          value={
            kpi.noise_per_million === null
              ? "n/a"
              : new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 1 }).format(
                  kpi.noise_per_million
                )
          }
        />
      </dl>
    </section>
  );
}

/** One card per parent brand; YOXO sits under Orange. */
export function KpiCards({
  kpis,
  relevantTotal,
}: {
  kpis: BrandKpi[];
  relevantTotal: number;
}) {
  const parents = [...new Set(kpis.map((k) => k.parent))];
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      {parents.map((parent) => {
        const members = kpis.filter((k) => k.parent === parent);
        return (
          <Card key={parent}>
            <CardHeader>
              <CardTitle className="sr-only">
                {members[0]?.label ?? parent}
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-6">
              {members.map((kpi) => (
                <BrandBlock key={kpi.brand} kpi={kpi} relevantTotal={relevantTotal} />
              ))}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
