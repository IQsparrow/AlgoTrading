import { describe, expect, it } from "vitest";
import { THEME_KEY, applyTheme, loadTheme, saveTheme } from "./theme";

describe("theme", () => {
  it("defaults to dark and reads only a saved light", () => {
    const read = (value: string | null) => ({ getItem: () => value });
    expect(loadTheme(read(null))).toBe("dark");
    expect(loadTheme(read("nonsense"))).toBe("dark");
    expect(loadTheme(read("light"))).toBe("light");
  });
  it("saves under the theme key", () => {
    const seen: string[] = [];
    saveTheme({ setItem: (k, v) => seen.push(`${k}=${v}`) }, "light");
    expect(seen).toEqual([`${THEME_KEY}=light`]);
  });
  it("sets data-theme for light and removes it for dark", () => {
    const attrs = new Map<string, string>();
    const root = { setAttribute: (k: string, v: string) => attrs.set(k, v), removeAttribute: (k: string) => attrs.delete(k) } as unknown as HTMLElement;
    applyTheme(root, "light");
    expect(attrs.get("data-theme")).toBe("light");
    applyTheme(root, "dark");
    expect(attrs.has("data-theme")).toBe(false);
  });
});
