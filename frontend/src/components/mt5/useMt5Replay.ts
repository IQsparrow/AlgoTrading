import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import type { Mt5Timeframe } from "../../api/mt5";
import { mergeBars, type Bar } from "../../lib/candles";
import { defaultSpanSeconds, isoSeconds, TF_SECONDS } from "../../lib/mt5Chart";
import { Cancelled } from "../../lib/mt5History";
import { nextBarFromIso, replayIntervalMs, stepBackBars, type ReplaySpeed } from "../../lib/replay";
import { PAGE_BARS, type Series } from "./useMt5Series";

/** Replay speeds offered for broker charts. */
export const MT5_REPLAY_SPEEDS = [1, 2, 5, 10] as const;
/** Enough bars before the start bar for indicators to warm up. */
const MIN_LOOKBACK = 200;

export interface Replay {
  active: boolean;
  /** Bars up to and including the replay position. Nothing after it is held. */
  bars: Bar[];
  playing: boolean;
  speed: ReplaySpeed;
  setSpeed: (speed: ReplaySpeed) => void;
  busy: boolean;
  message: string;
  /** The replay position (last bar's open, UTC seconds), or null. */
  cursor: number | null;
  startAt: (timeSec: number) => Promise<void>;
  forward: () => Promise<void>;
  back: () => void;
  togglePlay: () => void;
  exit: () => void;
}

/**
 * Bar replay for one broker symbol and timeframe. It holds bars only up to the cursor and reads the next
 * one, alone, from the store on each step, so a later bar is never held, drawn or used by an indicator.
 * When the store has nothing after the cursor it asks the bridge for history once, then reads again.
 */
export function useMt5Replay(series: Series, timeframe: Mt5Timeframe, now: () => number = Date.now): Replay {
  const [active, setActive] = useState(false);
  const [rows, setRows] = useState<Bar[]>([]);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<ReplaySpeed>(1);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const rowsRef = useRef<Bar[]>([]);
  rowsRef.current = rows;
  const busyRef = useRef(false);
  const run = useRef(0);
  const askedAfter = useRef<number | null>(null);
  const seriesRef = useRef(series);
  seriesRef.current = series;
  const period = TF_SECONDS[timeframe];

  const reset = useCallback(() => {
    run.current += 1;
    busyRef.current = false;
    askedAfter.current = null;
    setBusy(false);
    setActive(false);
    setPlaying(false);
    setRows([]);
    rowsRef.current = [];
    setMessage("");
  }, []);

  // A new series (symbol or timeframe) ends the replay.
  useEffect(() => reset, [series.fetchRange, reset]);

  const startAt = useCallback(
    async (timeSec: number) => {
      const mine = ++run.current;
      busyRef.current = true;
      setBusy(true);
      setPlaying(false);
      setMessage("");
      const live = seriesRef.current;
      try {
        let first = await live.fetchRange({ from: isoSeconds(timeSec), limit: 1 });
        if (mine !== run.current) return;
        if (first.length === 0) {
          const nowSec = Math.floor(now() / 1000);
          await live.ensure(timeSec, Math.min(nowSec, timeSec + defaultSpanSeconds(timeframe)));
          if (mine !== run.current) return;
          first = await live.fetchRange({ from: isoSeconds(timeSec), limit: 1 });
          if (mine !== run.current) return;
        }
        if (first.length === 0) {
          setMessage("No bars from the broker on or after that time.");
          return;
        }
        const cursor = first[0].time;
        let history = await live.fetchRange({ to: isoSeconds(cursor), limit: PAGE_BARS });
        if (mine !== run.current) return;
        if (history.length < MIN_LOOKBACK) {
          await live.ensure(cursor - defaultSpanSeconds(timeframe), cursor - 1);
          if (mine !== run.current) return;
          history = await live.fetchRange({ to: isoSeconds(cursor), limit: PAGE_BARS });
          if (mine !== run.current) return;
        }
        askedAfter.current = null;
        rowsRef.current = history;
        setRows(history);
        setActive(true);
      } catch (err) {
        if (mine === run.current && !(err instanceof Cancelled)) setMessage(errorMessage(err));
      } finally {
        if (mine === run.current) {
          busyRef.current = false;
          setBusy(false);
        }
      }
    },
    [now, timeframe],
  );

  const forward = useCallback(async () => {
    const newest = rowsRef.current[rowsRef.current.length - 1];
    if (!newest || busyRef.current) return;
    const mine = run.current;
    const live = seriesRef.current;
    busyRef.current = true;
    setBusy(true);
    try {
      const read = () => live.fetchRange({ from: nextBarFromIso(newest.time), limit: 1 });
      let next = await read();
      if (mine !== run.current) return;
      if (next.length === 0 && askedAfter.current !== newest.time) {
        askedAfter.current = newest.time;
        const nowSec = Math.floor(now() / 1000);
        if (newest.time + period < nowSec) await live.ensure(newest.time + period, Math.min(nowSec, newest.time + defaultSpanSeconds(timeframe)));
        if (mine !== run.current) return;
        next = await read();
        if (mine !== run.current) return;
      }
      if (next.length === 0) {
        setPlaying(false);
        setMessage("End of available data.");
        return;
      }
      const bar = next[0];
      setRows((prev) => {
        const merged = mergeBars(prev, [bar]);
        rowsRef.current = merged;
        return merged;
      });
    } catch (err) {
      if (mine === run.current && !(err instanceof Cancelled)) {
        setPlaying(false);
        setMessage(errorMessage(err));
      }
    } finally {
      if (mine === run.current) {
        busyRef.current = false;
        setBusy(false);
      }
    }
  }, [now, period, timeframe]);

  const back = useCallback(() => {
    if (busyRef.current) return;
    setMessage("");
    setRows((prev) => {
      const next = stepBackBars(prev);
      rowsRef.current = next;
      return next;
    });
  }, []);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => void forward(), replayIntervalMs(speed));
    return () => window.clearInterval(timer);
  }, [playing, speed, forward]);

  const togglePlay = useCallback(() => setPlaying((p) => !p), []);

  return {
    active,
    bars: rows,
    playing,
    speed,
    setSpeed,
    busy,
    message,
    cursor: rows.length > 0 ? rows[rows.length - 1].time : null,
    startAt,
    forward,
    back,
    togglePlay,
    exit: reset,
  };
}
