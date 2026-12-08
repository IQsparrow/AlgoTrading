import { createContext, useContext } from "react";

/** Places in the workspace where the active chart pane puts its own controls. */
export interface WorkspaceHosts {
  /** Toolbar: symbol search, timeframes and the pane's own short controls. */
  controls: HTMLElement | null;
  /** The list behind the toolbar's Indicators button. */
  indicators: HTMLElement | null;
  /** The replay row under the toolbar, shown while replay is open or on. */
  replay: HTMLElement | null;
  /** Drawing tools, beside the chart area. */
  drawing: HTMLElement | null;
  /** The status line under the chart area. */
  status: HTMLElement | null;
  /** A rail tab's body that shows the active pane's details (the Info tab). */
  info: HTMLElement | null;
}

export interface WorkspaceApi {
  hosts: WorkspaceHosts;
  fullscreen: boolean;
  toggleFullscreen: () => void;
  /** Open or close the replay row from a pane (for example after a replay ends). */
  setReplayOpen: (open: boolean) => void;
  /** Show the right rail at a tab (a sheet on a phone). */
  openRail: (tab: string) => void;
  /** Close the rail or dock sheet on a phone (for example after a pick in the watch list). */
  closeSheet: () => void;
  /** Ref callback that makes an element one of the hosts (used for hosts inside rail tabs). */
  hostRef: (name: keyof WorkspaceHosts) => (el: HTMLElement | null) => void;
}

export const NO_HOSTS: WorkspaceHosts = { controls: null, indicators: null, replay: null, drawing: null, status: null, info: null };

export const WorkspaceContext = createContext<WorkspaceApi | null>(null);

export function useChartWorkspace(): WorkspaceApi | null {
  return useContext(WorkspaceContext);
}
