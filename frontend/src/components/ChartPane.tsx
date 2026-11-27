import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { apiRequest, errorMessage } from "../api/client";
import { fetchIndicator } from "../api/indicators";
import { fetchSignals } from "../api/strategies";
import type { CandleRow, IndicatorResponse, Instrument, LiveResponse, StrategySignal, Timeframe } from "../api/types";
import { formatIst, istDateEndIso, istDateStartIso, isIntraday, mergeBars, timeframeSeconds, type Bar } from "../lib/candles";
import { formatAsOf, sourceLabel } from "../lib/market";
import { buildOverlays, buildPane, OVERLAYS, PANES, type PaneDef } from "../lib/indicators";
import { nextBarFromIso, replayIntervalMs, stepBackBars, type ReplaySpeed } from "../lib/replay";
import { buildSignalMarkers } from "../lib/signals";
import { displayBars } from "../lib/chartPresentation";
import { announceDrawingsSaved, drawingsKey, loadDrawings, onDrawingsSaved, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";
import type { LivePollHub } from "../lib/livePoll";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";
import { Money } from "./ui/Money";
import { ChartContextRail } from "./ChartContextRail";
import { ChartPanel, type ChartView } from "./ChartPanel";
import { DrawingToolbar } from "./DrawingToolbar";
import { IndicatorBar } from "./IndicatorBar";
import { IngestPanel } from "./IngestPanel";
import { ReplayBar } from "./ReplayBar";
import { StrategyBar, type StrategyPick } from "./StrategyBar";
import { Toolbar } from "./Toolbar";

const PAGE_SIZE = 500;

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

function fetchCandles(instrumentId: string, timeframe: Timeframe, extra: Record<string, string> = {}): Promise<Bar[]> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe, limit: String(PAGE_SIZE), ...extra });
  return apiRequest<CandleRow[]>(`/api/v1/candles?${params.toString()}`).then(displayBars);
}

/** Where the active pane puts its shared controls (toolbar, tools, drawing tools, import) and its context rail. */
export interface PaneHosts {
  controls: HTMLElement | null;
  drawing: HTMLElement | null;
  foot: HTMLElement | null;
  context: HTMLElement | null;
}

interface Props {
  index: number;
  /** How many charts are on screen; with more than one, each pane has a small header. */
  count: number;
  active: boolean;
  instrument: Instrument | null;
  timeframe: Timeframe;
  onTimeframe: (timeframe: Timeframe) => void;
  hub: LivePollHub<LiveResponse>;
  /** Another pane is replaying: this pane stops polling until it ends. */
  livePaused: boolean;
  hosts: PaneHosts;
  role: string | null;
  syncTime: number | null;
  onCrosshairTime: (index: number, time: number | null) => void;
  onActivate: (index: number) => void;
  onReplayChange: (index: number, replaying: boolean) => void;
}

