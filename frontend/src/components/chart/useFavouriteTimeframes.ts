import { useEffect, useState } from "react";
import type { ChartTimeframe } from "../../api/types";
import { loadFavourites, saveFavourites, toggleFavourite } from "../../lib/chartTimeframes";

const listeners = new Set<(codes: ChartTimeframe[]) => void>();

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** The starred timeframes, shared by every chart pane in this browser. */
export function useFavouriteTimeframes(): { favourites: ChartTimeframe[]; toggle: (code: ChartTimeframe) => void } {
  const [favourites, setFavourites] = useState<ChartTimeframe[]>(() => loadFavourites(storage()));
  useEffect(() => {
    listeners.add(setFavourites);
    return () => {
      listeners.delete(setFavourites);
    };
  }, []);
  function toggle(code: ChartTimeframe) {
    const next = toggleFavourite(loadFavourites(storage()), code);
    saveFavourites(storage(), next);
    for (const listener of listeners) listener(next);
  }
  return { favourites, toggle };
}
