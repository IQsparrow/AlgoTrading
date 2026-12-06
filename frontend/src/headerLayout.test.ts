
// @ts-expect-error the app has no Node typings; vitest runs in Node and reads the stylesheet directly.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";



function rule(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\>]/g, "\\$&");
  const match = new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`).exec(css);
  return match === null ? "" : match[1];
}

// jsdom has no layout, so the header's anti-overlap contract is pinned in the stylesheet.
const css: string = readFileSync(new URL("./styles.css", import.meta.url), "utf8");

describe("header layout (869 px overlap)", () => {
  it("wraps instead of overflowing and sits above the page so its buttons are never covered", () => {
    const bar = rule(".hdr");
    expect(rule(".hdr-row")).toMatch(/flex-wrap:\s*wrap/);
    expect(bar).toMatch(/position:\s*relative/);
    expect(bar).toMatch(/z-index:\s*\d+/);
  });

  it("keeps the user button whole and pushed to the end of its row at every width", () => {
    const user = rule(".user-menu");
    expect(user).toMatch(/flex:\s*none/);
    expect(user).toMatch(/margin-left:\s*auto/);
    expect(rule(".hdr-row > *")).toMatch(/min-width:\s*0/);
  });
});