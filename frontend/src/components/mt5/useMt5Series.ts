import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Candles, type Mt5Timeframe } from "../../api/mt5";
import { mergeBars, type Bar } from "../../lib/candles";
import { candlesToBars, closedOnly, defaultSpanSeconds, isoSeconds, TF_SECONDS } from "../../lib/mt5Chart";
import { Cancelled, runHistoryRequest, type Control, type Progress } from "../../lib/mt5History";

/** Bars asked for in one read of the store. */
export const PAGE_BARS = 1500;
const OLDER_BARS = 1000;
/** How many empty windows are tried before the chart says there is no older history. */
const MAX_EMPTY_WINDOWS = 4;
/** How often the chart checks whether a new bar has closed. */
const CLOSE_CHECK_MS = 5000;

export interface Series {
  /** Closed bars from the store, ascending. */
  bars: Bar[];
  loading: boolean;
  /** The server's or the bridge's own words about the last failure. */
  error: string | null;
  /** The history request in progress, if any. */
  progress: Progress | null;
  /** No older history exists on the broker for this symbol. */
  exhausted: boolean;
  loadEarlier: () => void;
  reload: () => void;
  /** Make sure bars exist in [from, to] (UTC seconds): reads the store, then asks the bridge if it is empty. */
  ensure: (fromSec: number, toSec: number) => Promise<void>;
  fetchRange: (range: { from?: string; to?: string; limit?: number }) => Promise<Bar[]>;
}

interface Options {
  connectionId: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  /** True while replaying: nothing new is loaded or appended behind the replay. */
  paused: boolean;
  now?: () => number;
}

/**
 * Closed bars of one broker symbol and timeframe. It reads the stored bars; when the visible range has
 * none, it creates a history request, shows its progress and loads the bars when it is done. History
 * requests run one at a time (the server allows one per connection).
 */
