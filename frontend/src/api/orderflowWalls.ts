import { apiRequest } from "./client";
import { figures, type ProfileInterval } from "./orderflowFeed";
import type { RaisedAlert } from "./orderflowStrategy";

/** Where the change of a resting quantity came from. Traded and withdrawn are told apart by the trades at that price. */
interface Changes { traded: string; withdrawn: string; unexplained: string; added: string; replenished: string }

export type WallSide = "BID" | "ASK";
export type WallEnd = "traded" | "withdrawn" | "unexplained" | "outgrown" | "unseen";
export type WallEventKind = "WALL_CREATED" | "WALL_UPDATED" | "WALL_REDUCED" | "WALL_WITHDRAWN" | "WALL_REPLENISHED" | "WALL_MIGRATED" | "WALL_EXPIRED";

/** A resting quantity far above the levels around it (OF-901). */
export interface FlowWall extends Changes {
  number: number;
  side: WallSide;
  price: string;
  qty: string;
  start: string;
  peak: string;
  since: string;
  /** False when it stood there already at the first sight of the book. */
  since_known: boolean;
  seconds: number;
  ended: string | null;
  end: WallEnd | null;
  score: number;
  score_size: number;
  score_time: number;
  score_distance: number;
  distance: string | null;
  moved_from: string | null;
  moved_to: string | null;
}

export interface WallEvent extends Changes {
  number: number;
  kind: WallEventKind;
  at: string;
  known: string;
  wall: number;
  side: WallSide;
  price: string;
  qty: string;
  before: string;
  end: WallEnd | null;
  from_price: string | null;
}

interface Around { threshold: string | null; concentration: string | null }
export interface FlowWalls {
  usable: boolean;
  as_of: string | null;
  reach: string;
  percent: number;
  around: Record<WallSide, Around>;
  walls: FlowWall[];
  events: WallEvent[];
}

type Way = "UP" | "DOWN";
export interface FlowGap {
  way: Way; low: string; high: string; at: string; known: string; state: "OPEN" | "PARTLY" | "FILLED";
  left_low: string; left_high: string; touched: string | null; filled: string | null; certain: boolean;
}
export interface FlowSwing { kind: "HIGH" | "LOW"; price: string; at: string; known: string; complete: boolean }
export interface FlowBreak { kind: "BOS" | "CHOCH"; way: Way; price: string; swing_at: string; at: string; known: string; complete: boolean }
export interface FlowDivergence { way: Way; first: FlowSwing; second: FlowSwing; known: string; complete: boolean }
export interface FlowAbsorption { side: "BUY" | "SELL"; low: string; high: string; qty: string; moved: string; at: string; known: string }
export interface StructureBar { time: string; open: string | null; high: string | null; low: string | null; close: string | null; complete: boolean; forming: boolean }

/** All from finished bars. `known` is when a figure could be known, later than when it happened. */
export interface FlowStructure {
  interval: ProfileInterval;
  bars: StructureBar[];
  gaps: FlowGap[];
  swings: FlowSwing[];
  breaks: FlowBreak[];
  divergences: FlowDivergence[];
  absorptions: FlowAbsorption[];
}

export const getWalls = (instrumentId: string, minScore: number, signal?: AbortSignal, replay?: string) =>
  apiRequest<FlowWalls>(`${figures(instrumentId, replay)}/walls?min_score=${minScore}`, { signal });

export const getStructure = (instrumentId: string, choice: { interval: ProfileInterval; swing: number; minGap: number }, signal?: AbortSignal, replay?: string) =>
  apiRequest<FlowStructure>(`${figures(instrumentId, replay)}/structure?interval=${choice.interval}&swing=${choice.swing}&min_gap=${choice.minGap}&limit=500`, { signal });

export type WallAlertKind = "created" | "withdrawn" | "reduced" | "replenished" | "migrated";
export interface WallAlertRules { on: boolean; kinds: WallAlertKind[]; min_score: number; max_ticks: number }
export interface WallAlerts extends WallAlertRules {
  channels: string[];
  throttle_seconds: number;
  raised: RaisedAlert[];
}
const ALERTS = "/api/v1/orderflow/alerts";
export const getWallAlerts = (signal?: AbortSignal) => apiRequest<WallAlerts>(ALERTS, { signal });
export const saveWallAlerts = (rules: WallAlertRules) => apiRequest<WallAlerts>(ALERTS, { method: "PUT", body: JSON.stringify(rules) });
