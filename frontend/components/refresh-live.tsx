"use client";

import { CheckIcon, ChevronDownIcon, LoaderCircleIcon, RefreshCwIcon, TriangleAlertIcon, XIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { apiGet, apiPost, type GetResponse } from "@/lib/api";
import { formatCount } from "@/lib/format";
import { sourceLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";

type Sources = GetResponse<"/api/collect/sources">;
type RequestState = GetResponse<"/api/collect/requests/{request_id}">;

type Progress =
  | { phase: "sending"; source: string }
  | { phase: "following"; source: string; id: number; request: RequestState | null; since: number; slow: boolean }
  | { phase: "finished"; source: string; request: RequestState }
  | { phase: "error"; source: string; message: string };

const POLL_MS = 2_500;
/** A worker picks a request up within 10 s; queued for longer than this means nobody is listening. */
const QUEUE_PATIENCE_MS = 30_000;
/** Consecutive failed polls before giving up on the request. */
const MAX_POLL_FAILURES = 4;

const DEMO_TEXT = "Mod demo: colectarea live este oprită, datele vin din snapshot.";

/** The worker writes short English notes in `error`; the known ones are shown in Romanian. */
function noteInRomanian(note: string): string {
  if (note.startsWith("analysis skipped")) return "Mențiunile noi nu au fost analizate: lipsește cheia Claude sau o setare.";
  if (note.startsWith("analysis stopped")) return "Analiza s-a oprit înainte de final (buget sau limită).";
  if (note.startsWith("analysis failed")) return "Analiza mențiunilor noi a eșuat.";
  if (note.startsWith("worker restarted")) return "Worker-ul a repornit în timpul colectării. Încearcă din nou.";
  if (note.includes("is disabled") || note.includes("is paused")) return "Sursa este oprită din configurare.";
  if (note.includes("is not set")) return "Lipsește o cheie din configurarea worker-ului.";
  return "Detaliile sunt în jurnalul worker-ului.";
}

function headline(progress: Progress): string {
  switch (progress.phase) {
    case "sending":
      return "Se trimite cererea…";
    case "following":
      return progress.request?.status === "running"
        ? "Se colectează și se analizează…"
        : "În așteptare…";
    case "finished":
      return progress.request.status === "done" ? "Colectare terminată" : "Colectarea a eșuat";
    case "error":
      return "Cererea nu a putut fi urmărită";
  }
}

function ProgressDetails({ progress }: { progress: Progress }) {
  if (progress.phase === "error") return <p>{progress.message}</p>;
  if (progress.phase === "following") {
    return (
      <p>
        {progress.slow && progress.request?.status !== "running"
          ? "Worker-ul nu a preluat încă cererea. Verifică dacă este pornit."
          : "Poți folosi dashboard-ul între timp; se actualizează singur la final."}
      </p>
    );
  }
  if (progress.phase === "finished") {
    const { items_new, items_analyzed, error } = progress.request;
    return (
      <>
        {items_new !== null ? (
          <p>
            {items_new === 0
              ? "Nicio mențiune nouă de la ultima colectare."
              : formatCount(items_new, "mențiune nouă", "mențiuni noi")}
            {items_analyzed !== null && items_analyzed > 0
              ? `, ${formatCount(items_analyzed, "analizată", "analizate")}`
              : ""}
          </p>
        ) : null}
        {error ? <p title={error}>{noteInRomanian(error)}</p> : null}
      </>
    );
  }
  return null;
}

/** "Refresh live" (PRD §8): queues a collection for one source and follows it until it ends. */
export function RefreshLive() {
  const router = useRouter();
  const [sources, setSources] = useState<Sources | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const run = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    void apiGet("/api/collect/sources", { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted && result.ok) setSources(result.data);
    });
    return () => controller.abort();
  }, []);

  const followId = progress?.phase === "following" ? progress.id : null;

  useEffect(() => {
    if (followId === null) return;
    const controller = new AbortController();
    let timer: number | undefined;
    let failures = 0;

    async function poll() {
      const result = await apiGet("/api/collect/requests/{request_id}", {
        params: { request_id: followId ?? 0 },
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      if (!result.ok) {
        failures += 1;
        if (failures >= MAX_POLL_FAILURES || result.error.status === 404) {
          const message = result.error.message;
          setProgress((prev) =>
            prev ? { phase: "error", source: prev.source, message } : prev
          );
          return;
        }
      } else {
        failures = 0;
        const request = result.data;
        if (request.status === "done" || request.status === "failed") {
          setProgress({ phase: "finished", source: request.source, request });
          // The figures on the current screen are rendered on the server: ask for them again.
          router.refresh();
          return;
        }
        setProgress((prev) =>
          prev?.phase === "following"
            ? { ...prev, request, slow: Date.now() - prev.since > QUEUE_PATIENCE_MS }
            : prev
        );
      }
      timer = window.setTimeout(() => void poll(), POLL_MS);
    }

    void poll();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [followId, router]);

  const start = useCallback(async (source: string) => {
    const current = ++run.current;
    setProgress({ phase: "sending", source });
    const result = await apiPost("/api/collect/{source}", { params: { source } });
    if (run.current !== current) return;
    setProgress(
      result.ok
        ? { phase: "following", source, id: result.data.request_id, request: null, since: Date.now(), slow: false }
        : { phase: "error", source, message: result.error.message }
    );
  }, []);

  const dismiss = useCallback(() => {
    run.current += 1;
    setProgress(null);
  }, []);

  const enabled = sources?.sources.filter((s) => s.enabled).map((s) => s.source) ?? [];
  const busy = progress?.phase === "sending" || progress?.phase === "following";
  const failed =
    progress?.phase === "error" ||
    (progress?.phase === "finished" && progress.request.status === "failed");
  const blocked =
    sources === null
      ? "Se verifică sursele active"
      : sources.demo_mode
        ? DEMO_TEXT
        : enabled.length === 0
          ? "Nicio sursă nu este activă pentru colectare live."
          : null;

  const face = (
    <>
      <RefreshCwIcon className={cn(busy && "animate-spin motion-reduce:animate-none")} />
      <span className="hidden sm:inline">Refresh live</span>
    </>
  );

  return (
    <div className="relative flex items-center gap-2">
      {sources?.demo_mode ? (
        <span className="hidden text-xs text-muted-foreground md:inline">{DEMO_TEXT}</span>
      ) : null}
      {blocked !== null || busy || enabled.length === 1 ? (
        // The wrapper carries the tooltip: a disabled button gets no pointer events.
        <span title={blocked ?? `Aduce mențiuni noi de pe ${sourceLabel(enabled[0] ?? "")}`}>
          <Button
            aria-label="Refresh live"
            disabled={blocked !== null || busy}
            onClick={() => {
              if (enabled[0]) void start(enabled[0]);
            }}
            size="sm"
            variant="outline"
          >
            {face}
          </Button>
        </span>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button aria-label="Refresh live" size="sm" variant="outline">
              {face}
              <ChevronDownIcon className="text-muted-foreground" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-44">
            <DropdownMenuLabel>Aduce mențiuni noi din</DropdownMenuLabel>
            {enabled.map((source) => (
              <DropdownMenuItem key={source} onSelect={() => void start(source)}>
                {sourceLabel(source)}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <div aria-live="polite">
        {progress ? (
          <div className="absolute top-full right-0 z-50 mt-2 flex w-72 items-start gap-2 rounded-lg border bg-popover p-3 text-sm shadow-lg">
            <span className="mt-0.5 shrink-0">
              {busy ? (
                <LoaderCircleIcon aria-hidden="true" className="size-4 animate-spin text-primary motion-reduce:animate-none" />
              ) : failed ? (
                <TriangleAlertIcon aria-hidden="true" className="size-4 text-amber-400" />
              ) : (
                <CheckIcon aria-hidden="true" className="size-4 text-emerald-500" />
              )}
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <p className="font-medium">
                {sourceLabel(progress.source)}: {headline(progress)}
              </p>
              <div className="text-xs text-muted-foreground">
                <ProgressDetails progress={progress} />
              </div>
            </div>
            {busy ? null : (
              <Button aria-label="Închide mesajul" onClick={dismiss} size="icon-xs" variant="ghost">
                <XIcon />
              </Button>
            )}
          </div>
        ) : null}
      </div>
    </div>
  );
}
