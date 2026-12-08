import { useCallback, useEffect, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Columns2, Crosshair, ExternalLink, Grid2x2, History, Maximize2, Minimize2, PanelBottom, PanelRight, SlidersHorizontal, Square } from "lucide-react";
import { LAYOUTS, type LayoutCount } from "../../lib/chartLayout";
import { chartKeyAction, isTypingTarget, type ChartKeyAction } from "../../lib/chartKeys";
import { Button } from "../ui/Button";
import { Drawer } from "../ui/Drawer";
import { Tabs } from "../ui/Tabs";
import { useNarrow } from "./useNarrow";
import { NO_HOSTS, WorkspaceContext, useChartWorkspace, type WorkspaceApi, type WorkspaceHosts } from "./workspaceContext";

export interface WorkspaceTab {
  id: string;
  label: string;
  content: ReactNode;
}

const LAYOUT_ICONS: Record<LayoutCount, typeof Square> = { 1: Square, 2: Columns2, 4: Grid2x2 };
const LAYOUT_LABELS: Record<LayoutCount, string> = { 1: "1 chart", 2: "2 charts side by side", 4: "4 charts in a grid" };

interface Panels {
  railOpen: boolean;
  railTab: string;
  dockOpen: boolean;
  dockTab: string;
}

const PANELS_VERSION = 1;
const panelsKey = (name: string) => `algo.chartWorkspace.v${PANELS_VERSION}.${name}`;

function loadPanels(name: string, fallback: Panels): Panels {
  try {
    const raw = window.localStorage.getItem(panelsKey(name));
    if (raw === null) return fallback;
    const p = JSON.parse(raw) as Partial<Panels>;
    return {
      railOpen: typeof p.railOpen === "boolean" ? p.railOpen : fallback.railOpen,
      railTab: typeof p.railTab === "string" ? p.railTab : fallback.railTab,
      dockOpen: typeof p.dockOpen === "boolean" ? p.dockOpen : fallback.dockOpen,
      dockTab: typeof p.dockTab === "string" ? p.dockTab : fallback.dockTab,
    };
  } catch {
    return fallback;
  }
}

function savePanels(name: string, panels: Panels): void {
  try {
    window.localStorage.setItem(panelsKey(name), JSON.stringify(panels));
  } catch {
    // A browser that refuses storage keeps the panels for this visit only.
  }
}

interface Props {
  /** Market name for the panels' saved state and the accessible label ("India", "MT5", "Forex sample"). */
  name: string;
  layout: LayoutCount;
  onLayout: (layout: LayoutCount) => void;
  syncCrosshair: boolean;
  onSyncCrosshair: (on: boolean) => void;
  /** Address of this chart for "Open in new tab", or null when there is nothing to open yet. */
  newTabHref?: string | null;
  /** Whether the active pane offers an indicator list (its content goes into the indicators host). */
  indicators?: boolean;
  /** Whether the active pane offers replay (its controls go into the replay host). */
  replay?: boolean;
  /** True while the active pane replays: the replay row stays open and is tinted. */
  replaying?: boolean;
  /** Toolbar items before the active pane's own controls (for example the watchlist search). */
  lead?: ReactNode;
  railTabs: WorkspaceTab[];
  dockTabs: WorkspaceTab[];
  /** The one full-width message for this chart, if any. */
  banner?: ReactNode;
  /** Pane names for the narrow-screen pane switcher; with several panes only the active one is shown there. */
  paneLabels: string[];
  active: number;
  onActivate: (index: number) => void;
  /** The chart panes, one per layout slot. */
  children: ReactNode;
  /** Open the rail at this tab when the workspace first shows (a sheet on a phone), for example the watch list when nothing is chosen. */
  startWithRail?: string | null;
}

