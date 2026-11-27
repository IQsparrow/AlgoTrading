/** A colour token from styles.css, resolved for canvas charts that cannot read CSS variables. */
export function cssColor(token: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}

export type Theme = "dark" | "light";

export const THEME_KEY = "algo.theme";

export function loadTheme(storage: Pick<Storage, "getItem">): Theme {
  return storage.getItem(THEME_KEY) === "light" ? "light" : "dark";
}

export function saveTheme(storage: Pick<Storage, "setItem">, theme: Theme): void {
  storage.setItem(THEME_KEY, theme);
}

/** The dark Midnight tokens are the default; the light set applies under data-theme="light". */
export function applyTheme(root: HTMLElement, theme: Theme): void {
  if (theme === "light") root.setAttribute("data-theme", "light");
  else root.removeAttribute("data-theme");
}
