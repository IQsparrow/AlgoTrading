import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import {
  SESSION_ENDED_NOTICE,
  canSubmit,
  classifySignInError,
  serverLine,
  signInMessage,
} from "./signin";

describe("classifySignInError", () => {
  it("treats a refusal from the server as wrong credentials", () => {
    expect(classifySignInError(new ApiError(401, "UNAUTHORIZED", "bad"))).toBe("credentials");
    expect(classifySignInError(new ApiError(422, "VALIDATION_ERROR", "bad email"))).toBe("credentials");
  });

  it("treats a failed fetch or a proxy or server error as unreachable", () => {
    expect(classifySignInError(new TypeError("Failed to fetch"))).toBe("network");
    expect(classifySignInError(new ApiError(502, "HTTP_ERROR", "Bad gateway"))).toBe("network");
    expect(classifySignInError(new ApiError(500, "HTTP_ERROR", "oops"))).toBe("network");
  });
});

describe("messages", () => {
  it("uses the wording docs/25 gives and does not say which field was wrong", () => {
    expect(signInMessage("credentials")).toBe("Could not sign in. Check the email and password.");
    expect(signInMessage("network")).toBe("The server cannot be reached.");
    expect(signInMessage("credentials").toLowerCase()).not.toContain("password was");
  });

  it("words the session-ended notice", () => {
    expect(SESSION_ENDED_NOTICE).toBe("Your session ended. Sign in again.");
  });

  it("describes server reachability", () => {
    expect(serverLine("ok")).toBe("Server reachable");
    expect(serverLine("unreachable")).toBe("Server not reachable");
    expect(serverLine("checking")).toBe("Checking server...");
  });
});

describe("canSubmit", () => {
  it("needs both fields and no request in flight", () => {
    expect(canSubmit("a@b.c", "x", false)).toBe(true);
    expect(canSubmit("", "x", false)).toBe(false);
    expect(canSubmit("a@b.c", "", false)).toBe(false);
    expect(canSubmit("a@b.c", "x", true)).toBe(false);
  });
});
