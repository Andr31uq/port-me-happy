import type { paths } from "@/types/api";
import { filtersToSearch, type GlobalFilters } from "@/lib/filters";

/** Base URL including the `/api` prefix, as the browser reaches it; see `.env.example`. */
export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api"
).replace(/\/+$/, "");

/**
 * Origin of one request. Path keys in the generated contract already start with `/api`.
 * The browser always uses the public URL. Server rendering inside a container cannot reach the API
 * there (localhost is the web container itself), so docker-compose.yml sets API_INTERNAL_URL.
 * It is read per request: a server-only variable is a runtime value, never inlined at build.
 */
function apiOrigin(): string {
  const internal =
    typeof window === "undefined" ? process.env.API_INTERNAL_URL : undefined;
  return (internal || API_URL).replace(/\/+$/, "").replace(/\/api$/, "");
}

type JsonGet<P extends keyof paths> = paths[P] extends {
  get: { responses: { 200: { content: { "application/json": infer R } } } };
}
  ? R
  : never;

/** Every GET route of the generated OpenAPI contract that answers with JSON. */
export type GetPath = {
  [P in keyof paths]: [JsonGet<P>] extends [never] ? never : P;
}[keyof paths];

export type GetResponse<P extends GetPath> = JsonGet<P>;

export type ApiErrorKind = "unreachable" | "http" | "invalid" | "aborted";

export type ApiError = {
  kind: ApiErrorKind;
  status?: number;
  /** Message in Romanian, safe to show on screen. */
  message: string;
};

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: ApiError };

type QueryValue = string | number | boolean | null | undefined;

export type RequestOptions = {
  filters?: GlobalFilters;
  query?: Record<string, QueryValue>;
  signal?: AbortSignal;
};

function buildUrl(path: string, options: RequestOptions): string {
  const params = new URLSearchParams(
    options.filters ? filtersToSearch(options.filters) : ""
  );
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== null && value !== undefined && value !== "") {
      params.set(key, String(value));
    }
  }
  const qs = params.toString();
  return `${apiOrigin()}${path}${qs ? `?${qs}` : ""}`;
}

/** Typed GET: the response type comes from `types/api.ts`. Never throws. */
export async function apiGet<P extends GetPath>(
  path: P,
  options: RequestOptions = {}
): Promise<ApiResult<GetResponse<P>>> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path, options), {
      cache: "no-store",
      headers: { Accept: "application/json" },
      signal: options.signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") {
      return {
        ok: false,
        error: { kind: "aborted", message: "Cererea a fost anulată." },
      };
    }
    return {
      ok: false,
      error: {
        kind: "unreachable",
        message: `API-ul nu răspunde la ${API_URL}. Pornește serverul API (portul 8000) și reîncarcă pagina.`,
      },
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      error: {
        kind: "http",
        status: response.status,
        message:
          response.status === 404
            ? "Această rută nu există încă în API."
            : response.status === 422
              ? "API-ul a respins filtrele selectate (cod 422)."
              : `API-ul a răspuns cu eroare (cod ${response.status}).`,
      },
    };
  }

  try {
    return { ok: true, data: (await response.json()) as GetResponse<P> };
  } catch {
    return {
      ok: false,
      error: { kind: "invalid", message: "Răspunsul API-ului nu este JSON valid." },
    };
  }
}
