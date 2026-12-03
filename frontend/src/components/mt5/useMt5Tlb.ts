import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Tlb, type Mt5Timeframe, type Mt5TlbOverlay } from "../../api/mt5";
import { checkTlb, tlbQuery, type TlbSettings } from "../../lib/mt5Tlb";

/**
 * The Trendline Breaker overlay from the server. `cursor` is the time of the last bar on screen, so in a
 * replay the model sees nothing from later bars. It reads again when the cursor, symbol, timeframe or
 * settings change, and drops an answer that arrived after they changed.
 */
export function useMt5Tlb(connectionId: string, symbol: string, timeframe: Mt5Timeframe, cursor: string, settings: TlbSettings) {
  const [overlay, setOverlay] = useState<Mt5TlbOverlay | null>(null);
  const [error, setError] = useState("");
  const { on, ...params } = settings;
  const paramsKey = JSON.stringify(params);

  useEffect(() => {
    const refused = checkTlb(params);
    if (!on || symbol === "" || cursor === "" || refused !== null) {
      setOverlay(null);
      setError(on && refused !== null ? refused : "");
      return;
    }
    let active = true;
    getMt5Tlb(connectionId, { ...tlbQuery(params, symbol, timeframe), to: cursor })
      .then((next) => {
        if (!active) return;
        setOverlay(next);
        setError("");
      })
      .catch((err) => {
        if (!active) return;
        setOverlay(null);
        setError(errorMessage(err));
      });
    return () => {
      active = false;
    };
    // `paramsKey` stands for the settings.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, symbol, timeframe, cursor, on, paramsKey]);

  return { overlay, error };
}
