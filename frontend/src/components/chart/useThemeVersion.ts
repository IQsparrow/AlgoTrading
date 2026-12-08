import { useEffect, useState } from "react";

/**
 * A number that changes whenever the page theme changes (Settings sets data-theme on the root element).
 * Canvas charts cannot read CSS variables, so they re-read the tokens when it changes.
 */
export function useThemeVersion(): number {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() => setVersion((v) => v + 1));
    observer.observe(root, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
    return () => observer.disconnect();
  }, []);
  return version;
}
