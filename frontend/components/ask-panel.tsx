"use client";

import { InfoIcon, Loader2Icon, SendIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { AskChart, planChart, ResultRows } from "@/components/ask-chart";
import { SourceLink } from "@/components/mention-item";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { CountyShape } from "@/components/viz/county-shapes";
import { apiPost } from "@/lib/api";
import { splitAnswer, toTable, unpivotBrands, type Answer } from "@/lib/ask-data";
import { formatCount, formatDateTime } from "@/lib/format";
import { sourceLabel } from "@/lib/labels";

const MAX_QUESTION = 500;

/** Asked once before the demo, these are also answered offline (saved answers). */
const EXAMPLES = [
  "Care sunt principalele motive pentru care clienții Vodafone trec la Digi?",
  "Care operator are cel mai bun sentiment la calitatea rețelei mobile?",
  "În ce județe sunt cele mai multe opinii negative despre Orange?",
  "Cum a evoluat, pe săptămâni, numărul de mențiuni despre fiecare operator?",
];

type Exchange = { id: number; question: string } & (
  | { state: "loading" }
  | { state: "done"; answer: Answer }
  | { state: "failed"; message: string }
);

function Quotes({ quotes }: { quotes: Answer["quotes"] }) {
  if (quotes.length === 0) return null;
  return (
    <ul className="grid gap-2 lg:grid-cols-3">
      {quotes.map((quote) => (
        <li className="rounded-lg border p-3 text-sm" key={quote.mention_id}>
          <blockquote className="line-clamp-6 break-words">„{quote.text}”</blockquote>
          <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted-foreground">
            {quote.source ? <span>{sourceLabel(quote.source)}</span> : null}
            {quote.created_at ? (
              <time dateTime={quote.created_at}>{formatDateTime(quote.created_at)}</time>
            ) : null}
            <SourceLink url={quote.url ?? null} />
          </p>
        </li>
      ))}
    </ul>
  );
}

function AnswerBody({
  answer,
  shapes,
  viewBox,
}: {
  answer: Answer;
  shapes: CountyShape[];
  viewBox: string;
}) {
  const table = toTable(answer);
  const chartTable = unpivotBrands(table);
  const plan = planChart(answer.chart, chartTable);
  const asTable = plan.kind === "table";
  const { text, cutAt } = splitAnswer(answer.answer);
  return (
    <div className="flex flex-col gap-4">
      <p className="max-w-3xl whitespace-pre-line">{text}</p>
      {cutAt !== null ? (
        <p className="flex max-w-3xl items-start gap-2 rounded-lg border px-3 py-2 text-sm">
          <InfoIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
          <span>
            <span className="font-medium">
              Rezultat incomplet: doar {cutAt === 1 ? "primul rând" : `primele ${formatCount(cutAt, "rând", "rânduri")}`}.
            </span>{" "}
            <span className="text-muted-foreground">
              Restul nu a încăput. Cere un total sau o perioadă mai scurtă ca să îl vezi întreg.
            </span>
          </span>
        </p>
      ) : null}
      {table.rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">Interogarea nu a găsit niciun rând.</p>
      ) : asTable ? (
        <ResultRows table={table} />
      ) : (
        <AskChart plan={plan} shapes={shapes} table={chartTable} viewBox={viewBox} />
      )}
      <Quotes quotes={answer.quotes} />
      <div className="flex flex-col gap-1 text-sm">
        {asTable || table.rows.length === 0 ? null : (
          <details>
            <summary className="cursor-pointer text-muted-foreground">Vezi cifrele</summary>
            <div className="mt-2">
              <ResultRows table={table} />
            </div>
          </details>
        )}
        <details>
          <summary className="cursor-pointer text-muted-foreground">Vezi interogarea SQL</summary>
          <pre className="mt-2 overflow-x-auto rounded-lg border bg-background p-3 text-xs whitespace-pre-wrap">
            {answer.sql}
          </pre>
        </details>
      </div>
    </div>
  );
}

/** Question box, example questions and the answers of this visit, newest first. */
export function AskPanel({ shapes, viewBox }: { shapes: CountyShape[]; viewBox: string }) {
  const [text, setText] = useState("");
  const [items, setItems] = useState<Exchange[]>([]);
  const request = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const busy = items.some((item) => item.state === "loading");

  useEffect(() => () => request.current?.abort(), []);

  const ask = async (raw: string) => {
    const question = raw.trim();
    if (!question || busy) return;
    const id = nextId.current++;
    const controller = new AbortController();
    request.current = controller;
    setItems((before) => [{ id, question, state: "loading" }, ...before]);
    setText("");
    const result = await apiPost("/api/ask", { signal: controller.signal }, { question });
    if (controller.signal.aborted) return;
    setItems((before) =>
      before.map((item) =>
        item.id !== id
          ? item
          : result.ok
            ? { id, question, state: "done", answer: result.data }
            : { id, question, state: "failed", message: result.error.message }
      )
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void ask(text);
        }}
      >
        <Input
          aria-label="Întrebarea ta"
          autoComplete="off"
          className="h-10"
          maxLength={MAX_QUESTION}
          onChange={(event) => setText(event.target.value)}
          placeholder="Întreabă ceva despre operatori, de exemplu de ce pleacă oamenii"
          value={text}
        />
        <Button className="h-10" disabled={busy || text.trim() === ""} type="submit">
          <SendIcon />
          Întreabă
        </Button>
      </form>
      <div className="flex flex-wrap gap-2">
        {EXAMPLES.map((example) => (
          <button
            className="rounded-lg border px-3 py-1.5 text-left text-sm text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
            disabled={busy}
            key={example}
            onClick={() => void ask(example)}
            type="button"
          >
            {example}
          </button>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">
        Filtrele de sus nu se aplică aici: spune în întrebare perioada, operatorul sau județul.
      </p>
      <div aria-live="polite" className="flex flex-col gap-4">
        {items.map((item) => (
          <Card key={item.id}>
            <CardHeader>
              <CardTitle className="flex flex-wrap items-start justify-between gap-2">
                <h2>{item.question}</h2>
                {item.state === "done" && item.answer.cached ? (
                  <Badge variant="outline">
                    răspuns salvat · {formatDateTime(item.answer.created_at)}
                  </Badge>
                ) : null}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {item.state === "loading" ? (
                <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
                  <Loader2Icon aria-hidden="true" className="size-4 animate-spin" />
                  Caut răspunsul în date…
                </p>
              ) : item.state === "failed" ? (
                <p className="text-sm" role="alert">
                  {item.message}
                </p>
              ) : (
                <AnswerBody answer={item.answer} shapes={shapes} viewBox={viewBox} />
              )}
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
