import type { Metadata } from "next";

import { EmptyState, ErrorNotice, ScreenPage } from "@/components/screen";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { apiGet } from "@/lib/api";
import {
  formatCount,
  formatDateTime,
  formatInteger,
  formatPercent,
  formatUsd,
} from "@/lib/format";
import { sourceLabel } from "@/lib/labels";
import type { components } from "@/types/api";

export const metadata: Metadata = { title: "Calitatea datelor" };

type Quality = components["schemas"]["Quality"];
type Gold = components["schemas"]["GoldReport"];
type Budget = components["schemas"]["Budget"];

const SKIP_LABELS: Record<string, string> = {
  too_short: "prea scurte",
  not_romanian: "nu sunt în română",
  no_brand: "fără operator",
  duplicate: "duplicate",
};

const PURPOSE_LABELS: Record<string, string> = {
  extract: "Extracție",
  eval: "Evaluare pe gold set",
  chat: "Întreabă datele",
  alert_summary: "Rezumate de alerte",
};

const FIELD_LABELS: Record<string, string> = {
  is_relevant: "Relevanță",
  brand: "Brand",
  category: "Categorie",
  sentiment: "Sentiment",
  driver: "Driver",
  migration: "Migrare",
};

const STATUS_LABELS: Record<string, string> = {
  running: "în curs",
  done: "terminată",
  failed: "eșuată",
};

function Figure({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
      {note ? <dd className="text-xs text-muted-foreground">{note}</dd> : null}
    </div>
  );
}

function BudgetMeter({ label, budget }: { label: string; budget: Budget }) {
  const share = budget.limit_usd > 0 ? Math.min(1, budget.spent_usd / budget.limit_usd) : 0;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span>{label}</span>
        <span className="tabular-nums">
          {formatUsd(budget.spent_usd)}{" "}
          <span className="text-muted-foreground">din {formatUsd(budget.limit_usd)}</span>
        </span>
      </div>
      <div aria-hidden="true" className="h-2 rounded-full bg-neutral-800">
        <div className="h-2 rounded-full bg-neutral-300" style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  );
}

