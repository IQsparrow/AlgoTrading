import { useCallback, useEffect, useMemo, useState } from "react";
import { Columns2, Crosshair, Grid2x2, PanelLeft, PanelRight, Search, Square } from "lucide-react";
import { apiRequest } from "../api/client";
import type { Instrument, LiveResponse } from "../api/types";
import {
  loadChartLayout, saveChartLayout, setActive, setLayout, setPaneInstrument, setPaneTimeframe, setSyncCrosshair, visiblePanes, LAYOUTS, type LayoutCount,
} from "../lib/chartLayout";
import { LivePollHub } from "../lib/livePoll";
import { Button } from "./ui/Button";
import { Drawer } from "./ui/Drawer";
import { Tabs } from "./ui/Tabs";
import { ChartPane, type PaneHosts } from "./ChartPane";
import { Watchlist } from "./Watchlist";

const LIVE_LIMIT = 300;
export const LIVE_POLL_MS = 3000;
const NARROW_QUERY = "(max-width: 767px)";

const LAYOUT_ICONS: Record<LayoutCount, typeof Square> = { 1: Square, 2: Columns2, 4: Grid2x2 };
const LAYOUT_LABELS: Record<LayoutCount, string> = { 1: "1 chart", 2: "2 charts side by side", 4: "4 charts in a grid" };

function fetchLive(instrumentId: string, timeframe: string): Promise<LiveResponse> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe, limit: String(LIVE_LIMIT) });
  return apiRequest<LiveResponse>(`/api/v1/live/candles?${params.toString()}`);
}

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW_QUERY).matches);
  useEffect(() => {
    const query = window.matchMedia(NARROW_QUERY);
    const onChange = () => setNarrow(query.matches);
    query.addEventListener("change", onChange);
    window.addEventListener("resize", onChange);
    return () => {
      query.removeEventListener("change", onChange);
      window.removeEventListener("resize", onChange);
    };
  }, []);
  return narrow;
}

