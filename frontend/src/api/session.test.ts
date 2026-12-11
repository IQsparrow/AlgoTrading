// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest, AUTH_EXPIRED_EVENT, clearToken, endSession, getToken, removeLegacyToken, renewSession, RENEW_AHEAD_MS, serveSession, setToken, tokenExpiresAt } from "./client";

afterEach(() => {
  clearToken();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("session token", () => {
  it("lives in memory only, never in browser storage", () => {
    setToken("secret-value");
    expect(getToken()).toBe("secret-value");
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain("secret-value");
    clearToken();
    expect(getToken()).toBeNull();
  });

  it("removes the key an earlier version stored", () => {
    window.localStorage.setItem("algo.token", "old");
    window.sessionStorage.setItem("algo.token", "old");
    removeLegacyToken();
    expect(window.localStorage.getItem("algo.token")).toBeNull();
    expect(window.sessionStorage.getItem("algo.token")).toBeNull();
  });
});
describe("staying signed in (D127)", () => {
  const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  afterEach(() => vi.unstubAllGlobals());

  it("renews an expired token once from the session cookie and repeats the call", async () => {
    setToken("old");
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit) => {
      calls.push(`${path} ${new Headers(init.headers).get("Authorization") ?? "-"}`);
      if (path === "/api/v1/auth/refresh") return json(200, { access_token: "new" });
      return new Headers(init.headers).get("Authorization") === "Bearer new" ? json(200, { ok: 1 }) : json(401, {});
    }));
    expect(await apiRequest("/api/v1/x")).toEqual({ ok: 1 });
    expect(calls).toEqual(["/api/v1/x Bearer old", "/api/v1/auth/refresh -", "/api/v1/x Bearer new"]);
    expect(getToken()).toBe("new");
  });

  it("signs out with the notice when the session has ended too", async () => {
    setToken("old");
    const expired = vi.fn();
    window.addEventListener(AUTH_EXPIRED_EVENT, expired);
    vi.stubGlobal("fetch", vi.fn(async () => json(401, {})));
    await expect(apiRequest("/api/v1/x")).rejects.toMatchObject({ status: 401 });
    expect(getToken()).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired);
  });

  it("shares one renewal between calls made together, and never renews for the auth calls", async () => {
    setToken("old");
    const fetchMock = vi.fn(async (path: string, init: RequestInit) => {
      if (path === "/api/v1/auth/refresh") return json(200, { access_token: "new" });
      if (path === "/api/v1/auth/password") return json(401, { error: { code: "AUTH_ERROR", message: "the current password is wrong" } });
      return new Headers(init.headers).get("Authorization") === "Bearer new" ? json(200, {}) : json(401, {});
    });
    vi.stubGlobal("fetch", fetchMock);
    await Promise.all([apiRequest("/api/v1/a"), apiRequest("/api/v1/b"), apiRequest("/api/v1/c")]);
    expect(fetchMock.mock.calls.filter(([p]) => p === "/api/v1/auth/refresh")).toHaveLength(1);
    fetchMock.mockClear();
    await expect(apiRequest("/api/v1/auth/password", { method: "POST", body: "{}" })).rejects.toMatchObject({ status: 401 });
    expect(fetchMock.mock.calls.map(([p]) => p)).toEqual(["/api/v1/auth/password"]);
  });

  it("restores a reload from the cookie, and signing out removes it", async () => {
    const fetchMock = vi.fn<(path: string, init?: RequestInit) => Promise<Response>>(async (path) => (path === "/api/v1/auth/refresh" ? json(200, { access_token: "fresh" }) : new Response(null, { status: 204 })));
    vi.stubGlobal("fetch", fetchMock);
    expect(await renewSession()).toBe(true);
    expect(getToken()).toBe("fresh");
    await endSession();
    expect(getToken()).toBeNull();
    expect(fetchMock.mock.calls.map(([p, init]) => `${init?.method} ${p}`)).toEqual(["POST /api/v1/auth/refresh", "POST /api/v1/auth/logout"]);
  });
});

describe("renewing before the token expires (no hourly 401s)", () => {
  const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const b64url = (text: string) => btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  /** A token shaped like the server's (header.payload.signature); only `exp` is read, never checked. */
  const jwt = (expMs: number, sub = "u1") => `${b64url('{"alg":"HS256"}')}.${b64url(JSON.stringify({ sub, exp: Math.floor(expMs / 1000), typ: "access" }))}.sig`;
  afterEach(() => vi.unstubAllGlobals());

  it("reads the expiry from the token and tolerates a token without one", () => {
    const at = Date.UTC(2026, 11, 12, 9, 9, 0);
    expect(tokenExpiresAt(jwt(at))).toBe(at);
    expect(tokenExpiresAt("opaque")).toBeNull();
    expect(tokenExpiresAt("a.!!!.c")).toBeNull();
  });

  it("a poll made just before expiry renews first and is never sent with the expiring token", async () => {
    const old = jwt(Date.now() + RENEW_AHEAD_MS / 2);
    const fresh = jwt(Date.now() + 60 * 60 * 1000);
    setToken(old);
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (path: string, init: RequestInit) => {
      const auth = new Headers(init.headers).get("Authorization");
      calls.push(`${path} ${auth === `Bearer ${fresh}` ? "fresh" : auth === null ? "-" : "old"}`);
      if (path === "/api/v1/auth/refresh") return json(200, { access_token: fresh });
      return auth === `Bearer ${fresh}` ? json(200, { ok: 1 }) : json(401, {});
    }));
    await Promise.all([apiRequest("/api/v1/broker/live/status"), apiRequest("/api/v1/system/kill-switch")]);
    expect(calls.filter((c) => c.startsWith("/api/v1/auth/refresh"))).toHaveLength(1);
    expect(calls.filter((c) => c.endsWith(" old"))).toEqual([]);
    expect(getToken()).toBe(fresh);
  });

  it("a token far from expiry is sent as it is, with no renewal", async () => {
    const token = jwt(Date.now() + 30 * 60 * 1000);
    setToken(token);
    const fetchMock = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    await apiRequest("/api/v1/broker/live/status");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("takes a later token another tab renewed, and ignores an older one", async () => {
    const mine = jwt(Date.now() + 10 * 60 * 1000);
    const later = jwt(Date.now() + 60 * 60 * 1000);
    const older = jwt(Date.now() + 60 * 1000);
    setToken(mine);
    const stop = serveSession();
    const other = new BroadcastChannel("algo.session.v1");
    other.postMessage({ type: "offer", token: older });
    other.postMessage({ type: "offer", token: later });
    await vi.waitFor(() => expect(getToken()).toBe(later));
    other.close();
    stop();
  });
});
