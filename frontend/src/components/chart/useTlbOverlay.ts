import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import type { Mt5TlbOverlay, Mt5TlbParams } from "../../api/mt5";
import { checkTlb, checkTlbRange, tlbWindow, type TlbSettings } from "../../lib/mt5Tlb";

export interface TlbRequest extends Mt5TlbParams {
  to: string;
  from?: string;
  bars: number;
}

/**
 * The Trendline Breaker overlay from the server, for any chart. `cursor` is the time of the last bar on screen,
 * so in a replay the model sees nothing from later bars; `barCount` is how many bars are loaded, so the lines
 * cover all of them, oldest to newest. It reads again when the series (`seriesKey`), the cursor, the loaded
 * bars or the settings change, and drops an answer that arrived after they changed.
 */
export function useTlbOverlay(seriesKey: string, cursor: string, barCount: number, settings: TlbSettings, read: (request: TlbRequest) => Promise<Mt5TlbOverlay>) {
  const [overlay, setOverlay] = useState<Mt5TlbOverlay | null>(null);
  const [error, setError] = useState("");
  const { on, from, to } = settings;
  const params: Mt5TlbParams = {
    swing_length: settings.swing_length, retest_bars: settings.retest_bars, direction: settings.direction,
    stop_buffer_ticks: settings.stop_buffer_ticks, risk_reward: settings.risk_reward, max_bars_in_trade: settings.max_bars_in_trade,
  };
  const paramsKey = JSON.stringify(params);
  const window = cursor === "" ? null : tlbWindow({ from, to }, cursor, barCount);
  const windowKey = window === null ? "" : `${window.to}|${window.from ?? ""}|${window.bars}`;

  useEffect(() => {
    const refused = checkTlb(params) ?? checkTlbRange({ from, to });
    if (!on || seriesKey === "" || window === null || refused !== null) {
      setOverlay(null);
      setError(on && refused !== null ? refused : "");
      return;
    }
    let active = true;
    read({ ...params, ...window })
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
    // `paramsKey` and `windowKey` stand for the settings and the bars asked for; `read` is rebuilt every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesKey, on, paramsKey, windowKey]);

  return { overlay, error };
}
