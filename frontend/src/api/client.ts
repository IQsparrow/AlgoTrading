export const AUTH_EXPIRED_EVENT = "auth:expired";

/** The key older builds kept the session token under. It is only ever removed now. */
export const LEGACY_TOKEN_KEY = "algo.token";
const SESSION_CHANNEL = "algo.session.v1";

/**
 * The access token lives in memory only: nothing secret is written to browser storage. It is renewed from
 * the server's session cookie (httpOnly, sent only to the auth routes, unreadable by page scripts; D127),
 * so a reload or a new tab stays signed in until the session ends.
 */
let memoryToken: string | null = null;
const AUTH = "/api/v1/auth";
/** Auth calls whose 401 means "wrong details" or "no session", never "renew and try again". */
const NO_RENEW = [`${AUTH}/login`, `${AUTH}/refresh`, `${AUTH}/logout`, `${AUTH}/password`];
let renewing: Promise<boolean> | null = null;
/**
 * Renew this long before the access token's own expiry (the server gives it 60 minutes), so the status polls never
 * go out with an expired token and come back 401 every hour (docs/20 section 15, fault 7).
 */
export const RENEW_AHEAD_MS = 2 * 60 * 1000;
/** After an early renewal that failed, wait this long before trying early again; the 401 path still covers it. */
const EARLY_RETRY_MS = 30 * 1000;
let lastEarlyRenewal = 0;

export function removeLegacyToken(): void {
  try {
    window.localStorage.removeItem(LEGACY_TOKEN_KEY);
    window.sessionStorage.removeItem(LEGACY_TOKEN_KEY);
  } catch {
    // Storage can be blocked; there is then nothing stored to remove.
  }
}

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
  return memoryToken;
}

export function setToken(token: string): void {
  memoryToken = token;
  removeLegacyToken();
}

export function clearToken(): void {
  memoryToken = null;
  removeLegacyToken();
}

/** When the access token stops working, in ms since the epoch, read from its own `exp` claim; null if it has none. */
export function tokenExpiresAt(token: string): number | null {
  const part = token.split(".")[1];
  if (part === undefined) return null;
  try {
    const padded = part.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(part.length / 4) * 4, "=");
    const exp = (JSON.parse(atob(padded)) as { exp?: unknown } | null)?.exp;
    return typeof exp === "number" && Number.isFinite(exp) ? exp * 1000 : null;
  } catch {
    return null;
  }
}

/** The token to send: renewed first when it expires within RENEW_AHEAD_MS. Calls made together share the renewal. */
async function currentToken(path: string, now = Date.now()): Promise<string | null> {
  const token = getToken();
  if (token === null || NO_RENEW.includes(path.split("?")[0])) return token;
  const expiresAt = tokenExpiresAt(token);
  if (expiresAt === null || expiresAt - now > RENEW_AHEAD_MS) return token;
  if (renewing === null) {
    if (now - lastEarlyRenewal < EARLY_RETRY_MS) return token;
    lastEarlyRenewal = now;
  }
  await renewSession();
  return getToken();
}

/** The token for a connection that is not a request (a WebSocket), renewed first when it is about to expire. */
export const freshToken = (): Promise<string | null> => currentToken("");

/** A new access token from the session cookie. Calls made at the same time share one renewal. */
export function renewSession(): Promise<boolean> {
  if (renewing !== null) return renewing;
  renewing = fetch(`${AUTH}/refresh`, { method: "POST", headers: { Accept: "application/json" }, credentials: "same-origin" })
    .then(async (res) => {
      if (!res.ok) return false;
      const body = (await res.json().catch(() => null)) as { access_token?: unknown } | null;
      if (typeof body?.access_token !== "string") return false;
      setToken(body.access_token);
      announceToken(body.access_token);
      return true;
    })
    .catch(() => false)
    .finally(() => { renewing = null; });
  return renewing;
}

/** Signs this browser out: the server removes the session cookie, the page forgets its token. */
export async function endSession(): Promise<void> {
  clearToken();
  await fetch(`${AUTH}/logout`, { method: "POST", credentials: "same-origin" }).catch(() => undefined);
}

type SessionMessage = { type: "request" } | { type: "offer"; token: string };

function openChannel(): BroadcastChannel | null {
  return typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(SESSION_CHANNEL);
}

/**
 * Tabs of this browser share the session in memory, never in storage: a tab that opens (a chart in a new tab)
 * asks the other open tabs of this same origin, and one that is signed in answers. With no other tab, the user signs in.
 */
export function serveSession(): () => void {
  const channel = openChannel();
  if (channel === null) return () => undefined;
  channel.onmessage = (event: MessageEvent<SessionMessage>) => {
    if (event.data?.type === "request" && memoryToken !== null) channel.postMessage({ type: "offer", token: memoryToken } satisfies SessionMessage);
    // A tab that renewed shares the new token, so a tab that was given the older one does not poll with it until it expires.
    if (event.data?.type === "offer" && typeof event.data.token === "string" && memoryToken !== null && laterToken(event.data.token, memoryToken)) {
      memoryToken = event.data.token;
    }
  };
  return () => channel.close();
}

function laterToken(offered: string, held: string): boolean {
  const offeredAt = tokenExpiresAt(offered);
  const heldAt = tokenExpiresAt(held);
  return offered !== held && offeredAt !== null && (heldAt === null || offeredAt > heldAt);
}

/** Tells the other open tabs about a renewed token (memory to memory, never storage). */
function announceToken(token: string): void {
  const channel = openChannel();
  if (channel === null) return;
  channel.postMessage({ type: "offer", token } satisfies SessionMessage);
  channel.close();
}

/** Ask the other open tabs for the session. Resolves true when one answered within the wait. */
export function restoreSession(waitMs = 400): Promise<boolean> {
  if (memoryToken !== null) return Promise.resolve(true);
  const channel = openChannel();
  if (channel === null) return Promise.resolve(false);
  return new Promise((resolve) => {
    const done = (ok: boolean) => {
      window.clearTimeout(timer);
      channel.close();
      resolve(ok);
    };
    const timer = window.setTimeout(() => done(false), waitMs);
    channel.onmessage = (event: MessageEvent<SessionMessage>) => {
      if (event.data?.type === "offer" && typeof event.data.token === "string") {
        memoryToken = event.data.token;
        done(true);
      }
    };
    channel.postMessage({ type: "request" } satisfies SessionMessage);
  });
}

removeLegacyToken();

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
}

/** JSON request helper. Sends the bearer token; errors are thrown as ApiError. An expired token is renewed once. */
export async function apiRequest<T>(path: string, init: RequestInit = {}, renewed = false): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body !== undefined && !(init.body instanceof FormData)) {
    // A file upload (FormData) carries its own multipart content type and boundary.
    headers.set("Content-Type", "application/json");
  }
  const token = renewed ? getToken() : await currentToken(path);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(path, { ...init, headers });
  const payload: unknown = await res.json().catch(() => null);
  if (res.ok) {
    return payload as T;
  }

  const body = payload as ErrorBody | null;
  if (res.status === 401 && token && !renewed && !NO_RENEW.includes(path.split("?")[0])) {
    // Another call may have renewed it meanwhile; otherwise ask the session cookie for a new one.
    if (getToken() !== token || await renewSession()) return apiRequest<T>(path, init, true);
  }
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
