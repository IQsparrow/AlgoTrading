import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import { fetchIndicator } from "../api/indicators";
import { fetchTlbOverlay } from "../api/signalModels";
import { fetchSignals } from "../api/strategies";
import type { CandleRow, ChartTimeframe, IndicatorResponse, Instrument, LiveResponse, StrategySignal } from "../api/types";
import { atBarCap, BAR_CAP_NOTE, formatIst, istDateEndIso, istDateStartIso, isIntraday, mergeBars, timeframeSeconds, type Bar } from "../lib/candles";
import type { ChartKeyAction } from "../lib/chartKeys";
import { formatIstDate, formatIstTime } from "../lib/format";
import { formatAsOf, sourceLabel } from "../lib/market";
import { buildOverlays, buildPane, OVERLAYS, PANES, type PaneDef } from "../lib/indicators";
import { nextBarFromIso, replayIntervalMs, stepBackBars, type ReplaySpeed } from "../lib/replay";
import { buildSignalMarkers } from "../lib/signals";
import { INDIA_TLB_KEY, loadTlb, saveTlb, tlbLines, tlbMarkers, type TlbSettings } from "../lib/mt5Tlb";
import { displayBars } from "../lib/chartPresentation";
import { isStoredTimeframe } from "../lib/chartTimeframes";
import type { ChartStyle } from "../lib/chartStyle";
import { drawingsKey } from "../lib/drawingsStore";
import type { LivePollHub } from "../lib/livePoll";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";
import { Money } from "./ui/Money";
import { ChartFocusArea, WorkspaceSlot } from "./chart/ChartWorkspace";
import { useTlbOverlay } from "./chart/useTlbOverlay";
import { Mt5TlbPanel } from "./mt5/Mt5TlbPanel";
import { DataTable } from "./ui/DataTable";
import { ChartPanel, type ChartView } from "./ChartPanel";
import { DrawingToolbar } from "./DrawingToolbar";
import { IndicatorBar } from "./IndicatorBar";
import { IngestPanel } from "./IngestPanel";
import { ReplayBar } from "./ReplayBar";
import { useDrawings } from "./useDrawings";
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

function fetchCandles(instrumentId: string, timeframe: ChartTimeframe, extra: Record<string, string> = {}): Promise<Bar[]> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe, limit: String(PAGE_SIZE), ...extra });
  return apiRequest<CandleRow[]>(`/api/v1/candles?${params.toString()}`).then(displayBars);
}

interface Props {
  index: number;
  /** How many charts are on screen; with more than one, each pane has a small header. */
  count: number;
  active: boolean;
  instrument: Instrument | null;
  timeframe: ChartTimeframe;
  onTimeframe: (timeframe: ChartTimeframe) => void;
  chartStyle: ChartStyle;
  onChartStyle: (style: ChartStyle) => void;
  hub: LivePollHub<LiveResponse>;
  /** Another pane is replaying: this pane stops polling until it ends. */
  livePaused: boolean;
  role: string | null;
  syncTime: number | null;
  onCrosshairTime: (index: number, time: number | null) => void;
  onActivate: (index: number) => void;
  onReplayChange: (index: number, replaying: boolean) => void;
}

