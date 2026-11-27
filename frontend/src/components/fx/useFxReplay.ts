import { useCallback, useEffect, useRef, useState } from "react";
import { listFxCandles, type FxCandleRow } from "../../api/fx";
import type { Timeframe } from "../../api/types";
import { errorText } from "../../lib/connections";
import { cursorSeconds, mergeRows, rowsUpTo } from "../../lib/fx";
import { nextBarFromIso, replayIntervalMs, type ReplaySpeed } from "../../lib/replay";

/**
 * Bar replay for one Forex pair and timeframe. The replay keeps its own rows: it asks the API only for
 * bars up to the cursor, one bar per step, so a later bar is never held, drawn or quoted.
 */
export function useFxReplay(pairId: string, timeframe: Timeframe) {
  const [active, setActive] = useState(false);
  const [rows, setRows] = useState<FxCandleRow[]>([]);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<ReplaySpeed>(1);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const rowsRef = useRef(rows);
  rowsRef.current = rows;
  const busyRef = useRef(false);
  const run = useRef(0);

  // A new pair or timeframe ends the replay and drops any request still on its way.
  useEffect(() => {
    run.current += 1;
    busyRef.current = false;
    setBusy(false);
    setActive(false);
    setPlaying(false);
    setRows([]);
    setMessage("");
  }, [pairId, timeframe]);

  const start = useCallback(async (date: string) => {
    const mine = ++run.current;
    busyRef.current = true;
    setBusy(true);
    setPlaying(false);
    setMessage("");
    try {
      const [first] = await listFxCandles(pairId, timeframe, { from: `${date}T00:00:00Z`, limit: 1 });
      if (mine !== run.current) return;
      if (!first) {
        setMessage(`No bars on or after ${date} (UTC)`);
        return;
      }
      const history = await listFxCandles(pairId, timeframe, { to: new Date(Date.parse(first[0])).toISOString() });
      if (mine !== run.current) return;
      const cursor = cursorSeconds([first]);
      setRows(cursor === null ? [first] : rowsUpTo(history, cursor));
      setActive(true);
    } catch (err) {
      if (mine === run.current) setMessage(errorText(err));
    } finally {
      if (mine === run.current) {
        busyRef.current = false;
        setBusy(false);
      }
    }
  }, [pairId, timeframe]);

  const forward = useCallback(async () => {
    const cursor = cursorSeconds(rowsRef.current);
    if (cursor === null || busyRef.current) return;
    const mine = run.current;
    busyRef.current = true;
    setBusy(true);
    try {
      const next = await listFxCandles(pairId, timeframe, { from: nextBarFromIso(cursor), limit: 1 });
      if (mine !== run.current) return;
      if (next.length === 0) {
        setPlaying(false);
        setMessage("End of available data");
        return;
      }
      setRows((prev) => mergeRows(prev, next.slice(0, 1)));
    } catch (err) {
      if (mine === run.current) {
        setPlaying(false);
        setMessage(errorText(err));
      }
    } finally {
      if (mine === run.current) {
        busyRef.current = false;
        setBusy(false);
      }
    }
  }, [pairId, timeframe]);

  const back = useCallback(() => {
    if (busyRef.current) return;
    setMessage("");
    setRows((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev));
  }, []);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => void forward(), replayIntervalMs(speed));
    return () => window.clearInterval(timer);
  }, [playing, speed, forward]);

  const exit = useCallback(() => {
    run.current += 1;
    busyRef.current = false;
    setBusy(false);
    setActive(false);
    setPlaying(false);
    setRows([]);
    setMessage("");
  }, []);

  const togglePlay = useCallback(() => setPlaying((p) => !p), []);

  return { active, rows, playing, speed, setSpeed, busy, message, start, forward, back, togglePlay, exit };
}