/** Chart screen: watchlist, a layout of one, two or four chart panes, and the controls of the active pane. */
export function TradingScreen({ role = null }: { role?: string | null }) {
  const [searchSignal, setSearchSignal] = useState(0);
  const [contextOpen, setContextOpen] = useState(false);
  const [layoutState, setLayoutState] = useState(() => loadChartLayout(window.localStorage).state);
  // Wide screens keep the watchlist beside the chart; a phone opens it as a drawer, first when there is no instrument yet.
  const [watchlistOpen, setWatchlistOpen] = useState(
    () => !window.matchMedia(NARROW_QUERY).matches || layoutState.panes[layoutState.active]?.instrument == null,
  );
  const [replaying, setReplaying] = useState<number[]>([]);
  const [crosshair, setCrosshair] = useState<{ index: number; time: number } | null>(null);
  const [hosts, setHosts] = useState<PaneHosts>({ controls: null, drawing: null, foot: null, context: null });
  const narrow = useNarrow();
  // One hub for the whole screen, so panes on the same instrument and timeframe share one poll.
  const hub = useMemo(() => new LivePollHub<LiveResponse>(fetchLive, LIVE_POLL_MS), []);

  useEffect(() => {
    saveChartLayout(window.localStorage, layoutState);
  }, [layoutState]);

  const { active, syncCrosshair } = layoutState;
  const activePane = layoutState.panes[active];
  const shown = narrow ? visiblePanes(layoutState).filter((p) => p.index === active) : visiblePanes(layoutState);
  const showCount = narrow ? 1 : layoutState.layout;

  const onReplayChange = useCallback((index: number, on: boolean) => {
    setReplaying((prev) => (on ? (prev.includes(index) ? prev : [...prev, index]) : prev.filter((i) => i !== index)));
  }, []);

  const onCrosshairTime = useCallback((index: number, time: number | null) => {
    setCrosshair(time === null ? null : { index, time });
  }, []);

  const activate = useCallback((index: number) => setLayoutState((s) => setActive(s, index)), []);

  // Stable ref callbacks: a new function each render would detach and re-attach the host every time.
  const setControls = useCallback((el: HTMLElement | null) => setHosts((p) => (p.controls === el ? p : { ...p, controls: el })), []);
  const setDrawing = useCallback((el: HTMLElement | null) => setHosts((p) => (p.drawing === el ? p : { ...p, drawing: el })), []);
  const setFoot = useCallback((el: HTMLElement | null) => setHosts((p) => (p.foot === el ? p : { ...p, foot: el })), []);
  const setContext = useCallback((el: HTMLElement | null) => setHosts((p) => (p.context === el ? p : { ...p, context: el })), []);

  return (
    <div className={`trading chart-screen ${watchlistOpen ? "watchlist-open" : ""} ${contextOpen ? "context-open" : ""}`}>
      {narrow ? (
        <Drawer open={watchlistOpen} title="Watchlist" onClose={() => setWatchlistOpen(false)}>
          <Watchlist
            selectedId={activePane?.instrument?.id ?? ""}
            onSelect={(instrument: Instrument) => {
              setLayoutState((s) => setPaneInstrument(s, s.active, instrument));
              setWatchlistOpen(false);
            }}
            focusSearchSignal={searchSignal}
          />
        </Drawer>
      ) : (
        <div className="chart-watchlist">
          <Watchlist
            selectedId={activePane?.instrument?.id ?? ""}
            onSelect={(instrument: Instrument) => setLayoutState((s) => setPaneInstrument(s, s.active, instrument))}
            focusSearchSignal={searchSignal}
          />
        </div>
      )}

      <section className="main-pane">
        <div className={`chart-toolbar-wrap ${replaying.includes(active) ? "chart-replaying" : ""}`}>
          <div className="chart-rail-actions">
            <Button title="Search instruments" aria-label="Search instruments" onClick={() => {
              setWatchlistOpen(true);
              setSearchSignal((n) => n + 1);
            }}><Search size={18} aria-hidden="true" /></Button>
            <Button aria-label="Toggle watchlist" title="Toggle watchlist" aria-pressed={watchlistOpen}
              onClick={() => setWatchlistOpen((open) => !open)}><PanelLeft size={18} aria-hidden="true" /></Button>
            <Button aria-label="Toggle chart context" title="Toggle chart context" aria-pressed={contextOpen}
              onClick={() => setContextOpen((open) => !open)}><PanelRight size={18} aria-hidden="true" /></Button>
            <div className="layout-picker" role="group" aria-label="Chart layout">
              {LAYOUTS.map((n) => {
                const Icon = LAYOUT_ICONS[n];
                return (
                  <Button key={n} aria-label={LAYOUT_LABELS[n]} title={LAYOUT_LABELS[n]} aria-pressed={layoutState.layout === n}
                    variant={layoutState.layout === n ? "primary" : "secondary"} onClick={() => setLayoutState((s) => setLayout(s, n))}>
                    <Icon size={18} aria-hidden="true" /> {n}
                  </Button>
                );
              })}
              {layoutState.layout > 1 && !narrow && (
                <Button aria-label="Sync crosshair time" title="Sync crosshair time across charts" aria-pressed={syncCrosshair}
                  variant={syncCrosshair ? "primary" : "secondary"} onClick={() => setLayoutState((s) => setSyncCrosshair(s, !s.syncCrosshair))}>
                  <Crosshair size={18} aria-hidden="true" />
                </Button>
              )}
            </div>
          </div>
          <div ref={setControls} className="chart-controls-host" />
        </div>

        {narrow && layoutState.layout > 1 && (
          <Tabs label="Chart panes" value={String(active)} onChange={(id) => activate(Number(id))}
            items={visiblePanes(layoutState).map(({ index, pane }) => ({ id: String(index), label: `Chart ${index + 1}${pane.instrument ? ` · ${pane.instrument.symbol}` : ""}` }))} />
        )}

        <div ref={setDrawing} className="chart-drawing-host" />

        <div className={`chart-grid layout-${showCount}`} data-layout={showCount}>
          {shown.map(({ index, pane }) => (
            <ChartPane
              key={index}
              index={index}
              count={showCount}
              active={index === active}
              instrument={pane.instrument}
              timeframe={pane.timeframe}
              onTimeframe={(tf) => setLayoutState((s) => setPaneTimeframe(s, index, tf))}
              hub={hub}
              livePaused={replaying.some((i) => i !== index)}
              hosts={hosts}
              role={role}
              syncTime={syncCrosshair && crosshair !== null && crosshair.index !== index ? crosshair.time : null}
              onCrosshairTime={onCrosshairTime}
              onActivate={activate}
              onReplayChange={onReplayChange}
            />
          ))}
        </div>

        <div ref={setFoot} className="chart-foot-host" />
      </section>
      <aside className="chart-context" aria-label="Chart context rail">
        <div ref={setContext} className="chart-context-host" />
      </aside>
    </div>
  );
}
