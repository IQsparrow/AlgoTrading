import { useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { getInstrumentQuote } from "../api/market";
import type { QuoteCell } from "../lib/brokerSession";

/** Watch-list quotes refresh this often while the screen is visible. */
export const QUOTE_POLL_MS = 2000;

/**
 * Polls GET /instruments/{id}/quote for each id every QUOTE_POLL_MS while `enabled`, the page is visible and the
 * caller is mounted. A hidden tab stops polling and starts again when shown. A failed read clears that row's price
 * (a dash, never an old number shown as current) and keeps the server's message for the row note.
 */
export function useInstrumentQuotes(ids: string[], enabled: boolean): Record<string, QuoteCell> {
  const [cells, setCells] = useState<Record<string, QuoteCell>>({});
  const key = ids.join("|");

  useEffect(() => {
    if (!enabled || key === "") {
      setCells({});
      return;
    }
    const list = key.split("|");
    let active = true;
    let inFlight = false;
    let timer: number | null = null;

    const poll = async () => {
      if (inFlight || document.visibilityState === "hidden") return;
      inFlight = true;
      const results = await Promise.all(list.map(async (id): Promise<[string, QuoteCell]> => {
        try {
          return [id, { quote: await getInstrumentQuote(id), error: null }];
        } catch (err) {
          return [id, { quote: null, error: errorMessage(err) }];
        }
      }));
      inFlight = false;
      if (active) setCells(Object.fromEntries(results));
    };
    const start = () => {
      if (timer !== null) return;
      void poll();
      timer = window.setInterval(() => void poll(), QUOTE_POLL_MS);
    };
    const stop = () => {
      if (timer !== null) window.clearInterval(timer);
      timer = null;
    };
    const onVisibility = () => (document.visibilityState === "hidden" ? stop() : start());

    if (document.visibilityState !== "hidden") start();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      active = false;
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [key, enabled]);

  return cells;
}
