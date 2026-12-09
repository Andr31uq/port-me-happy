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

type JsonPost<P extends keyof paths> = paths[P] extends {
  post: {
    responses:
      | { 200: { content: { "application/json": infer R } } }
      | { 202: { content: { "application/json": infer R } } };
  };
}
  ? R
  : never;

/** Every POST route of the generated OpenAPI contract that answers with JSON. */
export type PostPath = {
  [P in keyof paths]: [JsonPost<P>] extends [never] ? never : P;
}[keyof paths];

export type PostResponse<P extends PostPath> = JsonPost<P>;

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
  /** Values for the `{name}` parts of the route, e.g. `{ source: "youtube" }`. */
  params?: Record<string, string | number>;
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
  const filled = path.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(String(options.params?.[name] ?? ""))
  );
  return `${apiOrigin()}${filled}${qs ? `?${qs}` : ""}`;
}

/** Statuses whose plain-text `detail` is a Romanian sentence: missing item, refusal, not possible right now. */
const EXPLAINED = new Set([404, 409, 503]);

function hasKey<K extends string>(value: unknown, key: K): value is Record<K, unknown> {
  return typeof value === "object" && value !== null && key in value;
}

/** What the API says about an error, when it says it in Romanian: `detail` or (for /ask) `detail.message`. */
async function detailOf(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.json();
    if (!hasKey(body, "detail")) return null;
    const { detail } = body;
    if (hasKey(detail, "message") && typeof detail.message === "string") return detail.message;
    return typeof detail === "string" && EXPLAINED.has(response.status) ? detail : null;
  } catch {
    return null; // not JSON: the generic message is shown
  }
}

async function request<T>(
  method: "GET" | "POST",
  path: string,
  options: RequestOptions,
  body?: unknown
): Promise<ApiResult<T>> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path, options), {
      method,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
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
        message: `API-ul nu răspunde la ${API_URL}. Pornește serverul API și reîncarcă pagina.`,
      },
    };
  }

  if (!response.ok) {
    const detail = await detailOf(response);
    return {
      ok: false,
      error: {
        kind: "http",
        status: response.status,
        message:
          // FastAPI's own 404 says "Not Found"; ours are Romanian sentences.
          detail && detail !== "Not Found"
            ? detail
            : response.status === 404
              ? "Această rută nu există încă în API."
              : response.status === 422
                ? "API-ul a respins filtrele selectate (cod 422)."
                : `API-ul a răspuns cu eroare (cod ${response.status}).`,
      },
    };
  }

  try {
    return { ok: true, data: (await response.json()) as T };
  } catch {
    return {
      ok: false,
      error: { kind: "invalid", message: "Răspunsul API-ului nu este JSON valid." },
    };
  }
}

/** Typed GET: the response type comes from `types/api.ts`. Never throws. */
export async function apiGet<P extends GetPath>(
  path: P,
  options: RequestOptions = {}
): Promise<ApiResult<GetResponse<P>>> {
  return request<GetResponse<P>>("GET", path, options);
}

/** Typed POST: the response type comes from `types/api.ts`. Never throws. */
export async function apiPost<P extends PostPath>(
  path: P,
  options: RequestOptions = {},
  body?: unknown
): Promise<ApiResult<PostResponse<P>>> {
  return request<PostResponse<P>>("POST", path, options, body);
}