/**
 * The one chart workspace (docs/30 section 3.2) used by the India, MT5 and Forex sample charts: a one-row
 * toolbar, the chart area with 1, 2 or 4 panes, a right rail with tabs (one panel at a time, can be hidden)
 * and a bottom dock with tabs (can be collapsed). Markets differ only in their panes and tabs. On a phone
 * the rail and the dock open as full-width sheets from the toolbar.
 */
export function ChartWorkspace({
  name, layout, onLayout, syncCrosshair, onSyncCrosshair, newTabHref = null, indicators = false, replay = false, replaying = false,
  lead, railTabs, dockTabs, banner, paneLabels, active, onActivate, children, startWithRail = null,
}: Props) {
  const narrow = useNarrow();
  const [hosts, setHosts] = useState<WorkspaceHosts>(NO_HOSTS);
  const [fullscreen, setFullscreen] = useState(false);
  const [indicatorsOpen, setIndicatorsOpen] = useState(false);
  const [replayOpen, setReplayOpen] = useState(false);
  const [sheet, setSheet] = useState<"rail" | "dock" | null>(() => (startWithRail !== null && narrow ? "rail" : null));
  const [panels, setPanels] = useState<Panels>(() => {
    const saved = loadPanels(name, { railOpen: true, railTab: railTabs[0]?.id ?? "", dockOpen: false, dockTab: dockTabs[0]?.id ?? "" });
    return startWithRail === null ? saved : { ...saved, railOpen: true, railTab: startWithRail };
  });

  useEffect(() => savePanels(name, panels), [name, panels]);

  const railTab = railTabs.some((t) => t.id === panels.railTab) ? panels.railTab : railTabs[0]?.id ?? "";
  const dockTab = dockTabs.some((t) => t.id === panels.dockTab) ? panels.dockTab : dockTabs[0]?.id ?? "";
  const railContent = railTabs.find((t) => t.id === railTab)?.content ?? null;
  const dockContent = dockTabs.find((t) => t.id === dockTab)?.content ?? null;

  // Stable ref callbacks: a new function each render would detach and re-attach a host every time.
  const host = useCallback((key: keyof WorkspaceHosts) => (el: HTMLElement | null) => setHosts((p) => (p[key] === el ? p : { ...p, [key]: el })), []);
  const refs = useMemo(() => ({
    controls: host("controls"), indicators: host("indicators"), replay: host("replay"), drawing: host("drawing"), status: host("status"), info: host("info"),
  }), [host]);
  const hostRef = useCallback((key: keyof WorkspaceHosts) => refs[key], [refs]);

  const toggleFullscreen = useCallback(() => setFullscreen((f) => !f), []);
  const openRail = useCallback((tab: string) => {
    setPanels((p) => ({ ...p, railOpen: true, railTab: tab }));
    if (narrow) setSheet("rail");
  }, [narrow]);
  const closeSheet = useCallback(() => setSheet(null), []);
  const api = useMemo<WorkspaceApi>(() => ({ hosts, fullscreen, toggleFullscreen, setReplayOpen, openRail, closeSheet, hostRef }), [hosts, fullscreen, toggleFullscreen, openRail, closeSheet, hostRef]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.defaultPrevented || isTypingTarget(event.target)) return;
    if (event.key === "Escape") {
      if (indicatorsOpen) {
        setIndicatorsOpen(false);
        event.preventDefault();
      } else if (fullscreen) {
        setFullscreen(false);
        event.preventDefault();
      }
    }
  }

  const rail = railTabs.length > 0 && (
    <>
      <Tabs label="Side panel" value={railTab} onChange={(id) => setPanels((p) => ({ ...p, railTab: id }))} items={railTabs.map((t) => ({ id: t.id, label: t.label }))} />
      <div className="cw-rail-body" role="tabpanel" aria-label={railTabs.find((t) => t.id === railTab)?.label}>{railContent}</div>
    </>
  );
  const dockTabsRow = dockTabs.length > 0 && (
    <Tabs label="Bottom panel" value={dockTab} onChange={(id) => {
      setPanels((p) => ({ ...p, dockTab: id, dockOpen: true }));
      if (narrow) setSheet("dock");
    }} items={dockTabs.map((t) => ({ id: t.id, label: t.label }))} />
  );
  const dockBody = <div className="cw-dock-body" role="tabpanel" aria-label={dockTabs.find((t) => t.id === dockTab)?.label}>{dockContent}</div>;
  const showReplayRow = replay && (replayOpen || replaying);

  return (
    <WorkspaceContext.Provider value={api}>
      <div className={`cw${fullscreen ? " is-fullscreen" : ""}${replaying ? " is-replaying" : ""}`} data-market={name} aria-label={`${name} chart workspace`} role="region" onKeyDown={onKeyDown}>
        <div className="cw-toolbar" role="toolbar" aria-label="Chart toolbar">
          {lead}
          <div ref={refs.controls} className="cw-controls" />
          <div className="cw-toolbar-end">
            {indicators && (
              <div className="cw-indicators">
                <Button aria-expanded={indicatorsOpen} aria-haspopup="dialog" onClick={() => setIndicatorsOpen((o) => !o)} title="Indicators on this chart">
                  <SlidersHorizontal size={16} aria-hidden="true" /> Indicators
                </Button>
              </div>
            )}
            {replay && (
              <Button aria-pressed={showReplayRow} onClick={() => setReplayOpen((o) => !(o || replaying))} disabled={replaying} title="Bar replay">
                <History size={16} aria-hidden="true" /> Replay
              </Button>
            )}
            <div className="layout-picker" role="group" aria-label="Chart layout">
              {LAYOUTS.map((n) => {
                const Icon = LAYOUT_ICONS[n];
                return (
                  <Button key={n} aria-label={LAYOUT_LABELS[n]} title={LAYOUT_LABELS[n]} aria-pressed={layout === n}
                    variant={layout === n ? "primary" : "secondary"} onClick={() => onLayout(n)}>
                    <Icon size={16} aria-hidden="true" /> {n}
                  </Button>
                );
              })}
              {layout > 1 && !narrow && (
                <Button aria-label="Sync crosshair time" title="Sync crosshair time across charts" aria-pressed={syncCrosshair}
                  variant={syncCrosshair ? "primary" : "secondary"} onClick={() => onSyncCrosshair(!syncCrosshair)}>
                  <Crosshair size={16} aria-hidden="true" />
                </Button>
              )}
            </div>
            <Button aria-label={fullscreen ? "Leave full screen" : "Full screen"} title={fullscreen ? "Leave full screen (Escape)" : "Full screen (F)"} aria-pressed={fullscreen} onClick={toggleFullscreen}>
              {fullscreen ? <Minimize2 size={16} aria-hidden="true" /> : <Maximize2 size={16} aria-hidden="true" />}
            </Button>
            {newTabHref !== null && (
              <Button aria-label="Open in new tab" title="Open this chart in a new tab" onClick={() => window.open(newTabHref, "_blank", "noopener")}>
                <ExternalLink size={16} aria-hidden="true" />
              </Button>
            )}
            {railTabs.length > 0 && (
              <Button aria-label="Side panel" title="Show or hide the side panel" aria-pressed={narrow ? sheet === "rail" : panels.railOpen}
                onClick={() => (narrow ? setSheet((s) => (s === "rail" ? null : "rail")) : setPanels((p) => ({ ...p, railOpen: !p.railOpen })))}>
                <PanelRight size={16} aria-hidden="true" />
              </Button>
            )}
            {dockTabs.length > 0 && (
              <Button aria-label="Bottom panel" title="Show or hide the bottom panel" aria-pressed={narrow ? sheet === "dock" : panels.dockOpen}
                onClick={() => (narrow ? setSheet((s) => (s === "dock" ? null : "dock")) : setPanels((p) => ({ ...p, dockOpen: !p.dockOpen })))}>
                <PanelBottom size={16} aria-hidden="true" />
              </Button>
            )}
          </div>
          <div ref={refs.indicators} className="cw-popover" role="dialog" aria-label="Indicators" hidden={!indicators || !indicatorsOpen} />
        </div>
        <div ref={refs.replay} className="cw-replay-row" aria-label="Replay controls" role="group" hidden={!showReplayRow} />
        {banner}
        {narrow && layout > 1 && (
          <Tabs label="Chart panes" value={String(active)} onChange={(id) => onActivate(Number(id))}
            items={paneLabels.slice(0, layout).map((label, index) => ({ id: String(index), label }))} />
        )}
        <div className="cw-body">
          <div className="cw-main">
            <div className="cw-chart-area">
              <div ref={refs.drawing} className="cw-drawing" />
              {children}
            </div>
            <div ref={refs.status} className="cw-status" aria-label="Chart status" />
            {!narrow && dockTabs.length > 0 && (
              <section className={`cw-dock${panels.dockOpen ? " open" : ""}`} aria-label="Bottom panel">
                <div className="cw-dock-head">
                  {dockTabsRow}
                  <Button variant="ghost" aria-expanded={panels.dockOpen} onClick={() => setPanels((p) => ({ ...p, dockOpen: !p.dockOpen }))}>
                    {panels.dockOpen ? "Collapse" : "Expand"}
                  </Button>
                </div>
                {panels.dockOpen && dockBody}
              </section>
            )}
          </div>
          {!narrow && railTabs.length > 0 && panels.railOpen && (
            <aside className="cw-rail" aria-label="Side panel">{rail}</aside>
          )}
        </div>
        {narrow && (
          <>
            <Drawer open={sheet === "rail"} title="Side panel" onClose={() => setSheet(null)}>{rail}</Drawer>
            <Drawer open={sheet === "dock"} title="Bottom panel" onClose={() => setSheet(null)}>{dockTabsRow}{dockBody}</Drawer>
          </>
        )}
      </div>
    </WorkspaceContext.Provider>
  );
}

