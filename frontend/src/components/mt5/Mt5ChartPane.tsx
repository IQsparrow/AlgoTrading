import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import {
  getMt5Indicator, getMt5Symbol, MT5_TIMEFRAMES, type Mt5IndicatorResponse, type Mt5Order, type Mt5OrderRecord, type Mt5Position,
  type Mt5QuoteRow, type Mt5Symbol, type Mt5Timeframe,
} from "../../api/mt5";
import { atBarCap, BAR_CAP_NOTE, formatIst, type Bar } from "../../lib/candles";
import type { ChartKeyAction } from "../../lib/chartKeys";
import { drawingsKey } from "../../lib/drawingsStore";
import { botMarkers } from "../../lib/mt5Bots";
import { drawingScope, isoSeconds, updateForming } from "../../lib/mt5Chart";
import { buildIndicatorLayers, specQuery, specSignature, type IndicatorSpec } from "../../lib/mt5Indicators";
import { istUtcText, quoteStatus } from "../../lib/mt5Market";
import { tlbLines, tlbMarkers, type TlbSettings } from "../../lib/mt5Tlb";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ChartFocusArea, WorkspaceSlot } from "../chart/ChartWorkspace";
import { ChartPanel, type ChartView, type PriceLineSpec } from "../ChartPanel";
import { DrawingToolbar } from "../DrawingToolbar";
import { ReplayBar } from "../ReplayBar";
import { useDrawings } from "../useDrawings";
import { Mt5IndicatorManager } from "./Mt5IndicatorManager";
import { Mt5SymbolDetails } from "./Mt5SymbolDetails";
import { Mt5TlbPanel } from "./Mt5TlbPanel";
import { MT5_REPLAY_SPEEDS, useMt5Replay } from "./useMt5Replay";
import { useMt5Series } from "./useMt5Series";
import { useMt5Tlb } from "./useMt5Tlb";
import { SymbolSearch } from "./Mt5SymbolSearch";

const INDICATOR_LIMIT = 5000;
const BID_COLOR = "--up";
const ASK_COLOR = "--down";
const ENTRY_COLOR = "--text";

interface Props {
  index: number;
  count: number;
  active: boolean;
  connectionId: string;
  /** The broker server's offset from UTC, for the forming candle's bar start. */
  serverOffset: number;
  userId: string;
  symbol: string;
  timeframe: Mt5Timeframe;
  onSymbol: (index: number, symbol: string) => void;
  onTimeframe: (index: number, timeframe: Mt5Timeframe) => void;
  /** Indicators and Trendline Breaker settings, shared by every chart of the workspace. */
  specs: IndicatorSpec[];
  onSpecs: (next: IndicatorSpec[]) => void;
  tlb: TlbSettings;
  onTlb: (next: TlbSettings) => void;
  /** Live quotes of the watched symbols, read once for the whole workspace. */
  quotes: Mt5QuoteRow[] | null;
  watched: boolean;
  onToggleWatch: () => void;
  positions: Mt5Position[] | null;
  orders: Mt5Order[] | null;
  orderLog: Mt5OrderRecord[] | null;
  /** The active chart tells the workspace its symbol settings, for the order ticket. */
  onInfo: (index: number, info: Mt5Symbol | null) => void;
  syncTime: number | null;
  onCrosshairTime: (index: number, time: number | null) => void;
  onActivate: (index: number) => void;
  onReplayChange: (index: number, replaying: boolean) => void;
}

/**
 * One MT5 chart of the workspace: closed bars from the store, history loaded on demand, a forming candle
 * from live quotes marked as not closed, indicators, Trendline Breaker, drawings and replay. Its toolbar,
 * replay row, drawing tools, indicator list and details go into the workspace while it is the active chart.
 */
