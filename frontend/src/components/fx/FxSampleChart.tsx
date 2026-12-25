import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getFxMarket, listFxCandles, listFxPairs, seedFxPairs, type FxCandleRow, type FxMarket, type FxPair } from "../../api/fx";
import { TIMEFRAMES, type Timeframe } from "../../api/types";
import { atBarCap, BAR_CAP_NOTE, mergeBars, type Bar } from "../../lib/candles";
import type { LayoutCount } from "../../lib/chartLayout";
import type { ChartKeyAction } from "../../lib/chartKeys";
import { errorText } from "../../lib/connections";
import { drawingsKey } from "../../lib/drawingsStore";
import { ZONE_NOTE, cursorSeconds, formatChartTime, formatPrice, fxMarketText, isSynthetic, lastQuote, sourceLabel, toFxBars, type ChartZone } from "../../lib/fx";
import { placeHash, placeOf } from "../../lib/nav";
import { ownerGate } from "../../lib/shell";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { ChartFocusArea, ChartWorkspace, WorkspaceHost, WorkspaceSlot, type WorkspaceTab } from "../chart/ChartWorkspace";
import { useNarrow } from "../chart/useNarrow";
import { ChartPanel, type ChartView, type PriceLineSpec } from "../ChartPanel";
import { DrawingToolbar } from "../DrawingToolbar";
import { ReplayBar } from "../ReplayBar";
import { useDrawings } from "../useDrawings";
import { FxHeader, PairSelect } from "./FxHeader";
import { useFxReplay } from "./useFxReplay";

const LAYOUT_KEY = "algo.fxSampleLayout.v1";
const PANE_TIMEFRAMES: Timeframe[] = ["60m", "15m", "1d", "5m"];

interface SampleLayout {
  count: LayoutCount;
  active: number;
  sync: boolean;
  panes: { pairId: string; timeframe: Timeframe }[];
}

function loadSampleLayout(): SampleLayout {
  const fallback: SampleLayout = { count: 1, active: 0, sync: false, panes: PANE_TIMEFRAMES.map((timeframe) => ({ pairId: "", timeframe })) };
  try {
    const raw = window.localStorage.getItem(LAYOUT_KEY);
    if (raw === null) return fallback;
    const p = JSON.parse(raw) as Partial<SampleLayout>;
    const count = p.count === 2 || p.count === 4 ? p.count : 1;
    return {
      count,
      active: typeof p.active === "number" && p.active >= 0 && p.active < count ? p.active : 0,
      sync: p.sync === true,
      panes: fallback.panes.map((f, i) => {
        const s = Array.isArray(p.panes) ? p.panes[i] : undefined;
        return {
          pairId: typeof s?.pairId === "string" ? s.pairId : "",
          timeframe: typeof s?.timeframe === "string" && (TIMEFRAMES as readonly string[]).includes(s.timeframe) ? s.timeframe : f.timeframe,
        };
      }),
    };
  } catch {
    return fallback;
  }
}

function saveSampleLayout(layout: SampleLayout): void {
  try {
    window.localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
  } catch {
    // Kept for this visit only.
  }
}

/** Mid-price rows to chart bars (the sample has no volume). */
function toBars(rows: FxCandleRow[]): Bar[] {
  return toFxBars(rows).map((b) => ({ ...b, volume: 0 }));
}

/**
 * The Forex sample's data: the newest page of a pair's bars (kept as rows for its bid and ask) and older
 * pages loaded as the chart is scrolled left, up to the bar cap.
 */
