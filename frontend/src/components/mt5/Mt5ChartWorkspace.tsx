import { useCallback, useEffect, useRef, useState } from "react";
import { getMe } from "../../api/auth";
import { errorMessage } from "../../api/client";
import { getMt5Watch, listMt5Connections, putMt5Watch, type Mt5Connection, type Mt5Symbol, type Mt5Timeframe } from "../../api/mt5";
import type { LayoutCount } from "../../lib/chartLayout";
import { accountKind, POLL_MS } from "../../lib/mt5";
import { chartHash, chartHref, layoutKey, loadLayout, saveLayout, type ParsedRoute, type WorkspaceLayout } from "../../lib/mt5Chart";
import type { IndicatorSpec } from "../../lib/mt5Indicators";
import { decodeTlb, DEFAULT_TLB, loadTlb, saveTlb, tlbKey, type TlbSettings } from "../../lib/mt5Tlb";
import { quoteStatus, toggleWatch } from "../../lib/mt5Market";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ChartWorkspace, WorkspaceHost, type WorkspaceTab } from "../chart/ChartWorkspace";
import { useNarrow } from "../chart/useNarrow";
import { Mt5AccountPanel } from "./Mt5AccountPanel";
import { Mt5BotDecisionsDock } from "./Mt5BotDecisionsDock";
import { Mt5ChartPane } from "./Mt5ChartPane";
import { Mt5ConnectionLine } from "./Mt5ConnectionLine";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { Mt5OrderTicket } from "./Mt5OrderTicket";
import { Mt5LimitsInUse } from "./Mt5RiskPanel";
import { Mt5WatchPanel } from "./Mt5WatchPanel";
import { FAST_POLL_MS, LIVE_POLL_MS, useMt5Live, useMt5OrdersLog, useMt5Risk } from "./useMt5Orders";
import { useMt5Quotes } from "./useMt5Quotes";

/** The saved layout for a connection, with the address's symbol and timeframe on the first chart. */
function layoutFor(userId: string, connectionId: string, route: ParsedRoute): WorkspaceLayout {
  const saved = loadLayout(window.localStorage, layoutKey(userId, connectionId));
  const timeframe = route.timeframe ?? saved.timeframe;
  const first = { symbol: route.symbol !== "" ? route.symbol : saved.panes[0]?.symbol ?? "", timeframe };
  // A slot with no symbol starts on the first chart's symbol, so a new chart is never blank.
  const panes = saved.panes.map((p, i) => (i === 0 ? first : { ...p, symbol: p.symbol !== "" ? p.symbol : first.symbol }));
  // An address names one chart: it opens as the active one.
  return route.symbol !== "" ? { ...saved, timeframe, panes, active: 0 } : { ...saved, timeframe, panes };
}

/**
 * The chart workspace for broker (MT5) symbols (docs/29 section 11, docs/30 section 3.2): one, two or four
 * charts in the shared workspace, the order ticket, watch list and details in the rail, and positions,
 * orders, history and bot decisions in the dock. The risk limits are a read-only line that links to Settings.
 */
