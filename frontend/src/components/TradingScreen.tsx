import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import { fetchIndicator } from "../api/indicators";
import { fetchSignals } from "../api/strategies";
import type {
  CandleRow,
  IndicatorResponse,
  Instrument,
  LiveResponse,
  StrategySignal,
  Timeframe,
} from "../api/types";
import {
  formatIst,
  istDateEndIso,
  istDateStartIso,
  isIntraday,
  mergeBars,
  timeframeSeconds,
  type Bar,
} from "../lib/candles";
import { formatAsOf, sourceLabel } from "../lib/market";
import {
  buildOverlays,
  buildPane,
  OVERLAYS,
  PANES,
  type PaneDef,
} from "../lib/indicators";
import { nextBarFromIso, replayIntervalMs, stepBackBars, type ReplaySpeed } from "../lib/replay";
import { buildSignalMarkers } from "../lib/signals";
import { displayBars } from "../lib/chartPresentation";
import { PanelLeft, PanelRight, LayoutGrid, Search } from "lucide-react";
import { drawingsKey, loadDrawings, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";
import { Button } from "./ui/Button";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";
import { Money } from "./ui/Money";
import { ChartContextRail } from "./ChartContextRail";
import { ChartPanel, type ChartView } from "./ChartPanel";
import { IndicatorBar } from "./IndicatorBar";
import { DrawingToolbar } from "./DrawingToolbar";
import { IngestPanel } from "./IngestPanel";
import { ReplayBar } from "./ReplayBar";
import { StrategyBar, type StrategyPick } from "./StrategyBar";
import { Toolbar } from "./Toolbar";
import { Watchlist } from "./Watchlist";

const PAGE_SIZE = 500;
const LIVE_LIMIT = 300;
export const LIVE_POLL_MS = 3000;

type Mode = "latest" | "history";

interface LiveMeta {
  marketOpen: boolean;
  dataSources: string[];
  asOf: string;
}

/** Backward window ending at `end` (UTC seconds); `end` is the last instant included. */
interface HistoryWindow {
  end: number;
}

function fetchCandles(
  instrumentId: string,
  timeframe: Timeframe,
  extra: Record<string, string> = {},
): Promise<Bar[]> {
  const params = new URLSearchParams({
    instrument_id: instrumentId,
    timeframe,
    limit: String(PAGE_SIZE),
    ...extra,
  });
  return apiRequest<CandleRow[]>(`/api/v1/candles?${params.toString()}`).then(displayBars);
}

export function TradingScreen({ role = null }: { role?: string | null }) {
  const [watchlistOpen, setWatchlistOpen] = useState(true);
  const [searchSignal, setSearchSignal] = useState(0);
  const [contextOpen, setContextOpen] = useState(false);
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [timeframe, setTimeframe] = useState<Timeframe>("1d");
  const [mode, setMode] = useState<Mode>("latest");
  const [bars, setBars] = useState<Bar[]>([]);
  const [view, setView] = useState<ChartView>({ key: 0 });
  const [live, setLive] = useState<LiveMeta | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [strategyPick, setStrategyPick] = useState<StrategyPick | null>(null);
  const [signals, setSignals] = useState<StrategySignal[]>([]);
  // Overlay ids currently drawn on the price pane.
  const [enabledOverlays, setEnabledOverlays] = useState<string[]>([]);
  const [paneId, setPaneId] = useState<PaneDef["id"] | null>(null);
  // Indicator responses keyed by overlay id, or `pane:<id>` for the oscillator.
  const [indicatorData, setIndicatorData] = useState<Record<string, IndicatorResponse>>({});
  const [replay, setReplay] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [replaySpeed, setReplaySpeed] = useState<ReplaySpeed>(1);
  // Timeframe for price-pane overlays; null draws them on the chart's own timeframe.
  const [overlayTf, setOverlayTf] = useState<Timeframe | null>(null);
  const [stepping, setStepping] = useState(false);

  // Right-edge bar time (UTC seconds) of the visible range; anchors timeframe switches while browsing history.
  const anchorRef = useRef<number | null>(null);
  const modeRef = useRef<Mode>("latest");
  // Bumped on every full reload so stale responses are dropped.
  const requestSeq = useRef(0);
  const earlierInFlight = useRef(false);
  const historyExhausted = useRef(false);
  // Replay steps read the latest bars without waiting for a re-render.
  const barsRef = useRef<Bar[]>([]);
  const replayBusy = useRef(false);
  barsRef.current = bars;

  const instrumentId = instrument?.id ?? "";

  const loadWindow = useCallback(async (id: string, tf: Timeframe, range: HistoryWindow | null) => {
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setStatus("Loading...");
    setError(null);
    const nextMode: Mode = range === null ? "latest" : "history";
    try {
      const extra: Record<string, string> =
        range === null ? {} : { to: new Date(range.end * 1000).toISOString() };
      const next = await fetchCandles(id, tf, extra);
      if (seq !== requestSeq.current) {
        return;
      }
      modeRef.current = nextMode;
      setMode(nextMode);
      setBars(next);
      // The window ends at `end`, so that is the right edge of the view.
      setView((prev) => ({ key: prev.key + 1, time: range?.end, align: "end" }));
      setStatus(next.length > 0 ? "" : "No bars for this series yet.");
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(errorMessage(err));
        setStatus("");
      }
    }
  }, []);

  function selectInstrument(next: Instrument) {
    if (next.id === instrument?.id) {
      return;
    }
    anchorRef.current = null;
    setInstrument(next);
    setLive(null);
    setBars([]);
    setIndicatorData({});
    setReplay(false);
    setPlaying(false);
    void loadWindow(next.id, timeframe, null);
  }

  function changeTimeframe(tf: Timeframe) {
    if (tf === timeframe || !instrument) {
      return;
    }
    setTimeframe(tf);
    setReplay(false);
    setPlaying(false);
    // The anchor is a bar of the current timeframe; extend it to that bar's close so the new window keeps the whole period.
    const anchor = anchorRef.current;
    const range: HistoryWindow | null =
      modeRef.current === "latest" || anchor === null
        ? null
        : { end: anchor + timeframeSeconds(timeframe) - 1 };
    void loadWindow(instrument.id, tf, range);
  }

  function goToLatest() {
    if (!instrument) {
      return;
    }
    setReplay(false);
    setPlaying(false);
    anchorRef.current = null;
    void loadWindow(instrument.id, timeframe, null);
  }

  async function goToDate(date: string) {
    if (!instrument) {
      return;
    }
    setReplay(false);
    setPlaying(false);
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setStatus("Loading...");
    setError(null);
    try {
      // Window ends at the chosen IST day, so a date after the data falls back to the newest bars.
      const next = await fetchCandles(instrument.id, timeframe, { to: istDateEndIso(date) });
      if (seq !== requestSeq.current) {
        return;
      }
      const last = next[next.length - 1];
      modeRef.current = "history";
      setMode("history");
      setBars(next);
      anchorRef.current = last?.time ?? null;
      setView((prev) => ({ key: prev.key + 1, time: last?.time, align: "end" }));
      setStatus(next.length > 0 ? `${next.length} bars up to ${date} (IST)` : `No bars up to ${date}`);
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(errorMessage(err));
        setStatus("");
      }
    }
  }

  /** Replay starts at the first bar on or after the chosen IST day; bars after it are never fetched. */
  async function startReplay(date: string) {
    if (!instrument) {
      return;
    }
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setPlaying(false);
    setStatus("Loading...");
    setError(null);
    try {
      const [first] = await fetchCandles(instrument.id, timeframe, {
        from: istDateStartIso(date),
        limit: "1",
      });
      if (seq !== requestSeq.current) {
        return;
      }
      if (!first) {
        setStatus(`No bars on or after ${date}`);
        return;
      }
      const history = await fetchCandles(instrument.id, timeframe, {
        to: new Date(first.time * 1000).toISOString(),
      });
      if (seq !== requestSeq.current) {
        return;
      }
      const cursor = history[history.length - 1];
      modeRef.current = "history";
      setMode("history");
      anchorRef.current = cursor.time;
      setBars(history);
      setReplay(true);
      setView((prev) => ({ key: prev.key + 1, time: cursor.time, align: "end" }));
      setStatus(`Replay started at ${formatIst(cursor.time, isIntraday(timeframe))}`);
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(errorMessage(err));
        setStatus("");
      }
    }
  }

  function exitReplay() {
    setReplay(false);
    setPlaying(false);
    anchorRef.current = null;
    void loadWindow(instrumentId, timeframe, null);
  }

  const stepBack = useCallback(() => {
    if (replayBusy.current) {
      return;
    }
    setBars((prev) => stepBackBars(prev));
  }, []);

  /** Reveals one more bar. Fetches exactly the bar after the cursor, never later ones. */
  const stepForward = useCallback(async (): Promise<void> => {
    const last = barsRef.current[barsRef.current.length - 1];
    if (!instrument || !last || replayBusy.current) {
      return;
    }
    replayBusy.current = true;
    setStepping(true);
    try {
      const next = await fetchCandles(instrument.id, timeframe, {
        from: nextBarFromIso(last.time),
        limit: "1",
      });
      if (next.length === 0) {
        setPlaying(false);
        setStatus("End of available data");
        return;
      }
      setBars((prev) => mergeBars(prev, next));
    } catch (err) {
      setPlaying(false);
      setError(errorMessage(err));
    } finally {
      replayBusy.current = false;
      setStepping(false);
    }
  }, [instrument, timeframe]);

  // Auto-advance while playing.
  useEffect(() => {
    if (!playing) {
      return;
    }
    const timer = window.setInterval(() => {
      void stepForward();
    }, replayIntervalMs(replaySpeed));
    return () => window.clearInterval(timer);
  }, [playing, replaySpeed, stepForward]);

  // Keyboard: Left/Right step, Space play/pause. Ignored while typing in a form control.
  useEffect(() => {
    if (!replay) {
      return;
    }
    const onKey = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        return;
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        void stepForward();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        stepBack();
      } else if (event.key === " ") {
        event.preventDefault();
        setPlaying((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [replay, stepForward, stepBack]);

  const loadEarlier = useCallback(async () => {
    if (!instrument || earlierInFlight.current || historyExhausted.current || bars.length === 0) {
      return;
    }
    earlierInFlight.current = true;
    const seq = requestSeq.current;
    const first = bars[0].time;
    try {
      const older = await fetchCandles(instrument.id, timeframe, {
        to: new Date((first - 1) * 1000).toISOString(),
      });
      if (seq !== requestSeq.current) {
        return;
      }
      if (older.length === 0) {
        historyExhausted.current = true;
        return;
      }
      setBars((prev) => mergeBars(prev, older));
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(errorMessage(err));
      }
    } finally {
      earlierInFlight.current = false;
    }
  }, [bars, instrument, timeframe]);

  // Live feed: poll the latest bars while showing the live edge. The backend advances the
  // synthetic series in real time during session hours and returns the newest bars.
  useEffect(() => {
    if (!instrumentId || mode !== "latest" || replay) {
      return;
    }
    let cancelled = false;
    const params = new URLSearchParams({
      instrument_id: instrumentId,
      timeframe,
      limit: String(LIVE_LIMIT),
    });

    const poll = async () => {
      try {
        const res = await apiRequest<LiveResponse>(`/api/v1/live/candles?${params.toString()}`);
        if (cancelled) {
          return;
        }
        const incoming = displayBars(res.rows);
        setBars((prev) => mergeBars(prev, incoming));
        setLive({ marketOpen: res.market_open, dataSources: res.data_sources, asOf: res.as_of });
        setError(null);
      } catch (err) {
        if (!cancelled) {
          setError(errorMessage(err));
        }
      }
    };

    void poll();
    const timer = window.setInterval(() => {
      void poll();
    }, LIVE_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [instrumentId, timeframe, mode, replay]);

  // Indicator data is computed up to the last loaded bar (the replay cursor when replaying),
  // so no bar after the cursor reaches the server. Refetch when the cursor or inputs change.
  const last = bars[bars.length - 1];
  const cursorIso = last ? new Date(last.time * 1000).toISOString() : undefined;
  const cursorClose = last?.close;
  // Overlay timeframe applies only when it is higher than the chart's; otherwise it is ignored.
  const htf = overlayTf && timeframeSeconds(overlayTf) > timeframeSeconds(timeframe) ? overlayTf : null;
  useEffect(() => {
    if (!instrumentId || !cursorIso) {
      setIndicatorData({});
      return;
    }
    const wanted: Array<{ key: string; name: string; query: Record<string, string>; timeframe: Timeframe }> = [
      ...OVERLAYS.filter((o) => enabledOverlays.includes(o.id)).map((o) => ({
        key: o.id,
        name: o.name,
        query: o.query,
        timeframe: htf ?? timeframe,
      })),
      ...PANES.filter((p) => p.id === paneId).map((p) => ({
        key: `pane:${p.id}`,
        name: p.name,
        query: p.query,
        timeframe,
      })),
    ];
    let cancelled = false;
    void Promise.all(
      wanted.map((w) =>
        fetchIndicator(instrumentId, w.timeframe, w.name, w.query, cursorIso).then(
          (res) => [w.key, res] as const,
        ),
      ),
    )
      .then((entries) => {
        if (!cancelled) {
          setIndicatorData(Object.fromEntries(entries));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(errorMessage(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [instrumentId, timeframe, htf, enabledOverlays, paneId, cursorIso, cursorClose]);

  const overlays = useMemo(
    () => buildOverlays(enabledOverlays, indicatorData, bars, timeframe),
    [enabledOverlays, indicatorData, bars, timeframe],
  );
  const pane = useMemo(
    () => buildPane(paneId, paneId ? indicatorData[`pane:${paneId}`] : undefined, bars),
    [paneId, indicatorData, bars],
  );

  // Strategy signals up to the replay cursor (the last loaded bar). Only fetched when the
  // strategy's timeframe matches the chart, since its signals are bar-close on that timeframe.
  useEffect(() => {
    if (!strategyPick || !instrumentId || !cursorIso || strategyPick.timeframe !== timeframe) {
      setSignals([]);
      return;
    }
    let cancelled = false;
    fetchSignals(strategyPick.strategyId, strategyPick.versionInt, instrumentId, cursorIso)
      .then((res) => {
        if (!cancelled) {
          setSignals(res.signals);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(errorMessage(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [strategyPick, instrumentId, timeframe, cursorIso]);

  const drawingsStorageKey = instrumentId ? drawingsKey(instrumentId, timeframe) : null;
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [tool, setTool] = useState<DrawingTool>("select");
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);

  // Drawings belong to one instrument and timeframe; switching either loads that series' own list.
  useEffect(() => {
    setDrawings(drawingsStorageKey ? loadDrawings(window.localStorage, drawingsStorageKey) : []);
    setSelectedDrawingId(null);
    setTool("select");
  }, [drawingsStorageKey]);

  const changeDrawings = useCallback((next: Drawing[]) => {
    setDrawings(next);
    if (drawingsStorageKey) saveDrawings(window.localStorage, drawingsStorageKey, next);
  }, [drawingsStorageKey]);

  const deleteSelected = useCallback(() => {
    if (selectedDrawingId === null) return;
    changeDrawings(drawings.filter((d) => d.id !== selectedDrawingId));
    setSelectedDrawingId(null);
  }, [changeDrawings, drawings, selectedDrawingId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      if ((event.key === "Delete" || event.key === "Backspace") && selectedDrawingId !== null) {
        event.preventDefault();
        deleteSelected();
      } else if (event.key === "Escape") {
        setTool("select");
        setSelectedDrawingId(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [deleteSelected, selectedDrawingId]);

  const signalMarkers = useMemo(() => buildSignalMarkers(signals, bars), [signals, bars]);

  const intraday = isIntraday(timeframe);
  const first = bars[0];
  const source = live ? sourceLabel(live.dataSources) : null;

  return (
    <div className={`trading chart-screen ${watchlistOpen ? "watchlist-open" : ""} ${contextOpen ? "context-open" : ""}`}>
      <div className="chart-watchlist"><Watchlist selectedId={instrumentId} onSelect={selectInstrument} focusSearchSignal={searchSignal} /></div>

      <section className="main-pane">
        <div className={`chart-toolbar-wrap ${replay ? "chart-replaying" : ""}`}>
        <div className="chart-rail-actions">
          <Button title="Search instruments" aria-label="Search instruments" onClick={() => {
            setWatchlistOpen(true);
            setSearchSignal((n) => n + 1);
          }}><Search size={18} aria-hidden="true" /></Button>
          <Button aria-label="Toggle watchlist" title="Toggle watchlist" aria-pressed={watchlistOpen}
            onClick={() => setWatchlistOpen((open) => !open)}><PanelLeft size={18} aria-hidden="true" /></Button>
          <Button aria-label="Toggle chart context" title="Toggle chart context" aria-pressed={contextOpen}
            onClick={() => setContextOpen((open) => !open)}><PanelRight size={18} aria-hidden="true" /></Button>
          <Button disabled title="Multi-chart layouts are not available yet" aria-label="Chart layout unavailable">
            <LayoutGrid size={18} aria-hidden="true" /> 1</Button>
        </div>
        <Toolbar
          instrument={instrument}
          timeframe={timeframe}
          mode={mode}
          marketOpen={live ? live.marketOpen : null}
          source={source}
          onTimeframe={changeTimeframe}
          onGoToDate={(date) => void goToDate(date)}
          onLatest={goToLatest}
        />

        <div className="chart-tools">
          <StrategyBar chartTimeframe={timeframe} onChange={setStrategyPick} />
          <IndicatorBar
            enabled={enabledOverlays}
            pane={paneId}
            chartTimeframe={timeframe}
            overlayTf={htf}
            onOverlayTf={setOverlayTf}
            onToggle={(id) =>
              setEnabledOverlays((prev) =>
                prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
              )
            }
            onPane={setPaneId}
          />
          <ReplayBar
            active={replay}
            busy={stepping}
            playing={playing}
            speed={replaySpeed}
            onSpeed={setReplaySpeed}
            cursorLabel={replay && last ? formatIst(last.time, intraday) : null}
            onStart={(date) => void startReplay(date)}
            onStep={(direction) => {
              if (direction < 0) {
                stepBack();
              } else {
                void stepForward();
              }
            }}
            onTogglePlay={() => setPlaying((p) => !p)}
            onExit={exitReplay}
          />
        </div>

        {replay && <Banner tone="warn" text="Replay · bars after the cursor are hidden" />}
        </div>

        {error && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => {
          if (instrumentId) void loadWindow(instrumentId, timeframe, mode === "history" && last ? { end: last.time } : null);
        } }} />}

        <DrawingToolbar tool={tool} hasSelection={selectedDrawingId !== null} count={drawings.length} replay={replay} onTool={setTool} onDelete={deleteSelected} />
        <div className={`chart-canvas-wrap ${pane ? "has-oscillator" : ""}`} aria-busy={status === "Loading..."}>

        <ChartPanel
          bars={bars}
          timeframe={timeframe}
          view={view}
          follow={mode === "latest" || replay}
          overlays={overlays}
          pane={pane}
          markers={signalMarkers}
          onNearStart={() => void loadEarlier()}
          onAnchorChange={(time) => {
            anchorRef.current = time;
          }}
          drawings={drawings}
          tool={tool}
          selectedDrawingId={selectedDrawingId}
          replay={replay}
          onDrawingsChange={changeDrawings}
          onSelectDrawing={setSelectedDrawingId}
          onToolChange={setTool}
        />

        {status === "Loading..." && <div className="chart-state"><span className="ui-skeleton" role="status" aria-label="Loading chart" /></div>}
        {bars.length === 0 && status !== "Loading..." && !error && <div className="chart-state">
          <EmptyState message={instrument ? "No bars for this series yet." : "Select an instrument to view its chart."} />
        </div>}
        </div>

        <div className="chart-quote-strip" aria-label="Chart quote">
          <span><span className="caption">LTP</span> {last?.closeText ? <Money value={last.closeText} /> : <span className="ui-number">--</span>}</span>
          <span title="The candle API does not provide exchange day change"><span className="caption">Day change</span> <span className="ui-number">--</span></span>
          <span title="Bid and ask are not provided in the candle response"><span className="caption">Bid / Ask</span> <span className="ui-number">-- / --</span></span>
          <span className="ui-number">{replay ? "Replay cursor" : live ? `As of ${formatAsOf(live.asOf)}` : "Data age unavailable"}</span>
        </div>

        <footer className="statusbar">
          <span>{bars.length} bars</span>
          {first && <span>from {formatIst(first.time, intraday)}</span>}
          {last && <span>last {formatIst(last.time, intraday)}</span>}
          {live && !replay && mode === "latest" && <span>as of {formatAsOf(live.asOf)}</span>}
          <span className="status-msg">{status}</span>
        </footer>

        {instrumentId && (
          <IngestPanel
            role={role}
            instrumentId={instrumentId}
            timeframe={timeframe}
            onIngested={() => {
              setReplay(false);
              setPlaying(false);
              void loadWindow(instrumentId, timeframe, null);
            }}
          />
        )}
      </section>
      <aside className="chart-context" aria-label="Chart context rail">
        <ChartContextRail signals={signals} strategyLabel={strategyPick?.label} />
      </aside>
    </div>
  );
}