function useFxSampleSeries(pairId: string, timeframe: Timeframe, onLoaded: () => void) {
  const [rows, setRows] = useState<FxCandleRow[] | null>(null);
  const [bars, setBars] = useState<Bar[]>([]);
  const [error, setError] = useState("");
  const [exhausted, setExhausted] = useState(false);
  const run = useRef(0);
  const earlierBusy = useRef(false);
  const barsRef = useRef<Bar[]>([]);
  barsRef.current = bars;
  const loadedRef = useRef(onLoaded);
  loadedRef.current = onLoaded;

  const load = useCallback(async () => {
    if (pairId === "") return;
    const mine = ++run.current;
    earlierBusy.current = false;
    setRows(null);
    setBars([]);
    setError("");
    setExhausted(false);
    try {
      const got = await listFxCandles(pairId, timeframe);
      if (mine !== run.current) return;
      setRows(got);
      setBars(toBars(got));
      // The first request creates the pair's history, so its data source may have changed.
      loadedRef.current();
    } catch (err) {
      if (mine === run.current) setError(errorText(err));
    }
  }, [pairId, timeframe]);

  useEffect(() => {
    void load();
  }, [load]);

  const loadEarlier = useCallback(async () => {
    const first = barsRef.current[0];
    if (!first || earlierBusy.current || exhausted || atBarCap(barsRef.current)) return;
    const mine = run.current;
    earlierBusy.current = true;
    try {
      const older = await listFxCandles(pairId, timeframe, { to: new Date((first.time - 1) * 1000).toISOString() });
      if (mine !== run.current) return;
      if (older.length === 0) setExhausted(true);
      else setBars((prev) => mergeBars(prev, toBars(older)));
    } catch (err) {
      if (mine === run.current) setError(errorText(err));
    } finally {
      if (mine === run.current) earlierBusy.current = false;
    }
  }, [pairId, timeframe, exhausted]);

  return { rows, bars, error, exhausted, load, loadEarlier };
}

interface PaneProps {
  index: number;
  count: number;
  active: boolean;
  pair: FxPair | null;
  pairs: FxPair[];
  timeframe: Timeframe;
  zone: ChartZone;
  onPair: (index: number, pairId: string) => void;
  onTimeframe: (index: number, timeframe: Timeframe) => void;
  onLoaded: () => void;
  syncTime: number | null;
  onCrosshairTime: (index: number, time: number | null) => void;
  onActivate: (index: number) => void;
  onReplayChange: (index: number, replaying: boolean) => void;
}