export function Mt5ChartWorkspace({ route, onBack, embedded = false }: { route: ParsedRoute; onBack: () => void; embedded?: boolean }) {
  const [userId, setUserId] = useState<string | null>(null);
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [layout, setLayout] = useState<WorkspaceLayout | null>(null);
  const [tlb, setTlb] = useState<TlbSettings>(DEFAULT_TLB);
  const [watch, setWatch] = useState<string[]>([]);
  const [watchNote, setWatchNote] = useState("");
  const [infos, setInfos] = useState<Record<number, Mt5Symbol | null>>({});
  const [replaying, setReplaying] = useState<number[]>([]);
  const [crosshair, setCrosshair] = useState<{ index: number; time: number } | null>(null);
  const inFlight = useRef(false);
  const narrow = useNarrow();

  const connectionId = route.connection;

  useEffect(() => {
    getMe().then((me) => setUserId(me.id)).catch((err) => setLoadError(errorMessage(err)));
  }, []);

  // What was saved for this user and connection comes back; the address wins for the first chart. Another
  // connection keeps the charts on screen and only swaps what they show.
  const loadedFor = useRef("");
  useEffect(() => {
    if (userId === null) return;
    loadedFor.current = connectionId;
    setLayout(layoutFor(userId, connectionId, route));
    // A bot opens its chart with its own model settings; otherwise what was saved comes back.
    setTlb(decodeTlb(route.tlb ?? null) ?? loadTlb(window.localStorage, tlbKey(userId, connectionId)));
    setInfos({});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, connectionId]);

  useEffect(() => {
    if (userId !== null && loadedFor.current === connectionId) saveTlb(window.localStorage, tlbKey(userId, connectionId), tlb);
  }, [userId, connectionId, tlb]);

  useEffect(() => {
    if (userId !== null && layout !== null && loadedFor.current === connectionId) saveLayout(window.localStorage, layoutKey(userId, connectionId), layout);
  }, [userId, connectionId, layout]);

  // A first visit has no symbol chosen: open the first watched one, so the chart is not blank.
  useEffect(() => {
    if (layout === null || watch.length === 0 || layout.panes.some((p) => p.symbol !== "")) return;
    setLayout({ ...layout, panes: layout.panes.map((p) => ({ ...p, symbol: watch[0] })) });
  }, [layout, watch]);

  const active = layout?.active ?? 0;
  const activePane = layout?.panes[active] ?? { symbol: route.symbol, timeframe: route.timeframe ?? "H1" };
  const symbol = activePane.symbol;

  useEffect(() => {
    if (symbol !== "" && !embedded) window.history.replaceState(null, "", chartHash({ connection: connectionId, symbol, timeframe: activePane.timeframe }));
  }, [connectionId, symbol, activePane.timeframe, embedded]);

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
    let live = true;
    setWatch([]);
    getMt5Watch(connectionId).then((w) => live && setWatch(w.symbols)).catch((err) => live && setWatchNote(errorMessage(err)));
    return () => {
      live = false;
    };
  }, [connectionId]);

  const quotes = useMt5Quotes(connectionId, true, watch.join("\n"));
  const quote = quotes.rows?.find((q) => q.symbol === symbol) ?? null;
  const quoteLive = quote !== null && quote.bid !== null && quote.ask !== null && quote.time_msc !== null && quoteStatus(quote.age_ms) === "live";

  // Orders: the app's own log (read every second so a status changes without a reload), the terminal's
  // positions and pending orders, and the risk settings. Reading speeds up while an order is on its way.
  const log = useMt5OrdersLog(connectionId);
  const live = useMt5Live(connectionId, true, log.busy ? FAST_POLL_MS : LIVE_POLL_MS);
  const riskState = useMt5Risk(connectionId);

  const changeLayout = useCallback((change: (prev: WorkspaceLayout) => WorkspaceLayout) => setLayout((prev) => (prev ? change(prev) : prev)), []);
  const setPane = useCallback((index: number, next: Partial<{ symbol: string; timeframe: Mt5Timeframe }>) => changeLayout((prev) => {
    const panes = prev.panes.map((p, i) => (i === index ? { ...p, ...next } : p));
    return { ...prev, panes, timeframe: panes[0].timeframe };
  }), [changeLayout]);
  const onSymbol = useCallback((index: number, name: string) => setPane(index, { symbol: name }), [setPane]);
  const onTimeframe = useCallback((index: number, tf: Mt5Timeframe) => setPane(index, { timeframe: tf }), [setPane]);
  const onSpecs = useCallback((next: IndicatorSpec[]) => changeLayout((prev) => ({ ...prev, indicators: next })), [changeLayout]);
  const onInfo = useCallback((index: number, info: Mt5Symbol | null) => setInfos((prev) => (prev[index] === info ? prev : { ...prev, [index]: info })), []);
  const onReplayChange = useCallback((index: number, on: boolean) => {
    setReplaying((prev) => (on ? (prev.includes(index) ? prev : [...prev, index]) : prev.filter((i) => i !== index)));
  }, []);
  const onCrosshairTime = useCallback((index: number, time: number | null) => setCrosshair(time === null ? null : { index, time }), []);
  const activate = useCallback((index: number) => changeLayout((prev) => (index >= 0 && index < prev.count ? { ...prev, active: index } : prev)), [changeLayout]);
  const chooseLayout = useCallback((count: LayoutCount) => changeLayout((prev) => ({ ...prev, count, active: prev.active < count ? prev.active : 0 })), [changeLayout]);

  async function setWatched(next: string[]) {
    const before = watch;
    setWatch(next);
    setWatchNote("");
    try {
      setWatch((await putMt5Watch(connectionId, next)).symbols);
    } catch (err) {
      setWatch(before);
      setWatchNote(errorMessage(err));
    }
  }

  async function toggleWatched(name: string) {
    const change = toggleWatch(watch, name);
    if (change.error) {
      setWatchNote(change.error);
      return;
    }
    await setWatched(change.next);
  }

  if (loadError !== "" && connections === null) return <div className="mt5-workspace"><Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => void refresh() }} /></div>;
  if (connections === null || layout === null || userId === null) return <p className="ui-field-hint" role="status">Loading the chart...</p>;
  if (connection === null) {
    return (
      <div className="mt5-workspace">
        <Banner tone="danger" text="That MT5 connection was not found. It may belong to another user or have been deleted." />
        <Button onClick={onBack}>Back to the app</Button>
      </div>
    );
  }

  const info = infos[active] ?? null;
  const watched = watch.includes(symbol);
  const shownCount = narrow ? 1 : layout.count;
  const indexes = narrow ? [active] : Array.from({ length: layout.count }, (_, i) => i);

  const railTabs: WorkspaceTab[] = [
    {
      id: "trade", label: "Trade", content: (
        <>
          <Mt5LimitsInUse risk={riskState.risk} error={riskState.error} />
          <Mt5OrderTicket connection={connection} symbol={info} bid={quoteLive ? quote?.bid ?? null : null} ask={quoteLive ? quote?.ask ?? null : null}
            watched={watched} risk={riskState.risk} log={log} onWatch={() => void toggleWatched(symbol)}
            onPlaced={() => { void log.reload(); void live.reload(); }} />
        </>
      ),
    },
    {
      id: "watch", label: "Watch", content: (
        <>
          {watchNote !== "" && <p className="ui-field-error" role="alert">{watchNote}</p>}
          <Mt5WatchPanel connectionId={connectionId} watch={watch} current={symbol} quotes={quotes} onOpen={(name) => onSymbol(active, name)}
            onRemove={(name) => void setWatched(watch.filter((w) => w !== name))} />
        </>
      ),
    },
    {
      id: "info", label: "Info", content: (
        <>
          <Mt5ConnectionLine connection={connection} />
          <WorkspaceHost name="info" className="cw-info-host" />
        </>
      ),
    },
  ];
  const dockTabs: WorkspaceTab[] = [
    { id: "positions", label: `Positions${live.positions ? ` (${live.positions.length})` : ""}`, content: <Mt5AccountPanel connection={connection} live={live} log={log} onOrder={() => void log.reload()} only="positions" /> },
    {
      id: "orders", label: `Orders${live.orders ? ` (${live.orders.length})` : ""}`, content: (
        <>
          <Mt5AccountPanel connection={connection} live={live} log={log} onOrder={() => void log.reload()} only="orders" />
          <section className="cw-info" aria-label="Orders log">
            <h3>Orders sent by the app ({log.total})</h3>
            <Mt5OrdersLog log={log} />
          </section>
        </>
      ),
    },
    { id: "history", label: "History", content: <Mt5AccountPanel connection={connection} live={live} log={log} only="history" /> },
    { id: "bots", label: "Bot decisions", content: <Mt5BotDecisionsDock connectionId={connectionId} symbol={symbol} /> },
  ];

  // The shell banner already says the bridge is offline; the chart only notes what that means for its data.
  const kind = accountKind(connection.is_demo);

  return (
    <div className="mt5-workspace" data-mode={replaying.includes(active) ? "replay" : "live"}>
      <ChartWorkspace
        name="MT5"
        layout={layout.count}
        onLayout={chooseLayout}
        syncCrosshair={layout.syncCrosshair}
        onSyncCrosshair={(on) => changeLayout((prev) => ({ ...prev, syncCrosshair: on }))}
        newTabHref={symbol === "" ? null : chartHref({ connection: connectionId, symbol, timeframe: activePane.timeframe })}
        indicators
        replay
        replaying={replaying.includes(active)}
        lead={(
          <>
            {!embedded && <Button variant="ghost" onClick={onBack}>Back to the app</Button>}
            <Badge variant={kind.variant}>MT5 · {kind.text}</Badge>
            {connection.state === "offline" && <Badge variant="review" title="The bridge is offline: bars shown are the stored ones and prices are not live.">Bridge offline · stored bars</Badge>}
          </>
        )}
        railTabs={railTabs}
        dockTabs={dockTabs}
        paneLabels={layout.panes.map((p, i) => `Chart ${i + 1}${p.symbol ? ` · ${p.symbol}` : ""}`)}
        active={active}
        onActivate={activate}
      >
        <div className={`chart-grid layout-${shownCount}`} data-layout={shownCount}>
          {indexes.map((index) => (
            <Mt5ChartPane
              key={index}
              index={index}
              count={shownCount}
              active={index === active}
              connectionId={connectionId}
              serverOffset={offset}
              userId={userId}
              symbol={layout.panes[index].symbol}
              timeframe={layout.panes[index].timeframe}
              onSymbol={onSymbol}
              onTimeframe={onTimeframe}
              specs={layout.indicators}
              onSpecs={onSpecs}
              tlb={tlb}
              onTlb={setTlb}
              quotes={quotes.rows}
              watched={watch.includes(layout.panes[index].symbol)}
              onToggleWatch={() => void toggleWatched(layout.panes[index].symbol)}
              positions={live.positions}
              orders={live.orders}
              orderLog={log.items}
              onInfo={onInfo}
              syncTime={layout.syncCrosshair && crosshair !== null && crosshair.index !== index ? crosshair.time : null}
              onCrosshairTime={onCrosshairTime}
              onActivate={activate}
              onReplayChange={onReplayChange}
            />
          ))}
        </div>
      </ChartWorkspace>
    </div>
  );
}
