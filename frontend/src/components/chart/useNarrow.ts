import { useEffect, useState } from "react";

/** Phone widths (docs/30 section 3.5: the 768 px breakpoint). */
export const NARROW_QUERY = "(max-width: 767px)";

export function isNarrow(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(NARROW_QUERY).matches;
}

/** True on a phone-width screen; follows the window as it changes. */
export function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(isNarrow);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia(NARROW_QUERY);
    const onChange = () => setNarrow(query.matches);
    query.addEventListener("change", onChange);
    window.addEventListener("resize", onChange);
    return () => {
      query.removeEventListener("change", onChange);
      window.removeEventListener("resize", onChange);
    };
  }, []);
  return narrow;
}