/** One sample chart: mid-price candles of a built-in pair with the latest (or cursor) bid and ask as lines. */
function FxSamplePane({ index, count, active, pair, pairs, timeframe, zone, onPair, onTimeframe, onLoaded, syncTime, onCrosshairTime, onActivate, onReplayChange }: PaneProps) {
  const pairId = pair?.instrument_id ?? "";
  const series = useFxSampleSeries(pairId, timeframe, onLoaded);
  const replay = useFxReplay(pairId, timeframe);
  const [view, setView] = useState<ChartView>({ key: 0 });
  useEffect(() => setView((v) => ({ key: v.key + 1, align: "end" })), [pairId, timeframe, replay.active]);
  useEffect(() => {
    onReplayChange(index, replay.active);
    return () => onReplayChange(index, false);
  }, [index, replay.active, onReplayChange]);

  const replayBars = useMemo(() => toBars(replay.rows), [replay.rows]);
  const shown = replay.active ? replayBars : series.bars;
  // In replay only the replay rows are quoted, so bid and ask follow the cursor bar.
  const quoteRows = replay.active ? replay.rows : series.rows;
  const quote = useMemo(() => (pair && quoteRows ? lastQuote(quoteRows, pair.pip_size) : null), [pair, quoteRows]);
  const priceLines = useMemo<PriceLineSpec[]>(() => {
    if (!quote) return [];
    const lines: PriceLineSpec[] = [];
    const ask = Number(quote.ask);
    const bid = Number(quote.bid);
    if (Number.isFinite(ask)) lines.push({ key: "ask", price: ask, title: "Ask", color: "--down" });
    if (Number.isFinite(bid)) lines.push({ key: "bid", price: bid, title: "Bid", color: "--up" });
    return lines;
  }, [quote]);
  const cursor = replay.active ? cursorSeconds(replay.rows) : null;
  const precision = pair?.quote_precision ?? 5;
  const loading = series.rows === null && series.error === "" && pairId !== "";
  const drawings = useDrawings(pairId !== "" ? drawingsKey(`fx.${pairId}`, timeframe) : null, active);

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

  const multi = count > 1;
  const label = pair ? `${pair.symbol} ${timeframe} mid-price chart` : "Forex chart";
  return (
    <ChartFocusArea className={`chart-pane fx-pane${active ? " active" : ""}${multi ? " multi" : ""}`} dataPane={index} label={label}
      onKey={onKey} onPointerDown={() => { if (!active) onActivate(index); }}>
      {multi && (
        <div className="pane-head" role="group" aria-label={`Chart ${index + 1}`}>
          <button type="button" className="pane-title" aria-pressed={active} onClick={() => onActivate(index)}>
            <span className="caption">Chart {index + 1}</span> <strong>{pair?.symbol ?? "empty"}</strong> <span className="caption">{timeframe}</span>
            {replay.active && <span className="caption"> · replay</span>}
          </button>
        </div>
      )}
      {series.error !== "" && <Banner tone="danger" text={series.error} action={{ label: "Retry", onClick: () => void series.load() }} />}
      <div className="chart-canvas-wrap" aria-busy={loading}>
        <ChartPanel
          bars={shown}
          timeframe={timeframe}
          view={view}
          follow={!replay.active}
          overlays={[]}
          panes={[]}
          digits={precision}
          zone={zone}
          lastLabel="Mid"
          noVolume
          priceLines={priceLines}
          markers={[]}
          onNearStart={() => { if (!replay.active) void series.loadEarlier(); }}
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
          onCrosshairTime={(time) => onCrosshairTime(index, time)}
        />
        {loading && <div className="chart-state"><p className="ui-field-hint" role="status">Loading bars. The first load of a pair builds its history and can take a few seconds.</p></div>}
        {series.rows !== null && shown.length === 0 && <div className="chart-state"><p className="ui-field-hint">No bars for this pair and timeframe.</p></div>}
      </div>

      <WorkspaceSlot name="controls" active={active}>
        <PairSelect pairs={pairs} value={pairId} onChange={(id) => onPair(index, id)} />
        <SelectField label="Timeframe" value={timeframe} onValueChange={(v) => onTimeframe(index, v as Timeframe)} options={TIMEFRAMES.map((t) => ({ value: t }))} />
      </WorkspaceSlot>
      <WorkspaceSlot name="replay" active={active}>
        <ReplayBar
          active={replay.active}
          busy={replay.busy}
          playing={replay.playing}
          speed={replay.speed}
          onSpeed={replay.setSpeed}
          cursorLabel={cursor === null ? null : `${formatChartTime(cursor, zone)} ${zone}`}
          onStart={(date) => void replay.start(date)}
          onStep={(direction) => (direction < 0 ? replay.back() : void replay.forward())}
          onTogglePlay={replay.togglePlay}
          onExit={replay.exit}
          dateLabel="Replay start date (UTC)"
        />
        {replay.active && <span className="caption">Replay · bars after the cursor are hidden. Bid and ask are the cursor bar&apos;s.</span>}
        {replay.message !== "" && <span className="ui-field-hint" role="status">{replay.message}</span>}
      </WorkspaceSlot>
      <WorkspaceSlot name="drawing" active={active}>
        <DrawingToolbar tool={drawings.tool} hasSelection={drawings.selectedDrawingId !== null} count={drawings.drawings.length} replay={replay.active}
          stamp={drawings.stamp} hidden={drawings.hidden} onTool={drawings.setTool} onStamp={drawings.setStamp} onHidden={drawings.toggleHidden}
          magnet={drawings.magnet} locked={drawings.locked} onMagnet={drawings.toggleMagnet} onLocked={drawings.toggleLocked}
          onDelete={drawings.deleteSelected} onClear={drawings.clearAll} />
      </WorkspaceSlot>
      <WorkspaceSlot name="status" active={active}>
        <span>{shown.length.toLocaleString("en-US")} bars</span>
        <span>{ZONE_NOTE[zone]}</span>
        {series.exhausted && <span>No older bars.</span>}
        {atBarCap(series.bars) && <span>{BAR_CAP_NOTE}</span>}
      </WorkspaceSlot>
      <WorkspaceSlot name="info" active={active}>
        <div className="ui-kpi-grid cw-kpis">
          <KpiCard label="Bid" loading={loading} value={formatPrice(quote?.bid ?? null, precision)} context="You sell at this price" />
          <KpiCard label="Ask" loading={loading} value={formatPrice(quote?.ask ?? null, precision)} context="You buy at this price" />
          <KpiCard label="Spread" loading={loading} value={quote ? `${quote.spreadPips} pips` : "--"} context={replay.active ? "Ask minus bid on the cursor bar" : "Ask minus bid on the latest bar"} />
          <KpiCard label="Data" loading={loading} value={pair ? sourceLabel(pair.data_source) : "--"} context={pair ? `1 pip = ${pair.pip_size}` : ""} />
        </div>
      </WorkspaceSlot>
    </ChartFocusArea>
  );
}

