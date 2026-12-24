import { useCallback, useMemo, useEffect, useState } from "react";
import { Search } from "lucide-react";
import { apiRequest } from "../api/client";
import type { Instrument, LiveResponse } from "../api/types";
import {
  loadChartLayout, saveChartLayout, setActive, setLayout, setPaneInstrument, setPaneStyle, setPaneTimeframe, setSyncCrosshair, visiblePanes,
} from "../lib/chartLayout";
import { LivePollHub } from "../lib/livePoll";
import { placeHash, placeOf } from "../lib/nav";
import { loadChartAccount, saveChartAccount } from "../lib/paper";
import { Button } from "./ui/Button";
import { ChartWorkspace, WorkspaceHost, type WorkspaceTab } from "./chart/ChartWorkspace";
import { useNarrow } from "./chart/useNarrow";
import { useChartWorkspace } from "./chart/workspaceContext";
import { ChartPane } from "./ChartPane";
import { IndiaPaperDock } from "./IndiaPaperDock";
import { Watchlist } from "./Watchlist";

const LIVE_LIMIT = 300;
export const LIVE_POLL_MS = 3000;

function fetchLive(instrumentId: string, timeframe: string): Promise<LiveResponse> {
  const params = new URLSearchParams({ instrument_id: instrumentId, timeframe, limit: String(LIVE_LIMIT) });
  return apiRequest<LiveResponse>(`/api/v1/live/candles?${params.toString()}`);
}

/** The toolbar's search button: opens the watch list in the rail and puts the cursor in its search box. */
function SearchButton({ onSearch }: { onSearch: () => void }) {
  const workspace = useChartWorkspace();
  return (
    <Button title="Search instruments" aria-label="Search instruments" onClick={() => {
      workspace?.openRail("watch");
      onSearch();
    }}><Search size={16} aria-hidden="true" /></Button>
  );
}

/** The watch list in the rail; on a phone a pick closes the sheet so the chart shows. */
function WatchTab({ selectedId, onSelect, focusSearchSignal }: { selectedId: string; onSelect: (instrument: Instrument) => void; focusSearchSignal: number }) {
  const workspace = useChartWorkspace();
  return <Watchlist selectedId={selectedId} focusSearchSignal={focusSearchSignal} onSelect={(instrument) => {
    onSelect(instrument);
    workspace?.closeSheet();
  }} />;
}

/**
 * India chart: the shared chart workspace with one, two or four panes (each with its own instrument and
 * timeframe), the watch list and the active pane's details in the rail, and the selected paper account's
 * positions and orders in the dock.
 */
export function TradingScreen({ role = null }: { role?: string | null }) {
  const [searchSignal, setSearchSignal] = useState(0);
  const [layoutState, setLayoutState] = useState(() => loadChartLayout(window.localStorage).state);
  const [replaying, setReplaying] = useState<number[]>([]);
  const [crosshair, setCrosshair] = useState<{ index: number; time: number } | null>(null);
  const [accountId, setAccountId] = useState(loadChartAccount);
  const narrow = useNarrow();
  // One hub for the whole screen, so panes on the same instrument and timeframe share one poll.
  const hub = useMemo(() => new LivePollHub<LiveResponse>(fetchLive, LIVE_POLL_MS), []);
  // A phone with no instrument yet opens the watch list first.
  const [startWithRail] = useState(() => (layoutState.panes[layoutState.active]?.instrument == null ? "watch" : null));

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
  const chooseAccount = useCallback((id: string) => {
    setAccountId(id);
    saveChartAccount(id);
  }, []);

  const railTabs: WorkspaceTab[] = [
    {
      id: "watch", label: "Watch", content: (
        <WatchTab
          selectedId={activePane?.instrument?.id ?? ""}
          onSelect={(instrument: Instrument) => setLayoutState((s) => setPaneInstrument(s, s.active, instrument))}
          focusSearchSignal={searchSignal}
        />
      ),
    },
    { id: "info", label: "Info", content: <WorkspaceHost name="info" className="cw-info-host" /> },
  ];
  const dockTabs: WorkspaceTab[] = [
    { id: "positions", label: "Positions", content: <IndiaPaperDock kind="positions" accountId={accountId} onAccount={chooseAccount} instrumentId={activePane?.instrument?.id ?? null} /> },
    { id: "orders", label: "Orders", content: <IndiaPaperDock kind="orders" accountId={accountId} onAccount={chooseAccount} instrumentId={activePane?.instrument?.id ?? null} /> },
  ];

  return (
    <ChartWorkspace
      name="India"
      layout={layoutState.layout}
      onLayout={(n) => setLayoutState((s) => setLayout(s, n))}
      syncCrosshair={syncCrosshair}
      onSyncCrosshair={(on) => setLayoutState((s) => setSyncCrosshair(s, on))}
      newTabHref={`${window.location.origin}/${placeHash(placeOf("india", "chart"))}`}
      indicators
      replay
      replaying={replaying.includes(active)}
      lead={<SearchButton onSearch={() => setSearchSignal((n) => n + 1)} />}
      railTabs={railTabs}
      dockTabs={dockTabs}
      paneLabels={layoutState.panes.map((pane, index) => `Chart ${index + 1}${pane.instrument ? ` · ${pane.instrument.symbol}` : ""}`)}
      active={active}
      onActivate={activate}
      startWithRail={startWithRail}
    >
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
            chartStyle={pane.style}
            onChartStyle={(style) => setLayoutState((s) => setPaneStyle(s, index, style))}
            hub={hub}
            livePaused={replaying.some((i) => i !== index)}
            role={role}
            syncTime={syncCrosshair && crosshair !== null && crosshair.index !== index ? crosshair.time : null}
            onCrosshairTime={onCrosshairTime}
            onActivate={activate}
            onReplayChange={onReplayChange}
          />
        ))}
      </div>
    </ChartWorkspace>
  );
}