export function useMt5Series({ connectionId, symbol, timeframe, paused, now = Date.now }: Options): Series {
  const [bars, setBars] = useState<Bar[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [exhausted, setExhausted] = useState(false);
  const barsRef = useRef<Bar[]>([]);
  barsRef.current = bars;
  const control = useRef<Control>({ cancelled: false });
  const queue = useRef<Promise<void>>(Promise.resolve());
  const earlierBusy = useRef(false);
  const exhaustedRef = useRef(false);
  const lastCatchUp = useRef(0);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  const period = TF_SECONDS[timeframe];

  const fetchRange = useCallback(
    async (range: { from?: string; to?: string; limit?: number }): Promise<Bar[]> =>
      candlesToBars(await getMt5Candles(connectionId, { symbol, timeframe, ...range })),
    [connectionId, symbol, timeframe],
  );

  /** One history request; serialised so two never race, and cancelled with the chart. */
  const history = useCallback(
    (fromSec: number, toSec: number): Promise<{ received: number }> => {
      const mine = control.current;
      const job = queue.current.then(async () => {
        if (mine.cancelled) throw new Cancelled();
        const done = await runHistoryRequest(
          connectionId,
          { symbol, timeframe, from: isoSeconds(fromSec), to: isoSeconds(toSec) },
          mine,
          (p) => {
            if (!mine.cancelled) setProgress(p);
          },
        );
        return { received: done.bars_received };
      });
      queue.current = job.then(() => undefined, () => undefined);
      return job.finally(() => {
        if (!mine.cancelled) setProgress(null);
      });
    },
    [connectionId, symbol, timeframe],
  );

  const ensure = useCallback(
    async (fromSec: number, toSec: number): Promise<void> => {
      const have = await fetchRange({ from: isoSeconds(fromSec), to: isoSeconds(toSec), limit: 1 });
      if (have.length > 0) return;
      await history(fromSec, toSec);
    },
    [fetchRange, history],
  );

  const guard = useCallback(async (work: () => Promise<void>) => {
    const mine = control.current;
    try {
      await work();
    } catch (err) {
      if (err instanceof Cancelled || mine.cancelled) return;
      setError(errorMessage(err));
    }
  }, []);

  /** Bring the newest bars up to date: ask the bridge for what closed since the last stored bar. */
  const catchUp = useCallback(async () => {
    const mine = control.current;
    const nowSec = Math.floor(now() / 1000);
    const last = barsRef.current[barsRef.current.length - 1];
    const stale = last === undefined || last.time + 2 * period <= nowSec;
    if (!stale || nowSec - lastCatchUp.current < period) return;
    lastCatchUp.current = nowSec;
    const span = defaultSpanSeconds(timeframe);
    const from = last === undefined ? nowSec - span : Math.max(last.time + period, nowSec - span);
    await history(from, nowSec);
    if (mine.cancelled) return;
    const fresh = await fetchRange(last === undefined ? { limit: PAGE_BARS } : { from: isoSeconds(last.time + period), limit: PAGE_BARS });
    if (mine.cancelled) return;
    setBars((prev) => mergeBars(prev, closedOnly(fresh, timeframe, nowSec)));
    setError(null);
  }, [fetchRange, history, now, period, timeframe]);

  const reload = useCallback(() => {
    control.current.cancelled = true;
    const mine: Control = { cancelled: false };
    control.current = mine;
    queue.current = Promise.resolve();
    earlierBusy.current = false;
    exhaustedRef.current = false;
    lastCatchUp.current = 0;
    setBars([]);
    barsRef.current = [];
    setExhausted(false);
    setError(null);
    setProgress(null);
    if (symbol === "") {
      setLoading(false);
      return;
    }
    setLoading(true);
    void (async () => {
      try {
        const first = await fetchRange({ limit: PAGE_BARS });
        if (mine.cancelled) return;
        const closed = closedOnly(first, timeframe, Math.floor(now() / 1000));
        setBars(closed);
        barsRef.current = closed;
        setLoading(false);
        if (!pausedRef.current) await catchUp();
      } catch (err) {
        if (!(err instanceof Cancelled) && !mine.cancelled) setError(errorMessage(err));
      } finally {
        if (!mine.cancelled) setLoading(false);
      }
    })();
  }, [catchUp, fetchRange, now, symbol, timeframe]);

  useEffect(() => {
    reload();
    return () => {
      control.current.cancelled = true;
    };
    // A new connection, symbol or timeframe starts over.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, symbol, timeframe]);

  // A bar closes now and then: fetch it, unless the chart is replaying.
  useEffect(() => {
    if (symbol === "" || paused) return;
    const timer = window.setInterval(() => void guard(catchUp), CLOSE_CHECK_MS);
    return () => window.clearInterval(timer);
  }, [catchUp, guard, paused, symbol]);

  const loadEarlier = useCallback(() => {
    if (pausedRef.current || earlierBusy.current || exhaustedRef.current) return;
    const first = barsRef.current[0];
    if (!first) return;
    const mine = control.current;
    earlierBusy.current = true;
    void guard(async () => {
      try {
        let end = first.time - 1;
        let older = await fetchRange({ to: isoSeconds(end), limit: OLDER_BARS });
        for (let attempt = 0; older.length === 0 && attempt < MAX_EMPTY_WINDOWS; attempt += 1) {
          const from = end - defaultSpanSeconds(timeframe);
          await history(from, end);
          if (mine.cancelled) return;
          older = await fetchRange({ to: isoSeconds(end), limit: OLDER_BARS });
          end = from - 1;
        }
        if (mine.cancelled) return;
        if (older.length === 0) {
          exhaustedRef.current = true;
          setExhausted(true);
          return;
        }
        setBars((prev) => mergeBars(older, prev));
      } finally {
        earlierBusy.current = false;
      }
    });
  }, [fetchRange, guard, history, timeframe]);

  return { bars, loading, error, progress, exhausted, loadEarlier, reload, ensure, fetchRange };
}
