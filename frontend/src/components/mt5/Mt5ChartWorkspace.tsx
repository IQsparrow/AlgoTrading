import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { getMe } from "../../api/auth";
import { errorMessage } from "../../api/client";
import {
  getMt5Indicator, getMt5Symbol, getMt5Watch, listMt5Connections, listMt5Symbols, putMt5Watch,
  MT5_TIMEFRAMES, type Mt5Connection, type Mt5IndicatorResponse, type Mt5Symbol, type Mt5Timeframe,
} from "../../api/mt5";
import type { Bar } from "../../lib/candles";
import { formatIst } from "../../lib/candles";
import { POLL_MS } from "../../lib/mt5";
import {
  chartHash, chartHref, DEFAULT_LAYOUT, drawingScope, isoSeconds, layoutKey, loadLayout, saveLayout, updateForming,
  type ParsedRoute, type WorkspaceLayout,
} from "../../lib/mt5Chart";
import { buildIndicatorLayers, specQuery, specSignature, type IndicatorSpec } from "../../lib/mt5Indicators";
import { botMarkers } from "../../lib/mt5Bots";
import { decodeTlb, DEFAULT_TLB, loadTlb, saveTlb, tlbKey, tlbLines, tlbMarkers, type TlbSettings } from "../../lib/mt5Tlb";
import { istUtcText, quoteStatus, toggleWatch } from "../../lib/mt5Market";
import { drawingsKey } from "../../lib/drawingsStore";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ChartPanel, type ChartView, type PriceLineSpec } from "../ChartPanel";
import { DrawingToolbar } from "../DrawingToolbar";
import { ReplayBar } from "../ReplayBar";
import { useDrawings } from "../useDrawings";
import { Mt5AccountPanel } from "./Mt5AccountPanel";
import { Mt5IndicatorManager } from "./Mt5IndicatorManager";
import { Mt5TlbPanel } from "./Mt5TlbPanel";
import { useMt5Tlb } from "./useMt5Tlb";
import { Mt5ConnectionLine } from "./Mt5ConnectionLine";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { Mt5OrderTicket } from "./Mt5OrderTicket";
import { Mt5KillSwitch, Mt5RiskPanel } from "./Mt5RiskPanel";
import { Mt5WatchPanel } from "./Mt5WatchPanel";
import { FAST_POLL_MS, LIVE_POLL_MS, useMt5Live, useMt5OrdersLog, useMt5Risk } from "./useMt5Orders";
import { useMt5Quotes } from "./useMt5Quotes";
import { MT5_REPLAY_SPEEDS, useMt5Replay } from "./useMt5Replay";
import { useMt5Series } from "./useMt5Series";

const SEARCH_DELAY_MS = 250;
const INDICATOR_LIMIT = 5000;
const PRICE_PANE_PX = 440;
const OSCILLATOR_PX = 160;
const BID_COLOR = "#26a69a";
const ASK_COLOR = "#ef5350";
const ENTRY_COLOR = "#42a5f5";