function SourcesCard({ data }: { data: Quality }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Volum per sursă</h2>
        </CardTitle>
        <CardDescription>
          Candidate = au un operator în text și sunt în română. Relevante = confirmate la analiză.
          {data.skipped.length > 0
            ? ` Sărite la pre-filtru: ${data.skipped
                .map((s) => `${formatInteger(s.n)} ${SKIP_LABELS[s.reason] ?? s.reason}`)
                .join(", ")}.`
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Sursă</TableHead>
              <TableHead className="text-right">Colectate</TableHead>
              <TableHead className="text-right">Candidate</TableHead>
              <TableHead className="text-right">Analizate</TableHead>
              <TableHead className="text-right">Relevante</TableHead>
              <TableHead className="text-right">În așteptare</TableHead>
              <TableHead className="text-right">Eșuate</TableHead>
              <TableHead>Cea mai nouă</TableHead>
              <TableHead className="text-right">Rulări</TableHead>
              <TableHead className="text-right">Cost colectare</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.sources.map((s) => (
              <TableRow key={s.source}>
                <TableCell>{sourceLabel(s.source)}</TableCell>
                {[s.collected, s.candidates, s.analyzed, s.relevant, s.pending, s.failed].map(
                  (value, index) => (
                    <TableCell className="text-right tabular-nums" key={index}>
                      {formatInteger(value)}
                    </TableCell>
                  )
                )}
                <TableCell className="text-muted-foreground">
                  {s.newest_mention_at ? formatDateTime(s.newest_mention_at) : "n/a"}
                </TableCell>
                <TableCell className="text-right tabular-nums">{formatInteger(s.runs)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatUsd(s.collect_cost_usd)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function CostCard({ data }: { data: Quality }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Cost Claude</h2>
        </CardTitle>
        <CardDescription>Fiecare apel e înregistrat, cu tokenii raportați de API.</CardDescription>
      </CardHeader>
      <CardContent className="grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="flex flex-col gap-4">
          <dl className="grid grid-cols-2 gap-4">
            <Figure label="Total cheltuit" value={formatUsd(data.llm_total_usd)} />
            <Figure
              label="Cost la 1.000 de mențiuni"
              note="doar extracția, cu reîncercări"
              value={formatUsd(data.extract_cost_per_1000_usd)}
            />
          </dl>
          <div className="flex flex-col gap-3">
            <BudgetMeter budget={data.budgets.analysis} label="Buget analiză" />
            <BudgetMeter budget={data.budgets.chat} label="Buget chat și alerte" />
            <BudgetMeter budget={data.budgets.apify} label="Buget colectare (Apify)" />
          </div>
        </div>
        {data.llm.length === 0 ? (
          <p className="text-sm text-muted-foreground" role="status">
            Niciun apel înregistrat încă.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Scop</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Apeluri</TableHead>
                <TableHead className="text-right">Tokeni in / out</TableHead>
                <TableHead className="text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.llm.map((u) => (
                <TableRow key={`${u.model}-${u.purpose}`}>
                  <TableCell>{PURPOSE_LABELS[u.purpose] ?? u.purpose}</TableCell>
                  <TableCell className="text-muted-foreground">{u.model}</TableCell>
                  <TableCell className="text-right tabular-nums">{formatInteger(u.calls)}</TableCell>
                  <TableCell
                    className="text-right tabular-nums"
                    title={`Din cache: ${formatInteger(u.cache_read_tokens)} citiți, ${formatInteger(u.cache_write_tokens)} scriși`}
                  >
                    {formatInteger(u.input_tokens)} / {formatInteger(u.output_tokens)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{formatUsd(u.cost_usd)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

function GoldCard({ gold }: { gold: Gold }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Acuratețe pe gold set</h2>
        </CardTitle>
        <CardDescription>
          {gold.mentions === 0
            ? "Comparația dintre modele, pe mențiuni etichetate de echipă."
            : `${formatCount(gold.mentions, "mențiune etichetată", "mențiuni etichetate")} de echipă, din care ${formatInteger(gold.relevant)} relevante. Ținta e trecută lângă fiecare câmp.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {gold.mentions === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground" role="status">
            Gold set-ul nu e etichetat încă, deci nu avem o acuratețe de arătat.
          </p>
        ) : gold.models.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground" role="status">
            Gold set-ul e etichetat, dar niciun model nu a fost rulat încă pe el.
          </p>
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Câmp</TableHead>
                  {gold.models.map((m) => (
                    <TableHead className="text-right" key={`${m.model}-${m.prompt_version}`}>
                      {m.model}
                      {m.prompt_version ? (
                        <span className="block text-xs font-normal text-muted-foreground">
                          prompt {m.prompt_version}
                        </span>
                      ) : null}
                    </TableHead>
                  ))}
                  <TableHead className="text-right">Țintă</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {gold.models[0].fields.map((field) => (
                  <TableRow key={field.field}>
                    <TableCell>{FIELD_LABELS[field.field] ?? field.field}</TableCell>
                    {gold.models.map((m) => {
                      const f = m.fields.find((x) => x.field === field.field);
                      return (
                        <TableCell
                          className="text-right tabular-nums"
                          key={`${m.model}-${m.prompt_version}`}
                          title={f ? `${f.correct} corecte din ${f.n}` : undefined}
                        >
                          {formatPercent(f?.accuracy_pct)}
                          <span className="text-xs text-muted-foreground"> · n = {f?.n ?? 0}</span>
                          {f && f.passes !== null ? (
                            <Badge className="ml-2" variant="outline">
                              {f.passes ? "peste țintă" : "sub țintă"}
                            </Badge>
                          ) : null}
                        </TableCell>
                      );
                    })}
                    <TableCell className="text-right text-muted-foreground tabular-nums">
                      {field.threshold_pct === null
                        ? "–"
                        : `≥ ${formatPercent(field.threshold_pct, 0)}`}
                    </TableCell>
                  </TableRow>
                ))}
                <TableRow>
                  <TableCell>Cost la 1.000 de mențiuni</TableCell>
                  {gold.models.map((m) => (
                    <TableCell
                      className="text-right tabular-nums"
                      key={`${m.model}-${m.prompt_version}`}
                    >
                      {formatUsd(m.cost_per_1000_usd)}
                    </TableCell>
                  ))}
                  <TableCell />
                </TableRow>
              </TableBody>
            </Table>
            {gold.recommendation ? <p className="text-sm">{gold.recommendation}</p> : null}
            <p className="text-xs text-muted-foreground">
              La brand și categorie cifra e o limită superioară: se compară opinia prezisă cea mai
              apropiată de etichetă. Costul include reîncercările.
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function RunsCard({ data }: { data: Quality }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Rulări de colectare</h2>
        </CardTitle>
        <CardDescription>
          {data.runs_total === 0
            ? "Nicio rulare înregistrată."
            : data.runs_total > data.runs.length
              ? `Ultimele ${formatInteger(data.runs.length)} din ${formatInteger(data.runs_total)}.`
              : formatCount(data.runs_total, "rulare", "rulări")}
        </CardDescription>
      </CardHeader>
      {data.runs.length > 0 ? (
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Sursă</TableHead>
                <TableHead>Început</TableHead>
                <TableHead>Stare</TableHead>
                <TableHead className="text-right">Noi</TableHead>
                <TableHead className="text-right">Total</TableHead>
                <TableHead className="text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.runs.map((run) => (
                <TableRow key={run.id}>
                  <TableCell>{sourceLabel(run.source)}</TableCell>
                  <TableCell>{run.started_at ? formatDateTime(run.started_at) : "n/a"}</TableCell>
                  <TableCell>
                    <Badge title={run.error ?? undefined} variant={run.status === "failed" ? "destructive" : "outline"}>
                      {STATUS_LABELS[run.status ?? ""] ?? run.status ?? "n/a"}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{formatInteger(run.items_new)}</TableCell>
                  <TableCell className="text-right tabular-nums">{formatInteger(run.items_total)}</TableCell>
                  <TableCell className="text-right tabular-nums">{formatUsd(run.est_cost_usd)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      ) : null}
    </Card>
  );
}

export default async function Page() {
  const result = await apiGet("/api/quality");
  if (!result.ok) {
    return (
      <ScreenPage path="/calitate">
        <ErrorNotice message={result.error.message} />
      </ScreenPage>
    );
  }
  const data = result.data;
  return (
    <ScreenPage path="/calitate">
      <p className="text-sm text-muted-foreground">
        Cifrele vin din toată baza de date; filtrele de sus nu se aplică aici.
      </p>
      {data.sources.length === 0 ? (
        <EmptyState
          hint="Volumele și costurile apar după prima colectare."
          title="Nicio mențiune colectată încă"
        />
      ) : (
        <SourcesCard data={data} />
      )}
      <GoldCard gold={data.gold} />
      <CostCard data={data} />
      <RunsCard data={data} />
    </ScreenPage>
  );
}
