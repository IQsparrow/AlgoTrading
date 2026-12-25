import type { FlowStructure, FlowWall, WallEvent } from "../api/orderflowWalls";
import { formatMoney } from "./format";

/** What is drawn over the candles. Times are UTC ms; `to: null` runs on to the newest bar. */
export interface FlowMarks {
  walls: { side: "BID" | "ASK"; price: number; from: number; to: number | null; weight: number; label: string }[];
  gaps: { low: number; high: number; from: number; to: number | null; way: "UP" | "DOWN" }[];
  /** From the swing to the bar that closed beyond it. */
  breaks: { price: number; from: number; to: number; label: string }[];
  swings: { price: number; at: number; high: boolean }[];
  /** Two swings of a divergence candidate. */
  pairs: { from: number; to: number; first: number; second: number; high: boolean }[];
  absorbed: { price: number; at: number; bought: boolean }[];
}
export interface Layers { walls: boolean; gaps: boolean; structure: boolean; candidates: boolean }

const ms = Date.parse;
const compact = (qty: string) => Number(qty).toLocaleString("en-US", { maximumFractionDigits: Number(qty) < 10 ? 1 : 0 });

export function flowMarks(walls: readonly FlowWall[], structure: FlowStructure | null, layers: Layers): FlowMarks {
  const largest = Math.max(...walls.map((w) => Number(w.peak)), 0);
  return {
    // Those that stand come last, so that they are drawn over the others.
    walls: !layers.walls ? [] : [...walls].reverse().map((w) => ({
      side: w.side, price: Number(w.price), from: ms(w.since), to: w.ended === null ? null : ms(w.ended),
      weight: largest === 0 ? 0 : Number(w.ended === null ? w.qty : w.peak) / largest, label: compact(w.qty),
    })),
    gaps: structure === null || !layers.gaps ? [] : structure.gaps.map((g) => ({
      // Only what is left of an open gap, so a zone shrinks as trades come back into it.
      low: Number(g.state === "PARTLY" ? g.left_low : g.low), high: Number(g.state === "PARTLY" ? g.left_high : g.high),
      from: ms(g.at), to: g.filled === null ? null : ms(g.filled), way: g.way,
    })),
    breaks: structure === null || !layers.structure ? [] : structure.breaks.map((b) => ({
      price: Number(b.price), from: ms(b.swing_at), to: ms(b.at), label: BREAK_NAMES[b.kind],
    })),
    swings: structure === null || !layers.structure ? [] : structure.swings.map((s) => ({ price: Number(s.price), at: ms(s.at), high: s.kind === "HIGH" })),
    pairs: structure === null || !layers.candidates ? [] : structure.divergences.map((d) => ({
      from: ms(d.first.at), to: ms(d.second.at), first: Number(d.first.price), second: Number(d.second.price), high: d.way === "DOWN",
    })),
    absorbed: structure === null || !layers.candidates ? [] : structure.absorptions.map((a) => ({ price: Number(a.side === "BUY" ? a.high : a.low), at: ms(a.at), bought: a.side === "BUY" })),
  };
}

export const BREAK_NAMES = { BOS: "BOS", CHOCH: "CHoCH" } as const;

export const EVENT_NAMES: Record<WallEvent["kind"], string> = {
  WALL_CREATED: "Appeared", WALL_UPDATED: "Grew", WALL_REDUCED: "Reduced", WALL_WITHDRAWN: "Withdrawn", WALL_REPLENISHED: "Refilled", WALL_MIGRATED: "Moved", WALL_EXPIRED: "Ended",
};
export const END_NAMES: Record<NonNullable<FlowWall["end"]>, string> = {
  traded: "Mostly traded", withdrawn: "Mostly withdrawn", unexplained: "Not known, data missing", outgrown: "No longer stands out", unseen: "Out of sight",
};

/** 45 s, 12 min, 3 h 05. */
export function lasting(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}

/** The nearest standing wall on a side. */
export const nearestWall = (walls: readonly FlowWall[], side: FlowWall["side"]): FlowWall | null =>
  walls.filter((w) => w.side === side && w.ended === null && w.distance !== null).sort((a, b) => Number(a.distance) - Number(b.distance))[0] ?? null;

export interface StructureRow { key: string; known: string; what: string; price: string; state: string }

/** Gaps, breaks and candidates as one list, the newest first. */
export function structureRows(s: FlowStructure): StructureRow[] {
  const span = (low: string, high: string) => (low === high ? formatMoney(low) : `${formatMoney(low)} to ${formatMoney(high)}`);
  const sure = (complete: boolean) => (complete ? "" : ", trades missing");
  const rows: StructureRow[] = [
    ...s.gaps.map((g) => ({
      key: `gap${g.at}${g.way}`, known: g.known, what: `Price gap ${g.way === "UP" ? "up" : "down"}`, price: span(g.low, g.high),
      state: g.state === "FILLED" ? "Filled" : `${g.state === "PARTLY" ? `Partly filled, ${span(g.left_low, g.left_high)} left` : "Open"}${g.certain ? "" : ", trades missing since"}`,
    })),
    ...s.breaks.map((b) => ({
      key: `break${b.at}`, known: b.known, what: `${BREAK_NAMES[b.kind]} ${b.way === "UP" ? "up" : "down"}`, price: formatMoney(b.price),
      state: `Closed ${b.way === "UP" ? "above the last swing high" : "below the last swing low"}${sure(b.complete)}`,
    })),
    ...s.divergences.map((d) => ({
      key: `div${d.known}${d.way}`, known: d.known, what: "Divergence candidate", price: `${formatMoney(d.first.price)}, then ${formatMoney(d.second.price)}`,
      state: `${d.way === "DOWN" ? "Higher price, CVD not higher" : "Lower price, CVD not lower"}${sure(d.complete)}`,
    })),
    ...s.absorptions.map((a) => ({
      key: `abs${a.at}${a.side}${a.low}`, known: a.known, what: "Absorption candidate", price: span(a.low, a.high),
      state: `${a.qty} ${a.side === "BUY" ? "bought" : "sold"}, price went ${a.moved} further`,
    })),
  ];
  return rows.sort((a, b) => b.known.localeCompare(a.known));
}
