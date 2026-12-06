// @ts-expect-error the app has no Node typings; vitest runs in Node and reads the stylesheet directly.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css: string = readFileSync(new URL("./styles.css", import.meta.url), "utf8");

/** The colours docs/30 section 3.6 approves, and the whites of the two lines. */
const APPROVED = new Set(["#0c0c0d", "#101011", "#151516", "#1e1e20", "#29292c", "#f3f3f1", "#a6a6ab", "#4fd1a1", "#06231a", "#ff8a7a", "#e8b954"]);

function blocks(selector: string): string[] {
  const found: string[] = [];
  const open = new RegExp(`(?:^|\\n)${selector}\\s*\\{`, "g");
  for (let m = open.exec(css); m !== null; m = open.exec(css)) {
    let depth = 1;
    let i = open.lastIndex;
    while (depth > 0 && i < css.length) {
      depth += css[i] === "{" ? 1 : css[i] === "}" ? -1 : 0;
      i++;
    }
    found.push(css.slice(open.lastIndex, i - 1));
  }
  return found;
}

function hueOf(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b);
  const d = max - Math.min(r, g, b);
  if (d === 0) return -1;
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}

const outsideTokens = css.replace(/(?:^|\n):root[^{]*\{[^}]*\}/g, "").replace(/(?:^|\n)(?::root)?\[data-theme="light"\][^{]*\{[^}]*\}/g, "");

describe("style tokens (docs/30 section 3.6)", () => {
  const dark = blocks(":root")[0] ?? "";

  it("defines every approved dark value exactly", () => {
    for (const [name, value] of Object.entries({
      bg: "#0c0c0d", chart: "#101011", surface: "#151516", well: "#1e1e20", raised: "#29292c", text: "#f3f3f1", muted: "#a6a6ab",
      ink: "#f3f3f1", "on-ink": "#0c0c0d", up: "#4fd1a1", "on-up": "#06231a", down: "#ff8a7a", wait: "#e8b954",
    })) {
      expect(dark, name).toMatch(new RegExp(`--${name}:\\s*${value}\\b`, "i"));
    }
    expect(dark).toMatch(/--line:\s*rgba\(255,\s*255,\s*255,\s*0\.08\)/);
    expect(dark).toMatch(/--line-strong:\s*rgba\(255,\s*255,\s*255,\s*0\.15\)/);
  });

  it("uses only approved colours in the dark token block", () => {
    const allowed = new Set([
      ...APPROVED,
      "rgba(255,255,255,0.08)", "rgba(255,255,255,0.15)",
      "rgb(000/30%)", "rgb(000/22%)",
    ]);
    const colours = dark.match(/#[0-9a-f]{3,8}\b|\b(?:rgba?|hsla?)\([^)]*\)/gi) ?? [];
    expect(colours).toHaveLength(17);
    for (const colour of colours) expect(allowed.has(colour.toLowerCase().replace(/\s/g, "")), colour).toBe(true);
  });

  it("has no blue anywhere, in the tokens or in the light theme", () => {
    for (const hex of css.match(/#[0-9a-f]{6}\b/gi) ?? []) {
      const hue = hueOf(hex);
      const sat = Math.max(...[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))) - Math.min(...[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)));
      expect(hue >= 180 && hue <= 280 && sat > 24, `${hex} is blue`).toBe(false);
    }
    expect(css.replace(/\/\*[\s\S]*?\*\//g, "")).not.toMatch(/\b(?:blue|royalblue|dodgerblue|navy|indigo|cyan)\b/i);
    const neutralRgb = new Set([
      "rgba(255,255,255,0.08)", "rgba(255,255,255,0.15)",
      "rgb(000/30%)", "rgb(000/22%)", "rgb(212120/8%)", "rgb(212120/6%)",
    ]);
    for (const colour of css.match(/\b(?:rgba?|hsla?)\([^)]*\)/gi) ?? []) {
      expect(neutralRgb.has(colour.toLowerCase().replace(/\s/g, "")), colour).toBe(true);
    }
  });

  it("hardcodes no colour outside the token blocks and has no var() fallback colour", () => {
    expect(outsideTokens.match(/#[0-9a-f]{3,8}\b/gi) ?? []).toEqual([]);
    expect(outsideTokens.match(/\b(?:rgba?|hsla?)\(/gi) ?? []).toEqual([]);
    expect(css).not.toMatch(/var\(--[\w-]+\s*,\s*(?:#|rgb|hsl)/i);
  });

  it("self-hosts its fonts and never asks another origin for one", () => {
    expect(css).toMatch(/url\(["']?\/fonts\/Urbanist-latin\.woff2/);
    expect(css).toMatch(/url\(["']?\/fonts\/JetBrainsMono-latin\.woff2/);
    expect(css).not.toMatch(/https?:\/\//);
  });
});

describe("header at narrow widths", () => {
  it("scrolls the pill row inside its own row and never the page", () => {
    const phone = blocks("@media \\(max-width: 767px\\)").join("\n");
    expect(phone).toMatch(/\.hdr-nav\s*\{[^}]*overflow-x:\s*auto/);
    expect(phone).toMatch(/\.pill-row\s*\{[^}]*flex-wrap:\s*nowrap/);
    expect(css).toMatch(/\.shell-content\s*\{[^}]*min-width:\s*0/);
  });

  it("lets the Connections grid shrink below its contents instead of overflowing the page panel", () => {
    expect(css).toMatch(/\.connections-page\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(css).toMatch(/\.conn-card \.conn-meta\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/);
    expect(css).toMatch(/\.conn-meta \.chip-row\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.live-status dd\s*\{[^}]*overflow-wrap:\s*anywhere/);
  });
});