"use client";

import { useEffect, useState } from "react";

import { apiGet, type GetResponse } from "@/lib/api";
import { formatInteger } from "@/lib/format";
import { cn } from "@/lib/utils";

type Status =
  | { state: "loading" }
  | { state: "up"; health: GetResponse<"/api/health"> }
  | { state: "down"; message: string };

const POLL_MS = 30_000;

/** Discreet API indicator for the header; reads only /api/health. */
export function ApiStatus() {
  const [status, setStatus] = useState<Status>({ state: "loading" });

  useEffect(() => {
    const controller = new AbortController();

    async function check() {
      const result = await apiGet("/api/health", { signal: controller.signal });
      if (controller.signal.aborted) return;
      setStatus(
        result.ok
          ? { state: "up", health: result.data }
          : { state: "down", message: result.error.message }
      );
    }

    void check();
    const timer = window.setInterval(() => void check(), POLL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, []);

  const label =
    status.state === "loading"
      ? "Se verifică API-ul"
      : status.state === "down"
        ? "API oprit"
        : status.health.demo_mode
          ? "Mod demo (snapshot)"
          : "API conectat";

  const detail =
    status.state === "up"
      ? `${formatInteger(status.health.mentions)} mențiuni, ${formatInteger(status.health.analyzed)} analizate`
      : status.state === "down"
        ? status.message
        : "";

  return (
    <div
      className="flex items-center gap-2 text-xs whitespace-nowrap text-muted-foreground"
      role="status"
      title={detail || label}
    >
      <span
        aria-hidden="true"
        className={cn(
          "size-2 rounded-full",
          status.state === "up" && "bg-emerald-500",
          status.state === "down" && "bg-destructive",
          status.state === "loading" && "bg-muted-foreground/50"
        )}
      />
      <span className="hidden sm:inline">{label}</span>
      {status.state === "up" ? (
        <span className="hidden lg:inline">· {detail}</span>
      ) : null}
    </div>
  );
}