/** One chart with its own instrument, timeframe, bars, indicators, replay and drawings. */
export function ChartPane({
  index, count, active, instrument, timeframe, onTimeframe, hub, livePaused, hosts, role, syncTime, onCrosshairTime, onActivate, onReplayChange,
}: Props) {
  const [contextSignals, setContextSignals] = useState<StrategySignal[]>([]);
  const [mode, setMode] = useState<Mode>("latest");
  const [bars, setBars] = useState<Bar[]>([]);
  const [view, setView] = useState<ChartView>({ key: 0 });
  const [live, setLive] = useState<LiveMeta | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [strategyPick, setStrategyPick] = useState<StrategyPick | null>(null);
  const [enabledOverlays, setEnabledOverlays] = useState<string[]>([]);
  const [paneId, setPaneId] = useState<PaneDef["id"] | null>(null);
  const [indicatorData, setIndicatorData] = useState<Record<string, IndicatorResponse>>({});
  const [replay, setReplay] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [replaySpeed, setReplaySpeed] = useState<ReplaySpeed>(1);
  const [overlayTf, setOverlayTf] = useState<Timeframe | null>(null);
  const [stepping, setStepping] = useState(false);

  const anchorRef = useRef<number | null>(null);
  const modeRef = useRef<Mode>("latest");
  const requestSeq = useRef(0);
  const earlierInFlight = useRef(false);
  const historyExhausted = useRef(false);
  const barsRef = useRef<Bar[]>([]);
  const replayBusy = useRef(false);
  barsRef.current = bars;

  const instrumentId = instrument?.id ?? "";
  const originId = useRef(`pane${Math.random().toString(36).slice(2, 8)}`);

  const loadWindow = useCallback(async (id: string, tf: Timeframe, range: HistoryWindow | null) => {
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setStatus("Loading...");
    setError(null);
    const nextMode: Mode = range === null ? "latest" : "history";
    try {
      const extra: Record<string, string> = range === null ? {} : { to: new Date(range.end * 1000).toISOString() };
      const next = await fetchCandles(id, tf, extra);
      if (seq !== requestSeq.current) return;
      modeRef.current = nextMode;
      setMode(nextMode);
      setBars(next);
      setView((prev) => ({ key: prev.key + 1, time: range?.end, align: "end" }));
      setStatus(next.length > 0 ? "" : "No bars for this series yet.");
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(errorMessage(err));
        setStatus("");
      }
    }
  }, []);

  // The parent owns the pane's instrument and timeframe. A new instrument resets the chart; a new timeframe keeps the viewed date.
  const seen = useRef({ id: "", tf: timeframe });
  useEffect(() => {
    const previous = seen.current;
    seen.current = { id: instrumentId, tf: timeframe };
    if (instrumentId === previous.id && timeframe === previous.tf) return;
    setReplay(false);
    setPlaying(false);
    if (!instrumentId) {
      requestSeq.current += 1;
      setBars([]);
      setLive(null);
      setIndicatorData({});
      setStatus("");
      return;
    }
    if (instrumentId !== previous.id) {
      anchorRef.current = null;
      setLive(null);
      setBars([]);
      setIndicatorData({});
      void loadWindow(instrumentId, timeframe, null);
      return;
    }
    // The anchor is a bar of the old timeframe; extend it to that bar's close so the new window keeps the whole period.
    const anchor = anchorRef.current;
    const range: HistoryWindow | null = modeRef.current === "latest" || anchor === null ? null : { end: anchor + timeframeSeconds(previous.tf) - 1 };
    void loadWindow(instrumentId, timeframe, range);
  }, [instrumentId, timeframe, loadWindow]);

  function goToLatest() {
    if (!instrument) return;
    setReplay(false);
    setPlaying(false);
    anchorRef.current = null;
    void loadWindow(instrument.id, timeframe, null);
  }

  async function goToDate(date: string) {
    if (!instrument) return;
    setReplay(false);
    setPlaying(false);
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setStatus("Loading...");
    setError(null);
    try {
      const next = await fetchCandles(instrument.id, timeframe, { to: istDateEndIso(date) });
      if (seq !== requestSeq.current) return;
      const lastBar = next[next.length - 1];
      modeRef.current = "history";
      setMode("history");
      setBars(next);
      anchorRef.current = lastBar?.time ?? null;
      setView((prev) => ({ key: prev.key + 1, time: lastBar?.time, align: "end" }));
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
    if (!instrument) return;
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setPlaying(false);
    setStatus("Loading...");
    setError(null);
    try {
      const [firstBar] = await fetchCandles(instrument.id, timeframe, { from: istDateStartIso(date), limit: "1" });
      if (seq !== requestSeq.current) return;
      if (!firstBar) {
        setStatus(`No bars on or after ${date}`);
        return;
      }
      const history = await fetchCandles(instrument.id, timeframe, { to: new Date(firstBar.time * 1000).toISOString() });
      if (seq !== requestSeq.current) return;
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
    if (instrumentId) void loadWindow(instrumentId, timeframe, null);
  }

  // Replay belongs to the active pane: leaving the pane ends it and brings the live chart back.
  useEffect(() => {
    if (!active && replay) exitReplay();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  useEffect(() => {
    onReplayChange(index, replay);
    return () => onReplayChange(index, false);
  }, [index, replay, onReplayChange]);

  const stepBack = useCallback(() => {
    if (replayBusy.current) return;
    setBars((prev) => stepBackBars(prev));
  }, []);

  /** Reveals one more bar. Fetches exactly the bar after the cursor, never later ones. */
  const stepForward = useCallback(async (): Promise<void> => {
    const newest = barsRef.current[barsRef.current.length - 1];
    if (!instrument || !newest || replayBusy.current) return;
    replayBusy.current = true;
    setStepping(true);
    try {
      const next = await fetchCandles(instrument.id, timeframe, { from: nextBarFromIso(newest.time), limit: "1" });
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

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => void stepForward(), replayIntervalMs(replaySpeed));
    return () => window.clearInterval(timer);
  }, [playing, replaySpeed, stepForward]);

  // Keyboard: Left/Right step, Space play/pause. Only the active pane listens.
  useEffect(() => {
    if (!replay || !active) return;
    const onKey = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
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
  }, [replay, active, stepForward, stepBack]);

  const loadEarlier = useCallback(async () => {
    if (!instrument || earlierInFlight.current || historyExhausted.current || bars.length === 0) return;
    earlierInFlight.current = true;
    const seq = requestSeq.current;
    const firstBar = bars[0].time;
    try {
      const older = await fetchCandles(instrument.id, timeframe, { to: new Date((firstBar - 1) * 1000).toISOString() });
      if (seq !== requestSeq.current) return;
      if (older.length === 0) {
        historyExhausted.current = true;
        return;
      }
      setBars((prev) => mergeBars(prev, older));
    } catch (err) {
      if (seq === requestSeq.current) setError(errorMessage(err));
    } finally {
      earlierInFlight.current = false;
    }
  }, [bars, instrument, timeframe]);

  // Live feed through the shared hub: panes on the same instrument and timeframe share one poll.
  useEffect(() => {
    if (!instrumentId || mode !== "latest" || replay || livePaused) return;
    return hub.subscribe(instrumentId, timeframe, {
      onData: (res) => {
        setBars((prev) => mergeBars(prev, displayBars(res.rows)));
        setLive({ marketOpen: res.market_open, dataSources: res.data_sources, asOf: res.as_of });
        setError(null);
      },
      onError: (err) => setError(errorMessage(err)),
    });
  }, [hub, instrumentId, timeframe, mode, replay, livePaused]);

  // Indicator data is computed up to the last loaded bar (the replay cursor when replaying).
  const last = bars[bars.length - 1];
  const cursorIso = last ? new Date(last.time * 1000).toISOString() : undefined;
  const cursorClose = last?.close;
  const htf = overlayTf && timeframeSeconds(overlayTf) > timeframeSeconds(timeframe) ? overlayTf : null;
  useEffect(() => {
    if (!instrumentId || !cursorIso) {
      setIndicatorData({});
      return;
    }
    const wanted: Array<{ key: string; name: string; query: Record<string, string>; timeframe: Timeframe }> = [
      ...OVERLAYS.filter((o) => enabledOverlays.includes(o.id)).map((o) => ({ key: o.id, name: o.name, query: o.query, timeframe: htf ?? timeframe })),
      ...PANES.filter((p) => p.id === paneId).map((p) => ({ key: `pane:${p.id}`, name: p.name, query: p.query, timeframe })),
    ];
    let cancelled = false;
    void Promise.all(wanted.map((w) => fetchIndicator(instrumentId, w.timeframe, w.name, w.query, cursorIso).then((res) => [w.key, res] as const)))
      .then((entries) => {
        if (!cancelled) setIndicatorData(Object.fromEntries(entries));
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, [instrumentId, timeframe, htf, enabledOverlays, paneId, cursorIso, cursorClose]);

  const overlays = useMemo(() => buildOverlays(enabledOverlays, indicatorData, bars, timeframe), [enabledOverlays, indicatorData, bars, timeframe]);
  const pane = useMemo(() => buildPane(paneId, paneId ? indicatorData[`pane:${paneId}`] : undefined, bars), [paneId, indicatorData, bars]);

  useEffect(() => {
    if (!strategyPick || !instrumentId || !cursorIso || strategyPick.timeframe !== timeframe) {
      setContextSignals([]);
      return;
    }
    let cancelled = false;
    fetchSignals(strategyPick.strategyId, strategyPick.versionInt, instrumentId, cursorIso)
      .then((res) => {
        if (!cancelled) setContextSignals(res.signals);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, [strategyPick, instrumentId, timeframe, cursorIso]);

  const drawingsStorageKey = instrumentId ? drawingsKey(instrumentId, timeframe) : null;
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [tool, setTool] = useState<DrawingTool>("select");
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);

  useEffect(() => {
    setDrawings(drawingsStorageKey ? loadDrawings(window.localStorage, drawingsStorageKey) : []);
    setSelectedDrawingId(null);
    setTool("select");
  }, [drawingsStorageKey]);

  // Another pane on the same instrument and timeframe saved its drawings.
  useEffect(() => {
    if (!drawingsStorageKey) return;
    return onDrawingsSaved((key, origin) => {
      if (key === drawingsStorageKey && origin !== originId.current) setDrawings(loadDrawings(window.localStorage, key));
    });
  }, [drawingsStorageKey]);

  const changeDrawings = useCallback((next: Drawing[]) => {
    setDrawings(next);
    if (drawingsStorageKey) {
      saveDrawings(window.localStorage, drawingsStorageKey, next);
      announceDrawingsSaved(drawingsStorageKey, originId.current);
    }
  }, [drawingsStorageKey]);

  const deleteSelected = useCallback(() => {
    if (selectedDrawingId === null) return;
    changeDrawings(drawings.filter((d) => d.id !== selectedDrawingId));
    setSelectedDrawingId(null);
  }, [changeDrawings, drawings, selectedDrawingId]);

  useEffect(() => {
    if (!active) return;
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
  }, [active, deleteSelected, selectedDrawingId]);

  const signalMarkers = useMemo(() => buildSignalMarkers(contextSignals, bars), [contextSignals, bars]);

  const intraday = isIntraday(timeframe);
  const first = bars[0];
  const source = live ? sourceLabel(live.dataSources) : null;
  const multi = count > 1;

  const into = (host: HTMLElement | null, node: ReactNode) => (active && host ? createPortal(node, host) : null);

  return (
    <div className={`chart-pane${active ? " active" : ""}${multi ? " multi" : ""}`} data-pane={index} onPointerDownCapture={() => { if (!active) onActivate(index); }}>
      {multi && (
        <div className="pane-head" role="group" aria-label={`Chart ${index + 1}`}>
          <button type="button" className="pane-title" aria-pressed={active} onClick={() => onActivate(index)}>
            <span className="caption">Chart {index + 1}</span> <strong>{instrument?.symbol ?? "empty"}</strong> <span className="caption">{timeframe}</span>
            {replay && <span className="caption"> · replay</span>}
            {livePaused && <span className="caption"> · paused</span>}
          </button>
        </div>
      )}

      {error && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => {
        if (instrumentId) void loadWindow(instrumentId, timeframe, mode === "history" && last ? { end: last.time } : null);
      } }} />}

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
          tool={active ? tool : "select"}
          selectedDrawingId={active ? selectedDrawingId : null}
          replay={replay}
          onDrawingsChange={changeDrawings}
          onSelectDrawing={setSelectedDrawingId}
          onToolChange={setTool}
          syncTime={syncTime}
          onCrosshairTime={(time) => onCrosshairTime(index, time)}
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

      {into(hosts.controls, (
        <>
          <Toolbar
            instrument={instrument}
            timeframe={timeframe}
            mode={mode}
            marketOpen={live ? live.marketOpen : null}
            source={source}
            onTimeframe={onTimeframe}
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
              onToggle={(id) => setEnabledOverlays((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))}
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
                if (direction < 0) stepBack();
                else void stepForward();
              }}
              onTogglePlay={() => setPlaying((p) => !p)}
              onExit={exitReplay}
            />
          </div>
          {replay && <Banner tone="warn" text="Replay · bars after the cursor are hidden" />}
        </>
      ))}
      {into(hosts.drawing, <DrawingToolbar tool={tool} hasSelection={selectedDrawingId !== null} count={drawings.length} replay={replay} onTool={setTool} onDelete={deleteSelected} />)}
      {into(hosts.foot, instrumentId ? (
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
      ) : null)}
      {into(hosts.context, <ChartContextRail signals={contextSignals} strategyLabel={strategyPick?.label} />)}
    </div>
  );
}
