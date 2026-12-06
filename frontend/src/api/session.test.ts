// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { clearToken, getToken, removeLegacyToken, setToken } from "./client";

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