export function Mt5ChartPane({
  index, count, active, connectionId, serverOffset, userId, symbol, timeframe, onSymbol, onTimeframe, specs, onSpecs, tlb, onTlb,
  quotes, watched, onToggleWatch, positions, orders, orderLog, onInfo, syncTime, onCrosshairTime, onActivate, onReplayChange,
}: Props) {
  const [info, setInfo] = useState<Mt5Symbol | null>(null);
  const [infoError, setInfoError] = useState("");
  const [responses, setResponses] = useState<Record<string, Mt5IndicatorResponse>>({});
  const [indicatorErrors, setIndicatorErrors] = useState<Record<string, string>>({});
  const [forming, setForming] = useState<Bar | null>(null);
  const [view, setView] = useState<ChartView>({ key: 0 });
  const [paused, setPaused] = useState(false);
  const pointerTime = useRef<number | null>(null);
  const [pointerBar, setPointerBar] = useState<number | null>(null);

  useEffect(() => {
    setInfo(null);
    setInfoError("");
    if (symbol === "") return;
    let live = true;
    getMt5Symbol(connectionId, symbol).then((s) => live && setInfo(s)).catch((err) => live && setInfoError(errorMessage(err)));
    return () => {
      live = false;
    };
  }, [connectionId, symbol]);

  useEffect(() => {
    if (active) onInfo(index, info);
  }, [active, index, info, onInfo]);

  const series = useMt5Series({ connectionId, symbol: infoError === "" ? symbol : "", timeframe, paused });
  const replay = useMt5Replay(series, timeframe);
  useEffect(() => setPaused(replay.active), [replay.active]);
  useEffect(() => {
    onReplayChange(index, replay.active);
    return () => onReplayChange(index, false);
  }, [index, replay.active, onReplayChange]);

  const quote = quotes?.find((q) => q.symbol === symbol) ?? null;
  const quoteLive = quote !== null && quote.bid !== null && quote.ask !== null && quote.time_msc !== null && quoteStatus(quote.age_ms) === "live";

  // The forming candle comes from live quotes, for display only; a replay or a stale price clears it.
  // It restarts when the newest closed bar changes, so its open is always the bar just before it.
  const lastClosed = series.bars[series.bars.length - 1] ?? null;
  const formingNow = useRef<Bar | null>(null);
  const formingBase = useRef<number | null | undefined>(undefined);
  useEffect(() => {
    if (series.loading || replay.active || !quoteLive || quote === null || quote.bid === null || quote.ask === null || quote.time_msc === null) {
      formingNow.current = null;
      setForming(null);
      return;
    }
    const base = lastClosed?.time ?? null;
    if (formingBase.current !== base) {
      formingNow.current = null;
      formingBase.current = base;
    }
    const next = updateForming(formingNow.current, timeframe, quote.bid, quote.ask, quote.time_msc, lastClosed, serverOffset);
    formingNow.current = next;
    setForming(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quote?.time_msc, quote?.bid, quote?.ask, quoteLive, replay.active, series.loading, timeframe, serverOffset, lastClosed?.time]);
  useEffect(() => {
    formingNow.current = null;
    setForming(null);
  }, [symbol, timeframe]);

  const shown = replay.active ? replay.bars : series.bars;
  const last = shown[shown.length - 1];
  const cursorIso = last ? isoSeconds(last.time) : "";

  // Indicators read closed bars up to the last bar on screen (the replay position while replaying): they are
  // read again only when a bar closes or the settings change, never on a price tick.
  const visibleKey = specs.filter((s) => s.visible).map(specSignature).join("|");
  useEffect(() => {
    if (cursorIso === "" || symbol === "" || infoError !== "") {
      setResponses({});
      return;
    }
    let cancelled = false;
    const wanted = specs.filter((s) => s.visible);
    void Promise.all(wanted.map(async (s) => {
      try {
        const res = await getMt5Indicator(connectionId, { symbol, timeframe, name: s.name, to: cursorIso, limit: INDICATOR_LIMIT, ...specQuery(s) });
        return [s.id, res, ""] as const;
      } catch (err) {
        return [s.id, null, errorMessage(err)] as const;
      }
    })).then((results) => {
      if (cancelled) return;
      setResponses(Object.fromEntries(results.filter((r) => r[1] !== null).map((r) => [r[0], r[1] as Mt5IndicatorResponse])));
      setIndicatorErrors(Object.fromEntries(results.filter((r) => r[2] !== "").map((r) => [r[0], r[2]])));
    });
    return () => {
      cancelled = true;
    };
    // `visibleKey` stands for the specs that matter here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, symbol, timeframe, cursorIso, visibleKey, infoError]);

  const layers = useMemo(() => buildIndicatorLayers(specs, responses, shown), [specs, responses, shown]);
  // Trendline Breaker comes from the server and is read up to the last bar on screen, so a replay shows nothing later.
  const tlbState = useMt5Tlb(connectionId, infoError === "" ? symbol : "", timeframe, cursorIso, shown.length, tlb);
  const overlays = useMemo(() => [...layers.overlays, ...(tlb.lines ? tlbLines(tlbState.overlay, shown) : [])], [layers.overlays, tlbState.overlay, shown, tlb.lines]);

  const priceLines = useMemo<PriceLineSpec[]>(() => {
    if (replay.active) return [];
    const lines: PriceLineSpec[] = [];
    if (quoteLive && quote !== null && quote.bid !== null && quote.ask !== null) {
      lines.push({ key: "ask", price: Number(quote.ask), title: "Ask", color: ASK_COLOR }, { key: "bid", price: Number(quote.bid), title: "Bid", color: BID_COLOR });
    }
    // Open positions and pending orders of this symbol, with their stops. Numbers here are for drawing only.
    for (const p of positions ?? []) {
      if (p.symbol !== symbol) continue;
      lines.push({ key: `p${p.ticket}`, price: Number(p.price_open), title: `${p.side.toUpperCase()} ${p.volume}`, color: ENTRY_COLOR });
      if (Number(p.sl) > 0) lines.push({ key: `p${p.ticket}-sl`, price: Number(p.sl), title: `SL ${p.ticket}`, color: ASK_COLOR });
      if (Number(p.tp) > 0) lines.push({ key: `p${p.ticket}-tp`, price: Number(p.tp), title: `TP ${p.ticket}`, color: BID_COLOR });
    }
    for (const o of orders ?? []) {
      if (o.symbol !== symbol) continue;
      lines.push({ key: `o${o.ticket}`, price: Number(o.price), title: `${o.type.replace(/_/g, " ")} ${o.volume}`, color: ENTRY_COLOR });
      if (Number(o.sl) > 0) lines.push({ key: `o${o.ticket}-sl`, price: Number(o.sl), title: `SL ${o.ticket}`, color: ASK_COLOR });
      if (Number(o.tp) > 0) lines.push({ key: `o${o.ticket}-tp`, price: Number(o.tp), title: `TP ${o.ticket}`, color: BID_COLOR });
    }
    return lines;
  }, [replay.active, quoteLive, quote, positions, orders, symbol]);

  // Entries and exits of the strategy bots on this symbol, from their carried-out orders. Only bars on screen get a mark.
  const botMarks = useMemo(() => botMarkers(orderLog ?? [], symbol, shown), [orderLog, symbol, shown]);
  const modelMarks = useMemo(() => (tlb.markers ? tlbMarkers(tlbState.overlay, shown) : []), [tlbState.overlay, shown, tlb.markers]);
  const allMarks = useMemo(() => [...botMarks, ...modelMarks].sort((a, b) => a.time - b.time), [botMarks, modelMarks]);

  const drawingsStorageKey = symbol !== "" ? drawingsKey(drawingScope(userId, connectionId, symbol), timeframe) : null;
  const drawings = useDrawings(drawingsStorageKey, active);

  const newView = useCallback((time?: number) => setView((prev) => ({ key: prev.key + 1, time, align: "end" })), []);
  useEffect(() => newView(), [symbol, timeframe, newView]);

  function setTimeframe(next: Mt5Timeframe) {
    replay.exit();
    onTimeframe(index, next);
  }

  function chooseSymbol(name: string) {
    replay.exit();
    onSymbol(index, name);
  }

  async function startReplayAt(value: string) {
    const ms = Date.parse(`${value.length === 16 ? `${value}:00` : value}+05:30`);
    if (Number.isNaN(ms)) return;
    await replay.startAt(Math.floor(ms / 1000));
  }

  async function startAtPointer() {
    if (pointerTime.current !== null) await replay.startAt(pointerTime.current);
  }

  function jumpToLive() {
    replay.exit();
    series.reload();
  }

  useEffect(() => {
    if (replay.active) newView(replay.cursor ?? undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [replay.active]);

  /** Keys of the focused chart: Left and Right step a replay, Space plays or pauses it, Delete and Escape edit drawings. */
  function onKey(action: ChartKeyAction): boolean {
    if (replay.active && action === "forward") {
      void replay.forward();
      return true;
    }
    if (replay.active && action === "back") {
      replay.back();
      return true;
    }
    if (replay.active && action === "play") {
      replay.togglePlay();
      return true;
    }
    return drawings.handleKey(action);
  }

  const capped = atBarCap(series.bars);
  const loadEarlier = useCallback(() => {
    if (!atBarCap(series.bars)) series.loadEarlier();
  }, [series]);

  const first = shown[0];
  const intraday = timeframe !== "D1";
  const lastTime = last ? istUtcText(last.time * 1000) : null;
  const firstTime = first ? istUtcText(first.time * 1000) : null;
  const multi = count > 1;

  return (
    <ChartFocusArea className={`chart-pane mt5-pane${active ? " active" : ""}${multi ? " multi" : ""}`} dataPane={index}
      label={`Chart ${index + 1}${symbol ? `, ${symbol} ${timeframe}` : ""}`} onKey={onKey} onPointerDown={() => { if (!active) onActivate(index); }}>
      {multi && (
        <div className="pane-head" role="group" aria-label={`Chart ${index + 1}`}>
          <button type="button" className="pane-title" aria-pressed={active} onClick={() => onActivate(index)}>
            <span className="caption">Chart {index + 1}</span> <strong>{symbol || "empty"}</strong> <span className="caption">{timeframe}</span>
            {replay.active && <span className="caption"> · replay</span>}
          </button>
        </div>
      )}
      {infoError !== "" && <Banner tone="danger" text={infoError} />}
      {series.error !== null && <Banner tone="danger" text={series.error} action={{ label: "Retry", onClick: series.reload }} />}
      {series.progress && (
        <div className="mt5-progress" role="status" aria-label="History loading">
          <span className="ui-skeleton mt5-progress-bar" aria-hidden="true" />
          <span>{series.progress.note}</span>
        </div>
      )}

      <div className={`chart-canvas-wrap${layers.panes.length > 0 ? " has-oscillator" : ""}`} aria-busy={series.loading}>
        <ChartPanel
          bars={shown}
          timeframe={timeframe}
          view={view}
          follow={!replay.active}
          overlays={overlays}
          panes={layers.panes}
          digits={info?.digits}
          showUtc
          priceLines={priceLines}
          forming={forming}
          markers={allMarks}
          onNearStart={loadEarlier}
          onAnchorChange={() => undefined}
          drawings={drawings.visibleDrawings}
          stamp={drawings.stamp}
          magnet={drawings.magnet}
          locked={drawings.locked}
          tool={active ? drawings.tool : "select"}
          selectedDrawingId={active ? drawings.selectedDrawingId : null}
          replay={replay.active}
          onDrawingsChange={drawings.changeDrawings}
          onSelectDrawing={drawings.setSelectedDrawingId}
          onToolChange={drawings.setTool}
          syncTime={syncTime}
          onCrosshairTime={(time) => {
            pointerTime.current = time;
            setPointerBar(time);
            onCrosshairTime(index, time);
          }}
        />
        {series.loading && <div className="chart-state"><span className="ui-skeleton" role="status" aria-label="Loading chart" /></div>}
        {symbol === "" && <div className="chart-state"><p className="ui-field-hint">Search for a symbol in the toolbar to open its chart.</p></div>}
        {!series.loading && shown.length === 0 && symbol !== "" && series.error === null && !series.progress && (
          <div className="chart-state"><p className="ui-field-hint">No stored bars for this range yet.</p></div>
        )}
      </div>

      <WorkspaceSlot name="controls" active={active}>
        <SymbolSearch connectionId={connectionId} current={symbol} onPick={chooseSymbol} />
        <div className="chip-row" role="group" aria-label="Timeframe">
          {MT5_TIMEFRAMES.map((tf) => (
            <Button key={tf} className={`chip${tf === timeframe ? " active" : ""}`} aria-pressed={tf === timeframe} onClick={() => setTimeframe(tf)}>{tf}</Button>
          ))}
        </div>
        {symbol !== "" && (
          <Button onClick={onToggleWatch} aria-pressed={watched} title={watched ? "Remove from the watch list" : "Watch this symbol to get live bid and ask"}>
            {watched ? "★ Watching" : "☆ Watch for live prices"}
          </Button>
        )}
        {replay.active ? <Badge variant="review">REPLAY</Badge> : <Badge variant="reviewed">LIVE</Badge>}
      </WorkspaceSlot>

      <WorkspaceSlot name="indicators" active={active}>
        <Mt5IndicatorManager specs={specs} onChange={onSpecs} errors={indicatorErrors} />
        <Mt5TlbPanel settings={tlb} onChange={onTlb} overlay={tlbState.overlay} error={tlbState.error} />
      </WorkspaceSlot>

      <WorkspaceSlot name="replay" active={active}>
        <ReplayBar
          active={replay.active} busy={replay.busy} playing={replay.playing} speed={replay.speed} onSpeed={replay.setSpeed}
          speeds={MT5_REPLAY_SPEEDS} withTime dateLabel="Replay start (IST)"
          cursorLabel={replay.active && last ? `${formatIst(last.time, intraday)} (${istUtcText(last.time * 1000).utc})` : null}
          onStart={(value) => void startReplayAt(value)}
          onStartHere={() => void startAtPointer()} startHereDisabled={pointerBar === null || symbol === ""}
          onStep={(direction) => (direction < 0 ? replay.back() : void replay.forward())}
          onTogglePlay={replay.togglePlay} onExit={replay.exit} onJumpToLive={jumpToLive}
        />
        {replay.active && <span className="caption">REPLAY · bars after the replay position are hidden. Live prices are off.</span>}
        {replay.message !== "" && <span className="ui-field-hint" role="status">{replay.message}</span>}
      </WorkspaceSlot>

      <WorkspaceSlot name="drawing" active={active}>
        <DrawingToolbar tool={drawings.tool} hasSelection={drawings.selectedDrawingId !== null} count={drawings.drawings.length} replay={replay.active}
          stamp={drawings.stamp} hidden={drawings.hidden} onTool={drawings.setTool} onStamp={drawings.setStamp} onHidden={drawings.toggleHidden}
          magnet={drawings.magnet} locked={drawings.locked} onMagnet={drawings.toggleMagnet} onLocked={drawings.toggleLocked}
          onDelete={drawings.deleteSelected} onClear={drawings.clearAll} />
      </WorkspaceSlot>

      <WorkspaceSlot name="status" active={active}>
        <span>{shown.length.toLocaleString("en-US")} closed bars</span>
        {firstTime && first && <span title={firstTime.utc}>from {formatIst(first.time, intraday)}</span>}
        {lastTime && last && <span title={lastTime.utc}>last {formatIst(last.time, intraday)}</span>}
        {forming !== null && !replay.active && <span className="mt5-forming-note" title="Built from live quotes for display. It is not stored and no indicator uses it.">hollow candle: forming, not closed</span>}
        {series.exhausted && <span>No older history from the broker.</span>}
        {capped && <span>{BAR_CAP_NOTE}</span>}
        {quote !== null && !replay.active && !quoteLive && <span className="mt5-stale">Quote is stale</span>}
        {!watched && !replay.active && symbol !== "" && <span className="ui-field-hint">Not watched: no live bid and ask.</span>}
      </WorkspaceSlot>

      <WorkspaceSlot name="info" active={active}>
        {info ? <Mt5SymbolDetails symbol={info} /> : <p className="ui-field-hint">{symbol === "" ? "No symbol on this chart yet." : "Reading the symbol..."}</p>}
      </WorkspaceSlot>
    </ChartFocusArea>
  );
}
