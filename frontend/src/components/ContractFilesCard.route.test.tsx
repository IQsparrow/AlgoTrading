// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ContractFilesCard } from "./ContractFilesCard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Contract files when the server has no such route", () => {
  it("says which route is missing and what to do, not just 'That item was not found.'", async () => {
    // FastAPI answers an unknown route with this body, not the app's own error shape.
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 404, json: () => Promise.resolve({ detail: "Not Found" }) }));
    render(<ContractFilesCard role="owner" />);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("/api/v1/fno/master");
    expect(alert.textContent).toMatch(/older|restart/i);
    expect(alert.textContent).not.toBe("That item was not found.");
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });
});