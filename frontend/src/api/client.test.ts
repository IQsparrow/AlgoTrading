// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest, statusMessage } from "./client";

afterEach(() => vi.unstubAllGlobals());

describe("error wording", () => {
  it("never shows a bare status number", () => {
    for (const status of [400, 401, 403, 404, 422, 500, 502]) expect(statusMessage(status)).not.toMatch(/\d/);
    expect(statusMessage(500)).toContain("server");
    expect(statusMessage(403)).toContain("not allowed");
  });

  it("uses the server's own message when there is one, and the plain wording when there is none", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 422, json: () => Promise.resolve({ error: { code: "VALIDATION_ERROR", message: "Capital must be positive." } }) })
      .mockResolvedValueOnce({ ok: false, status: 500, json: () => Promise.reject(new Error("no body")) }));
    await expect(apiRequest("/x")).rejects.toMatchObject({ message: "Capital must be positive." });
    const err = await apiRequest("/y").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).message).toBe("The server had a problem. Try again in a moment.");
  });
});