/** One chart with its own instrument, timeframe, bars, indicators, replay and drawings. */
export function ChartPane({
  index, count, active, instrument, timeframe, onTimeframe, chartStyle, onChartStyle, hub, livePaused, role, syncTime, onCrosshairTime, onActivate, onReplayChange,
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
  const [overlayTf, setOverlayTf] = useState<ChartTimeframe | null>(null);
  const [stepping, setStepping] = useState(false);
  const [capped, setCapped] = useState(false);
  const [tlb, setTlb] = useState<TlbSettings>(() => loadTlb(window.localStorage, INDIA_TLB_KEY));

  const anchorRef = useRef<number | null>(null);
  const modeRef = useRef<Mode>("latest");
  const requestSeq = useRef(0);
  const earlierInFlight = useRef(false);
  const historyExhausted = useRef(false);
  const barsRef = useRef<Bar[]>([]);
  const replayBusy = useRef(false);
  barsRef.current = bars;

  const instrumentId = instrument?.id ?? "";

  const loadWindow = useCallback(async (id: string, tf: ChartTimeframe, range: HistoryWindow | null) => {
    const seq = ++requestSeq.current;
    historyExhausted.current = false;
    setCapped(false);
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

  const loadEarlier = useCallback(async () => {
    if (!instrument || earlierInFlight.current || historyExhausted.current || bars.length === 0) return;
    if (atBarCap(bars)) {
      setCapped(true);
      return;
    }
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
      setBars((prev) => {
        const next = mergeBars(prev, older);
        if (atBarCap(next)) setCapped(true);
        return next;
      });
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

  // Indicator data is computed up to the last loaded bar (the replay cursor when replaying). It is read again
  // when a new bar starts or the settings change, never on a price change inside a bar.
  const last = bars[bars.length - 1];
  const cursorIso = last ? new Date(last.time * 1000).toISOString() : undefined;
  const htf = overlayTf && timeframeSeconds(overlayTf) > timeframeSeconds(timeframe) ? overlayTf : null;
  useEffect(() => {
    if (!instrumentId || !cursorIso) {
      setIndicatorData({});
      return;
    }
    const wanted: Array<{ key: string; name: string; query: Record<string, string>; timeframe: ChartTimeframe }> = [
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
  }, [instrumentId, timeframe, htf, enabledOverlays, paneId, cursorIso]);

  // Trendline Breaker: the same server model as the Forex chart, read up to the last loaded bar (the replay cursor
  // when replaying) and over every loaded bar. Chart only: it places no order and no paper trade.
  useEffect(() => saveTlb(window.localStorage, INDIA_TLB_KEY, tlb), [tlb]);
  const tlbState = useTlbOverlay(instrumentId ? `${instrumentId}|${timeframe}` : "", cursorIso ?? "", bars.length, tlb, (request) => fetchTlbOverlay(instrumentId ?? "", timeframe, request));
  const overlays = useMemo(
    () => [...buildOverlays(enabledOverlays, indicatorData, bars, timeframe), ...(tlb.lines ? tlbLines(tlbState.overlay, bars) : [])],
    [enabledOverlays, indicatorData, bars, timeframe, tlb.lines, tlbState.overlay],
  );
  const pane = useMemo(() => buildPane(paneId, paneId ? indicatorData[`pane:${paneId}`] : undefined, bars), [paneId, indicatorData, bars]);
  const panes = useMemo(() => (pane ? [pane] : []), [pane]);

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
  const {
    drawings, visibleDrawings, tool, setTool, stamp, setStamp, hidden, toggleHidden, magnet, toggleMagnet, locked, toggleLocked, selectedDrawingId, setSelectedDrawingId, changeDrawings, deleteSelected, clearAll, handleKey,
  } = useDrawings(drawingsStorageKey, active);

  /** Keys of the focused chart: Left and Right step a replay, Space plays or pauses it, Delete and Escape edit drawings. */
  function onKey(action: ChartKeyAction): boolean {
    if (replay && action === "forward") {
      void stepForward();
      return true;
    }
    if (replay && action === "back") {
      stepBack();
      return true;
    }
    if (replay && action === "play") {
      setPlaying((p) => !p);
      return true;
    }
    return handleKey(action);
  }

  const signalMarkers = useMemo(
    () => [...buildSignalMarkers(contextSignals, bars), ...(tlb.markers ? tlbMarkers(tlbState.overlay, bars) : [])].sort((a, b) => a.time - b.time),
    [contextSignals, bars, tlb.markers, tlbState.overlay],
  );

  const intraday = isIntraday(timeframe);
  const first = bars[0];
  const source = live ? sourceLabel(live.dataSources) : null;
  const multi = count > 1;

  return (
    <ChartFocusArea className={`chart-pane${active ? " active" : ""}${multi ? " multi" : ""}`} dataPane={index} label={`Chart ${index + 1}${instrument ? `, ${instrument.symbol}` : ""}`}
      onKey={onKey} onPointerDown={() => { if (!active) onActivate(index); }}>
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
          chartStyle={chartStyle}
          view={view}
          follow={mode === "latest" || replay}
          overlays={overlays}
          panes={panes}
          markers={signalMarkers}
          onNearStart={() => void loadEarlier()}
          onAnchorChange={(time) => {
            anchorRef.current = time;
          }}
          drawings={visibleDrawings}
          stamp={stamp}
          magnet={magnet}
          locked={locked}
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

      <WorkspaceSlot name="status" active={active}>
        <span>{bars.length.toLocaleString("en-US")} bars</span>
        {first && <span>from {formatIst(first.time, intraday)}</span>}
        {last && <span>last {formatIst(last.time, intraday)}</span>}
        {live && !replay && mode === "latest" && <span>as of {formatAsOf(live.asOf)}</span>}
        {capped && <span>{BAR_CAP_NOTE}</span>}
        <span className="status-msg">{status}</span>
      </WorkspaceSlot>

      <WorkspaceSlot name="controls" active={active}>
        <Toolbar
          instrument={instrument}
          timeframe={timeframe}
          chartStyle={chartStyle}
          onChartStyle={onChartStyle}
          mode={mode}
          marketOpen={live ? live.marketOpen : null}
          source={source}
          onTimeframe={onTimeframe}
          onGoToDate={(date) => void goToDate(date)}
          onLatest={goToLatest}
        />
      </WorkspaceSlot>
      <WorkspaceSlot name="indicators" active={active}>
        <IndicatorBar
          enabled={enabledOverlays}
          pane={paneId}
          chartTimeframe={timeframe}
          overlayTf={htf}
          onOverlayTf={setOverlayTf}
          onToggle={(id) => setEnabledOverlays((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))}
          onPane={setPaneId}
        />
      </WorkspaceSlot>
      <WorkspaceSlot name="replay" active={active}>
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
        {replay && <span className="caption">Bars after the cursor are hidden. Click the chart, then use Left, Right and Space.</span>}
      </WorkspaceSlot>
      <WorkspaceSlot name="drawing" active={active}>
        <DrawingToolbar tool={tool} hasSelection={selectedDrawingId !== null} count={drawings.length} replay={replay} stamp={stamp} hidden={hidden} magnet={magnet} locked={locked} onMagnet={toggleMagnet} onLocked={toggleLocked}
          onTool={setTool} onStamp={setStamp} onHidden={toggleHidden} onDelete={deleteSelected} onClear={clearAll} />
      </WorkspaceSlot>
      <WorkspaceSlot name="info" active={active}>
        <section className="cw-info" aria-label="Instrument">
          <h3>{instrument ? instrument.symbol : "No instrument"}</h3>
          {instrument && <p className="caption">{instrument.name}</p>}
          <dl className="cw-facts">
            <dt>LTP</dt><dd>{last?.closeText ? <Money value={last.closeText} /> : <span className="ui-number">--</span>}</dd>
            <dt>Data</dt><dd>{source ? source.label : "--"}</dd>
            <dt>Updated</dt><dd className="ui-number">{replay ? "Replay cursor" : live ? formatAsOf(live.asOf) : "--"}</dd>
          </dl>
        </section>
        <Mt5TlbPanel settings={tlb} onChange={setTlb} overlay={tlbState.overlay} error={tlbState.error} prices="bar" />
        <section className="cw-info" aria-label="Strategy signals">
          <h3>Strategy signals</h3>
          <StrategyBar chartTimeframe={timeframe} onChange={setStrategyPick} />
          <DataTable label="Chart signals" rows={contextSignals} rowKey={(row) => `${row.ts}-${row.type}`} columns={[
            { key: "time", label: "Time IST", render: (row) => <span className="ui-number" title={formatIstDate(row.ts)}>{formatIstTime(row.ts)}</span> },
            { key: "signal", label: "Signal", render: (row) => row.type.split("_").join(" ") },
            { key: "reason", label: "Reason", render: (row) => row.reason },
          ]} emptyMessage={strategyPick ? "No signals in this window." : "Pick a strategy to see its signals on this chart."} />
        </section>
        {instrumentId && isStoredTimeframe(timeframe) && (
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
      </WorkspaceSlot>
    </ChartFocusArea>
  );
}
