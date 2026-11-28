import { describe, expect, it } from "vitest";
import {
  callbackNotice,
  canManuallyStep,
  feedLag,
} from "./live";

describe("feedLag", () => {
  it("reports whole seconds from the server's age and never a negative number", () => {
    expect(feedLag(7.4)).toBe("7 s ago");
    expect(feedLag(-0.2)).toBe("0 s ago");
    expect(feedLag(null)).toBe("no message yet");
  });
});

describe("live labels and gates", () => {
  it("blocks manual steps on live deployments", () => {
    expect(canManuallyStep("paper-live")).toBe(false);
    expect(canManuallyStep("paper")).toBe(true);
  });

  it("reads the login redirect result from the URL", () => {
    expect(callbackNotice("?flattrade=connected")).toBe("Flattrade connected for today.");
    expect(callbackNotice("?flattrade=error&message=Refused%20by%20IP")).toBe("Refused by IP");
    expect(callbackNotice("?flattrade=missing-code")).toContain("login code");
    expect(callbackNotice("")).toBeNull();
  });
});