/** Forex pairs and chart (B-24) on the shared workspace: built-in pairs with synthetic or CSV mid prices. */
/** The chart's one warning about sample data: a toolbar badge, with the sentence in the Info tab (one-banner rule, docs/30 section 5). */
const SYNTHETIC_NOTE = "SYNTHETIC prices: generated for testing, not real market prices. Load CSV history for real data.";

export function FxSampleChart({ role, headless = false }: { role: string | null; headless?: boolean }) {
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
  const [market, setMarket] = useState<FxMarket | null>(null);
  const [marketFailed, setMarketFailed] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [zone, setZone] = useState<ChartZone>("UTC");
  const [layout, setLayout] = useState<SampleLayout>(loadSampleLayout);
  const [replaying, setReplaying] = useState<number[]>([]);
  const [crosshair, setCrosshair] = useState<{ index: number; time: number } | null>(null);
  const narrow = useNarrow();
  const gate = ownerGate(role);

  useEffect(() => saveSampleLayout(layout), [layout]);

  const loadPairs = useCallback(async () => {
    setError("");
    try {
      setPairs((await listFxPairs()).items);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void loadPairs();
    getFxMarket().then(setMarket).catch(() => setMarketFailed(true));
  }, [loadPairs]);

  const refreshPairs = useCallback(() => {
    listFxPairs().then((r) => setPairs(r.items)).catch(() => undefined);
  }, []);

  async function createPairs() {
    setBusy(true);
    try {
      await seedFxPairs();
      await loadPairs();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const onPair = useCallback((index: number, pairId: string) => setLayout((l) => ({ ...l, panes: l.panes.map((p, i) => (i === index ? { ...p, pairId } : p)) })), []);
  const onTimeframe = useCallback((index: number, timeframe: Timeframe) => setLayout((l) => ({ ...l, panes: l.panes.map((p, i) => (i === index ? { ...p, timeframe } : p)) })), []);
  const activate = useCallback((index: number) => setLayout((l) => (index < l.count ? { ...l, active: index } : l)), []);
  const onReplayChange = useCallback((index: number, on: boolean) => {
    setReplaying((prev) => (on ? (prev.includes(index) ? prev : [...prev, index]) : prev.filter((i) => i !== index)));
  }, []);
  const onCrosshairTime = useCallback((index: number, time: number | null) => setCrosshair(time === null ? null : { index, time }), []);

  const status = fxMarketText(market, marketFailed);
  const pairOf = (id: string) => pairs?.find((p) => p.instrument_id === id) ?? pairs?.[0] ?? null;
  const activePair = pairOf(layout.panes[layout.active].pairId);
  const shownCount = narrow ? 1 : layout.count;
  const indexes = narrow ? [layout.active] : Array.from({ length: layout.count }, (_, i) => i);

  const synthetic = activePair !== null && activePair !== undefined && isSynthetic(activePair.data_source);
  const railTabs: WorkspaceTab[] = [{
    id: "info", label: "Info", content: (
      <>
        <div className="fx-status"><StatusPill tone={status.tone}>{status.text}</StatusPill>{market && <span className="ui-field-hint">{market.hours}</span>}</div>
        {synthetic && <p className="ui-field-hint">{SYNTHETIC_NOTE}</p>}
        <WorkspaceHost name="info" className="cw-info-host" />
        <section className="cw-info" aria-label="Pairs">
          <h3>Pairs</h3>
          <DataTable label="Forex pairs" dense rows={pairs ?? []} rowKey={(p) => p.instrument_id} columns={[
            { key: "symbol", label: "Pair", render: (p: FxPair) => <Button variant="ghost" onClick={() => onPair(layout.active, p.instrument_id)} aria-pressed={p.instrument_id === activePair?.instrument_id}>{p.symbol}</Button> },
            { key: "pip", label: "Pip", numeric: true, render: (p) => p.pip_size },
            { key: "spread", label: "Typical spread", numeric: true, render: (p) => `${p.typical_spread_pips} pips` },
            { key: "source", label: "Data", render: (p) => <Badge variant={isSynthetic(p.data_source) ? "synthetic" : p.data_source === "" ? "status" : "real"}>{sourceLabel(p.data_source)}</Badge> },
          ]} />
        </section>
      </>
    ),
  }];

  const zoneButtons = (
    <>
      <div className="fx-zone" role="group" aria-label="Chart time zone">
        {(["UTC", "IST"] as const).map((z) => (
          <Button key={z} variant={zone === z ? "primary" : "secondary"} aria-pressed={zone === z} onClick={() => setZone(z)}>{z}</Button>
        ))}
      </div>
      {synthetic && <Badge variant="synthetic" title={SYNTHETIC_NOTE}>SYNTHETIC</Badge>}
    </>
  );

  return (
    <div className={headless ? "fx-sample" : "fx-page chart-page"}>
      {!headless && <FxHeader title="Forex pairs and chart" text="Mid-price candles with the latest bid and ask. Choose UTC or IST for the time axis." />}
      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void loadPairs() }} />}
      {pairs !== null && pairs.length === 0 && (
        <>
          <Banner tone="info" text="No Forex pairs exist yet. The owner can create the default pairs." />
          <div className="connections-actions">
            <Button variant="primary" onClick={() => void createPairs()} disabled={gate.disabled} busy={busy} title={gate.hint ?? undefined}>Create default pairs</Button>
            {gate.hint !== null && <span className="ui-field-hint">{gate.hint}</span>}
          </div>
        </>
      )}
      {pairs === null && error === "" && <p className="ui-field-hint" role="status">Loading pairs...</p>}
      {pairs !== null && pairs.length > 0 && (
        <ChartWorkspace
          name="Forex sample"
          layout={layout.count}
          onLayout={(count) => setLayout((l) => ({ ...l, count, active: l.active < count ? l.active : 0 }))}
          syncCrosshair={layout.sync}
          onSyncCrosshair={(sync) => setLayout((l) => ({ ...l, sync }))}
          newTabHref={`${window.location.origin}/${placeHash(placeOf("forex", "chart"))}`}
          replay
          replaying={replaying.includes(layout.active)}
          lead={zoneButtons}
          railTabs={railTabs}
          dockTabs={[]}
          paneLabels={layout.panes.map((p, i) => `Chart ${i + 1} · ${pairOf(p.pairId)?.symbol ?? ""}`)}
          active={layout.active}
          onActivate={activate}
        >
          <div className={`chart-grid layout-${shownCount}`} data-layout={shownCount}>
            {indexes.map((index) => (
              <FxSamplePane
                key={index}
                index={index}
                count={shownCount}
                active={index === layout.active}
                pair={pairOf(layout.panes[index].pairId)}
                pairs={pairs}
                timeframe={layout.panes[index].timeframe}
                zone={zone}
                onPair={onPair}
                onTimeframe={onTimeframe}
                onLoaded={refreshPairs}
                syncTime={layout.sync && crosshair !== null && crosshair.index !== index ? crosshair.time : null}
                onCrosshairTime={onCrosshairTime}
                onActivate={activate}
                onReplayChange={onReplayChange}
              />
            ))}
          </div>
        </ChartWorkspace>
      )}
    </div>
  );
}
