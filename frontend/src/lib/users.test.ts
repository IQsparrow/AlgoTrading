import { describe, expect, it } from "vitest";
import type { UserRow } from "../api/users";
import { emailProblem, isSelf, newPasswordProblem, passwordFormProblems, sortUsers } from "./users";

describe("user input checks", () => {
  it("wants a plausible email", () => {
    expect(emailProblem("a@b.co")).toBeNull();
    for (const bad of ["", "ab", "no-at-sign", "has space@x.com"]) expect(emailProblem(bad)).not.toBeNull();
  });
  it("wants at least 12 characters", () => {
    expect(newPasswordProblem("a".repeat(11))).toBe("Use at least 12 characters.");
    expect(newPasswordProblem("a".repeat(12))).toBeNull();
  });
  it("checks the change-password form", () => {
    expect(passwordFormProblems({ current: "old-password-1", next: "new-password-123", confirm: "new-password-123" })).toEqual({});
    expect(passwordFormProblems({ current: "", next: "short", confirm: "other" })).toEqual({
      current: "Enter your current password.", next: "Use at least 12 characters.", confirm: "The two passwords do not match.",
    });
    expect(passwordFormProblems({ current: "same-password-1", next: "same-password-1", confirm: "same-password-1" }).next).toContain("different");
  });
});

describe("rows", () => {
  const u = (id: string, email: string, created_at: string): UserRow => ({ id, email, role: "member", is_active: true, created_at });
  it("knows your own row and sorts oldest first", () => {
    expect(isSelf({ id: "1" }, "1")).toBe(true);
    expect(isSelf({ id: "1" }, null)).toBe(false);
    expect(sortUsers([u("2", "b@x", "2026-02-01"), u("1", "a@x", "2026-01-01")]).map((x) => x.id)).toEqual(["1", "2"]);
  });
});