/** Puts a pane's piece of the toolbar, replay row, indicator list, drawing tools or status into the workspace while the pane is active. */
/** An element inside a rail or dock tab that the active pane fills (for example the Info tab). */
export function WorkspaceHost({ name, className }: { name: keyof WorkspaceHosts; className?: string }) {
  const workspace = useChartWorkspace();
  return <div ref={workspace?.hostRef(name)} className={className} />;
}

export function WorkspaceSlot({ name, active, children }: { name: keyof WorkspaceHosts; active: boolean; children: ReactNode }) {
  const workspace = useChartWorkspace();
  const target = workspace?.hosts[name] ?? null;
  return active && target ? createPortal(children, target) : null;
}

interface FocusProps {
  className: string;
  label: string;
  /** Handles a chart key; returns true when it was used. */
  onKey: (action: ChartKeyAction) => boolean;
  onPointerDown?: () => void;
  children: ReactNode;
  dataPane?: number;
}

/**
 * A chart pane that takes keyboard focus when clicked. Its keys (replay, Delete, Escape, F) work only
 * while it has focus, and never while typing in a field.
 */
export function ChartFocusArea({ className, label, onKey, onPointerDown, children, dataPane }: FocusProps) {
  const workspace = useChartWorkspace();
  return (
    <div className={className} tabIndex={0} role="group" aria-label={label} data-pane={dataPane}
      onPointerDownCapture={(event) => {
        onPointerDown?.();
        if (!isTypingTarget(event.target) && !(event.target as HTMLElement).closest?.("button, a, [role=tab]")) event.currentTarget.focus({ preventScroll: true });
      }}
      onKeyDown={(event) => {
        const action = chartKeyAction(event.nativeEvent);
        if (action === null) return;
        if (action === "fullscreen") {
          if (!workspace) return;
          workspace.toggleFullscreen();
          event.preventDefault();
          return;
        }
        if (onKey(action)) event.preventDefault();
      }}>
      {children}
    </div>
  );
}
