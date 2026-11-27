/** A colour token from styles.css, resolved for canvas charts that cannot read CSS variables. */
export function cssColor(token: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(token).trim();
}
