import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Quotes, type Mt5QuoteRow } from "../../api/mt5";
import { QUOTE_POLL_MS } from "../../lib/mt5Market";

/**
 * The watch list's prices, read once a second. It polls only while `enabled` and the browser tab is
 * visible, and never has two reads in flight.
 */
export function useMt5Quotes(connectionId: string, enabled: boolean, watchKey: string) {
  const [rows, setRows] = useState<Mt5QuoteRow[] | null>(null);
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  useEffect(() => {
    if (!enabled || connectionId === "") return;
    let active = true;
    const read = async () => {
      if (inFlight.current || document.visibilityState === "hidden") return;
      inFlight.current = true;
      try {
        const next = (await getMt5Quotes(connectionId)).items;
        if (!active) return;
        setRows(next);
        setError("");
      } catch (err) {
        if (active) setError(errorMessage(err));
      } finally {
        inFlight.current = false;
      }
    };
    setRows(null);
    void read();
    const timer = window.setInterval(() => void read(), QUOTE_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [connectionId, enabled, watchKey]);

  return { rows, error };
}