/** Search the connection's symbols without leaving the chart. */
export function SymbolSearch({ connectionId, current, onPick }: { connectionId: string; current: string; onPick: (name: string) => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Mt5Symbol[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const query = text.trim();
    if (query === "") {
      setFound([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      listMt5Symbols(connectionId, { search: query, active: true, limit: 8 })
        .then((page) => active && setFound(page.items))
        .catch(() => active && setFound([]));
    }, SEARCH_DELAY_MS);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [connectionId, text]);

  function pick(name: string) {
    onPick(name);
    setText("");
    setOpen(false);
  }
  return (
    <div className="mt5-search">
      <label>Symbol
        <input aria-label="Search symbols" value={text} placeholder={current === "" ? "Search a symbol" : `${current} · search another`} maxLength={64} autoComplete="off"
          onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
          onKeyDown={(e) => { if (e.key === "Enter" && found[0]) pick(found[0].name); if (e.key === "Escape") setOpen(false); }} />
      </label>
      {open && found.length > 0 && (
        <ul className="mt5-search-list" role="listbox" aria-label="Matching symbols">
          {found.map((s) => (
            <li key={s.name} role="option" aria-selected={s.name === current}>
              <button type="button" onClick={() => pick(s.name)}><strong>{s.name}</strong> <span className="ui-field-hint">{s.description}</span></button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * The chart workspace for broker (MT5) symbols (docs/29 section 11): closed bars from the store, history
 * loaded on demand, live bid and ask with a forming candle that is marked as not closed, indicators,
 * drawings, bar replay and the account. Read-only: there is no order control anywhere on this screen.
 */
export function Mt5ChartWorkspace({ route, onBack, embedded = false }: { route: ParsedRoute; onBack: () => void; embedded?: boolean }) {
  const [userId, setUserId] = useState<string | null>(null);
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [layout, setLayout] = useState<WorkspaceLayout | null>(null);
  const [tlb, setTlb] = useState<TlbSettings>(DEFAULT_TLB);
  const [symbol, setSymbol] = useState(route.symbol);
  const [info, setInfo] = useState<Mt5Symbol | null>(null);
  const [infoError, setInfoError] = useState("");
  const [watch, setWatch] = useState<string[]>([]);
  const [watchNote, setWatchNote] = useState("");
  const [responses, setResponses] = useState<Record<string, Mt5IndicatorResponse>>({});
  const [indicatorErrors, setIndicatorErrors] = useState<Record<string, string>>({});
  const [forming, setForming] = useState<Bar | null>(null);
  const [view, setView] = useState<ChartView>({ key: 0 });
  const [paused, setPaused] = useState(false);
  const pointerTime = useRef<number | null>(null);
  const [pointerBar, setPointerBar] = useState<number | null>(null);
  const inFlight = useRef(false);

  const connectionId = route.connection;
  const timeframe: Mt5Timeframe = layout?.timeframe ?? route.timeframe ?? DEFAULT_LAYOUT.timeframe;

  useEffect(() => {
    getMe().then((me) => setUserId(me.id)).catch((err) => setLoadError(errorMessage(err)));
  }, []);

  // What was saved for this user and connection comes back; the address wins for the timeframe.
  useEffect(() => {
    if (userId === null) return;
    const saved = loadLayout(window.localStorage, layoutKey(userId, connectionId));
    setLayout({ ...saved, timeframe: route.timeframe ?? saved.timeframe });
    // A bot opens its chart with its own model settings; otherwise what was saved comes back.
    setTlb(decodeTlb(route.tlb ?? null) ?? loadTlb(window.localStorage, tlbKey(userId, connectionId)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, connectionId]);

  useEffect(() => {
    if (userId !== null) saveTlb(window.localStorage, tlbKey(userId, connectionId), tlb);
  }, [userId, connectionId, tlb]);

  useEffect(() => {
    if (userId !== null && layout !== null) saveLayout(window.localStorage, layoutKey(userId, connectionId), layout);
  }, [userId, connectionId, layout]);

  useEffect(() => {
    if (symbol !== "" && !embedded) window.history.replaceState(null, "", chartHash({ connection: connectionId, symbol, timeframe }));
  }, [connectionId, symbol, timeframe, embedded]);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      setConnections((await listMt5Connections()).items);
      setLoadError("");
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void refresh();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const connection = connections?.find((c) => c.id === connectionId) ?? null;
  const offset = connection?.server_utc_offset_seconds ?? 0;

  useEffect(() => {
    let active = true;
    getMt5Watch(connectionId).then((w) => active && setWatch(w.symbols)).catch((err) => active && setWatchNote(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [connectionId]);

  useEffect(() => {
    setInfo(null);
    setInfoError("");
    if (symbol === "") return;
    let active = true;
    getMt5Symbol(connectionId, symbol).then((s) => active && setInfo(s)).catch((err) => active && setInfoError(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [connectionId, symbol]);

  const series = useMt5Series({ connectionId, symbol: layout !== null && infoError === "" ? symbol : "", timeframe, paused });
  const replay = useMt5Replay(series, timeframe);
  useEffect(() => setPaused(replay.active), [replay.active]);

  const quotes = useMt5Quotes(connectionId, true, watch.join("\n"));
  const quote = quotes.rows?.find((q) => q.symbol === symbol) ?? null;
  const quoteLive = quote !== null && quote.bid !== null && quote.ask !== null && quote.time_msc !== null && quoteStatus(quote.age_ms) === "live";

  // Orders: the app's own log (read every second so a status changes without a reload), the terminal's
  // positions and pending orders, and the risk settings. Reading speeds up while an order is on its way.
  const log = useMt5OrdersLog(connectionId);
  const live = useMt5Live(connectionId, true, log.busy ? FAST_POLL_MS : LIVE_POLL_MS);
  const riskState = useMt5Risk(connectionId);
  const [ordersOpen, setOrdersOpen] = useState(false);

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
    const next = updateForming(formingNow.current, timeframe, quote.bid, quote.ask, quote.time_msc, lastClosed, offset);
    formingNow.current = next;
    setForming(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [quote?.time_msc, quote?.bid, quote?.ask, quoteLive, replay.active, series.loading, timeframe, offset, lastClosed?.time]);
  useEffect(() => {
    formingNow.current = null;
    setForming(null);
  }, [symbol, timeframe]);
  const shown = replay.active ? replay.bars : series.bars;
  const last = shown[shown.length - 1];
  const cursorIso = last ? isoSeconds(last.time) : "";

  // Indicators read closed bars up to the last bar on screen, which is the replay position while replaying.
  const specs = useMemo(() => layout?.indicators ?? [], [layout]);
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
  const tlbState = useMt5Tlb(connectionId, infoError === "" ? symbol : "", timeframe, cursorIso, tlb);
  const overlays = useMemo(() => [...layers.overlays, ...tlbLines(tlbState.overlay, shown)], [layers.overlays, tlbState.overlay, shown]);

  const priceLines = useMemo<PriceLineSpec[]>(() => {
    if (replay.active) return [];
    const lines: PriceLineSpec[] = [];
    if (quoteLive && quote !== null && quote.bid !== null && quote.ask !== null) {
      lines.push({ key: "ask", price: Number(quote.ask), title: "Ask", color: ASK_COLOR }, { key: "bid", price: Number(quote.bid), title: "Bid", color: BID_COLOR });
    }
    // Open positions and pending orders of this symbol, with their stops. Numbers here are for drawing only.
    for (const p of live.positions ?? []) {
      if (p.symbol !== symbol) continue;
      lines.push({ key: `p${p.ticket}`, price: Number(p.price_open), title: `${p.side.toUpperCase()} ${p.volume}`, color: ENTRY_COLOR });
      if (Number(p.sl) > 0) lines.push({ key: `p${p.ticket}-sl`, price: Number(p.sl), title: `SL ${p.ticket}`, color: ASK_COLOR });
      if (Number(p.tp) > 0) lines.push({ key: `p${p.ticket}-tp`, price: Number(p.tp), title: `TP ${p.ticket}`, color: BID_COLOR });
    }
    for (const o of live.orders ?? []) {
      if (o.symbol !== symbol) continue;
      lines.push({ key: `o${o.ticket}`, price: Number(o.price), title: `${o.type.replace(/_/g, " ")} ${o.volume}`, color: ENTRY_COLOR });
      if (Number(o.sl) > 0) lines.push({ key: `o${o.ticket}-sl`, price: Number(o.sl), title: `SL ${o.ticket}`, color: ASK_COLOR });
      if (Number(o.tp) > 0) lines.push({ key: `o${o.ticket}-tp`, price: Number(o.tp), title: `TP ${o.ticket}`, color: BID_COLOR });
    }
    return lines;
  }, [replay.active, quoteLive, quote, live.positions, live.orders, symbol]);

  // Entries and exits of the strategy bots on this symbol, from their carried-out orders. Only bars on screen get a mark.
  const botMarks = useMemo(() => botMarkers(log.items ?? [], symbol, shown), [log.items, symbol, shown]);
  const modelMarks = useMemo(() => tlbMarkers(tlbState.overlay, shown), [tlbState.overlay, shown]);
  const allMarks = useMemo(() => [...botMarks, ...modelMarks].sort((a, b) => a.time - b.time), [botMarks, modelMarks]);

  const user = userId ?? "anonymous";
  const drawingsStorageKey = symbol !== "" && userId !== null ? drawingsKey(drawingScope(user, connectionId, symbol), timeframe) : null;
  const drawings = useDrawings(drawingsStorageKey, true);

  const newView = useCallback((time?: number) => setView((prev) => ({ key: prev.key + 1, time, align: "end" })), []);
  useEffect(() => newView(), [symbol, timeframe, newView]);

  function setTimeframe(next: Mt5Timeframe) {
    replay.exit();
    setLayout((prev) => (prev ? { ...prev, timeframe: next } : prev));
  }

  function chooseSymbol(name: string) {
    replay.exit();
    setSymbol(name);
  }

  function changeIndicators(next: IndicatorSpec[]) {
    setLayout((prev) => (prev ? { ...prev, indicators: next } : prev));
  }

  async function toggleThisWatch() {
    const change = toggleWatch(watch, symbol);
    if (change.error) {
      setWatchNote(change.error);
      return;
    }
    const before = watch;
    setWatch(change.next);
    setWatchNote("");
    try {
      setWatch((await putMt5Watch(connectionId, change.next)).symbols);
    } catch (err) {
      setWatch(before);
      setWatchNote(errorMessage(err));
    }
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

  // Left and Right step the replay, Space plays or pauses it.
  useEffect(() => {
    if (!replay.active) return;
    const onKey = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (event.key === "ArrowRight") {
        event.preventDefault();
        void replay.forward();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        replay.back();
      } else if (event.key === " ") {
        event.preventDefault();
        replay.togglePlay();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [replay]);

  const watched = watch.includes(symbol);
  const first = shown[0];
  const intraday = timeframe !== "D1";
  const height = PRICE_PANE_PX + OSCILLATOR_PX * layers.panes.length;
  const lastTime = last ? istUtcText(last.time * 1000) : null;
  const firstTime = first ? istUtcText(first.time * 1000) : null;

  if (loadError !== "" && connections === null) return <div className="mt5-workspace"><Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => void refresh() }} /></div>;
  if (connections === null || layout === null) return <p className="ui-field-hint" role="status">Loading the chart...</p>;
  if (connection === null) {
    return (
      <div className="mt5-workspace">
        <Banner tone="danger" text="That MT5 connection was not found. It may belong to another user or have been deleted." />
        <Button onClick={onBack}>Back to the app</Button>
      </div>
    );
  }

  return (
    <div className="mt5-workspace" data-mode={replay.active ? "replay" : "live"}>
      <header className="mt5-ws-head">
        {!embedded && <Button variant="ghost" onClick={onBack}>Back to the app</Button>}
        <h2>{symbol === "" ? "Chart" : symbol} <span className="ui-field-hint">{timeframe}</span></h2>
        {replay.active ? <Badge variant="review">REPLAY</Badge> : <Badge variant="reviewed">LIVE</Badge>}
        <Badge variant="paper">{connection.is_demo === false ? "MT5 · NOT DEMO" : "MT5 · DEMO"}</Badge>
        <Mt5KillSwitch connection={connection} onChanged={() => { void refresh(); void riskState.reload(); }} />
        <Button onClick={() => window.open(chartHref({ connection: connectionId, symbol, timeframe }), "_blank", "noopener")} disabled={symbol === ""}>Open in new tab</Button>
      </header>
      <Mt5ConnectionLine connection={connection} />
      {connection.state === "offline" && <Banner tone="warn" text="The bridge is offline. Bars shown are the stored ones; prices are not live." />}

      <div className="mt5-ws-controls">
        <SymbolSearch connectionId={connectionId} current={symbol} onPick={chooseSymbol} />
        <div className="chip-row" role="group" aria-label="Timeframe">
          {MT5_TIMEFRAMES.map((tf) => (
            <Button key={tf} className={`chip${tf === timeframe ? " active" : ""}`} aria-pressed={tf === timeframe} onClick={() => setTimeframe(tf)}>{tf}</Button>
          ))}
        </div>
        {symbol !== "" && (
          <Button onClick={() => void toggleThisWatch()} aria-pressed={watched} title={watched ? "Remove from the watch list" : "Watch this symbol to get live bid and ask"}>
            {watched ? "★ Watching" : "☆ Watch for live prices"}
          </Button>
        )}
      </div>

      {watchNote !== "" && <Banner tone="warn" text={watchNote} onDismiss={() => setWatchNote("")} />}
      {infoError !== "" && <Banner tone="danger" text={infoError} />}
      {symbol === "" && <Banner tone="info" text="Search for a symbol above to open its chart." />}
      {series.error !== null && <Banner tone="danger" text={series.error} action={{ label: "Retry", onClick: series.reload }} />}
      {series.progress && (
        <div className="mt5-progress" role="status" aria-label="History loading">
          <span className="ui-skeleton mt5-progress-bar" aria-hidden="true" />
          <span>{series.progress.note}</span>
        </div>
      )}
      {replay.active && <Banner tone="warn" text="REPLAY · bars after the replay position are hidden. Live prices are off." />}
      {replay.message !== "" && <p className="ui-field-hint" role="status">{replay.message}</p>}

      <div className="mt5-ws-grid">
        <div className="mt5-ws-main">
          <DrawingToolbar tool={drawings.tool} hasSelection={drawings.selectedDrawingId !== null} count={drawings.drawings.length} replay={replay.active}
            onTool={drawings.setTool} onDelete={drawings.deleteSelected} />
          <div className="mt5-chart-box" style={{ "--mt5-height": `${height}px` } as CSSProperties} aria-busy={series.loading}>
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
              onNearStart={series.loadEarlier}
              onAnchorChange={() => undefined}
              drawings={drawings.drawings}
              tool={drawings.tool}
              selectedDrawingId={drawings.selectedDrawingId}
              replay={replay.active}
              onDrawingsChange={drawings.changeDrawings}
              onSelectDrawing={drawings.setSelectedDrawingId}
              onToolChange={drawings.setTool}
              onCrosshairTime={(time) => { pointerTime.current = time; setPointerBar(time); }}
            />
            {series.loading && <div className="chart-state"><span className="ui-skeleton" role="status" aria-label="Loading chart" /></div>}
            {!series.loading && shown.length === 0 && symbol !== "" && series.error === null && !series.progress && (
              <div className="chart-state"><p className="ui-field-hint">No stored bars for this range yet.</p></div>
            )}
          </div>
          <div className="mt5-ws-status" aria-label="Chart status">
            <span>{shown.length.toLocaleString("en-US")} closed bars</span>
            {firstTime && first && <span title={firstTime.utc}>from {formatIst(first.time, intraday)}</span>}
            {lastTime && last && <span title={lastTime.utc}>last {formatIst(last.time, intraday)}</span>}
            {forming !== null && !replay.active && <span className="mt5-forming-note" title="Built from live quotes for display. It is not stored and no indicator uses it.">hollow candle: forming, not closed</span>}
            {series.exhausted && <span>No older history from the broker.</span>}
            {quote !== null && !replay.active && !quoteLive && <span className="mt5-stale">Quote is stale</span>}
            {!watched && !replay.active && symbol !== "" && <span className="ui-field-hint">Not watched: no live bid and ask.</span>}
          </div>
          <div className="mt5-ws-replay">
            <ReplayBar
              active={replay.active} busy={replay.busy} playing={replay.playing} speed={replay.speed} onSpeed={replay.setSpeed}
              speeds={MT5_REPLAY_SPEEDS} withTime dateLabel="Replay start (IST)"
              cursorLabel={replay.active && last ? `${formatIst(last.time, intraday)} (${istUtcText(last.time * 1000).utc})` : null}
              onStart={(value) => void startReplayAt(value)}
              onStartHere={() => void startAtPointer()} startHereDisabled={pointerBar === null || symbol === ""}
              onStep={(direction) => (direction < 0 ? replay.back() : void replay.forward())}
              onTogglePlay={replay.togglePlay} onExit={replay.exit} onJumpToLive={jumpToLive}
            />
          </div>
        </div>

        <aside className="mt5-ws-side" aria-label="Chart tools">
          <Mt5OrderTicket connection={connection} symbol={info} bid={quoteLive ? quote?.bid ?? null : null} ask={quoteLive ? quote?.ask ?? null : null}
            watched={watched} risk={riskState.risk} log={log} onWatch={() => void toggleThisWatch()}
            onPlaced={() => { void log.reload(); void live.reload(); }} />
          <section className="ui-card" aria-label="Indicators">
            <h3>Indicators</h3>
            <Mt5IndicatorManager specs={specs} onChange={changeIndicators} errors={indicatorErrors} />
          </section>
          <Mt5TlbPanel settings={tlb} onChange={setTlb} overlay={tlbState.overlay} error={tlbState.error} />
          <Mt5WatchPanel connectionId={connectionId} watch={watch} current={symbol} quotes={quotes} onOpen={chooseSymbol}
            onRemove={(n) => { if (n === symbol) void toggleThisWatch(); else void putMt5Watch(connectionId, watch.filter((w) => w !== n)).then((w) => setWatch(w.symbols)).catch((err) => setWatchNote(errorMessage(err))); }} />
        </aside>
      </div>

      <section className="mt5-ws-account">
        <Button aria-expanded={layout.accountOpen} onClick={() => setLayout({ ...layout, accountOpen: !layout.accountOpen })}>
          {layout.accountOpen ? "Hide account" : "Show account (positions, orders, history)"}
        </Button>
        {layout.accountOpen && <Mt5AccountPanel connection={connection} live={live} log={log} onOrder={() => void log.reload()} />}
      </section>
      <section className="mt5-ws-account">
        <Button aria-expanded={ordersOpen} onClick={() => setOrdersOpen(!ordersOpen)}>
          {ordersOpen ? "Hide orders and risk" : `Orders log and risk settings (${log.total})`}
        </Button>
        {ordersOpen && (
          <>
            <Mt5OrdersLog log={log} />
            <Mt5RiskPanel connection={connection} risk={riskState.risk} error={riskState.error} save={riskState.save} />
          </>
        )}
      </section>
    </div>
  );
}
