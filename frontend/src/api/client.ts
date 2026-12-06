export const AUTH_EXPIRED_EVENT = "auth:expired";

const TOKEN_KEY = "algo.token";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getToken(): string | null {
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  window.localStorage.removeItem(TOKEN_KEY);
}

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
}

/** JSON request helper. Sends the bearer token; errors are thrown as ApiError. */
export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(path, { ...init, headers });
  const payload: unknown = await res.json().catch(() => null);
  if (res.ok) {
    return payload as T;
  }

  const body = payload as ErrorBody | null;
  if (res.status === 401 && token) {
    clearToken();
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
  if (res.status === 404 && body?.error === undefined && (payload as { detail?: unknown } | null)?.detail === "Not Found") {
    // FastAPI's own answer for an address it does not have: the running server is older than this page, not an item that is missing.
    const method = (init.method ?? "GET").toUpperCase();
    throw new ApiError(404, "ROUTE_NOT_FOUND", `The server has no ${method} ${path.split("?")[0]} route. The backend on this machine is probably older than this page: update and restart it, then try again.`);
  }
  const validation = validationText(payload);
  throw new ApiError(
    res.status,
    body?.error?.code ?? (validation !== null ? "VALIDATION_ERROR" : "HTTP_ERROR"),
    body?.error?.message ?? validation ?? statusMessage(res.status),
    body?.error?.details,
  );
}

/** A request-shape refusal lists its problems under `detail`; join the first few as one line. */
export function validationText(payload: unknown): string | null {
  const detail = (payload as { detail?: unknown } | null)?.detail;
  if (!Array.isArray(detail)) return null;
  const lines = detail
    .map((item) => (item as { msg?: unknown } | null)?.msg)
    .filter((msg): msg is string => typeof msg === "string" && msg.trim() !== "")
    .map((msg) => msg.replace(/^Value error, /, ""));
  return lines.length > 0 ? [...new Set(lines)].slice(0, 3).join(" ") : null;
}

/** What a reader sees when the server sent no message of its own; never the bare status number. */
export function statusMessage(status: number): string {
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 403) return "You are not allowed to do this.";
  if (status === 404) return "That item was not found.";
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return "The request could not be completed.";
}

export function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Unexpected error";
}
