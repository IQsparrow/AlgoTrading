import type { DepthLevel, FlowBar, MarketDepth } from "../api/market";

/** A quantity in short Indian form: 950, 12.5K, 3.40L, 1.25Cr. */
export function qtyText(value: number | string | null): string {
  if (value === null || value === "") return "–";
  const n = Number(value);
  if (!Number.isFinite(n)) return "–";
  const abs = Math.abs(n);
  const sign = n < 0 ? "−" : "";
  if (abs >= 1e7) return `${sign}${(abs / 1e7).toFixed(2)}Cr`;
  if (abs >= 1e5) return `${sign}${(abs / 1e5).toFixed(2)}L`;
  if (abs >= 1e4) return `${sign}${(abs / 1e3).toFixed(1)}K`;
  return `${sign}${abs.toLocaleString("en-IN")}`;
}

/** A signed quantity: +1,200 or −850; zero has no sign. */
export function signedQty(value: number): string {
  return value > 0 ? `+${qtyText(value)}` : qtyText(value);
}

export interface DepthRow {
  bid: DepthLevel | null;
  ask: DepthLevel | null;
  /** Share (0 to 1) of the largest quantity on screen, for the bar behind each side. */
  bidShare: number;
  askShare: number;
}

/** Bids and asks side by side, best first, each with its share of the largest quantity shown. */
export function depthRows(depth: Pick<MarketDepth, "bids" | "asks">): DepthRow[] {
  const count = Math.max(depth.bids.length, depth.asks.length);
  const largest = Math.max(1, ...[...depth.bids, ...depth.asks].map((level) => Number(level.qty ?? 0)));
  return Array.from({ length: count }, (_, i) => {
    const bid = depth.bids[i] ?? null;
    const ask = depth.asks[i] ?? null;
    return { bid, ask, bidShare: Number(bid?.qty ?? 0) / largest, askShare: Number(ask?.qty ?? 0) / largest };
  });
}

/** The bid side's share (0 to 1) of all resting quantity, or null when neither total is known. */
export function bidShare(totalBid: string | null, totalAsk: string | null): number | null {
  const bid = Number(totalBid ?? 0);
  const ask = Number(totalAsk ?? 0);
  return bid + ask > 0 ? bid / (bid + ask) : null;
}

export interface DeltaPlot {
  /** One column per bar: x, width, and the delta bar's top and height in the upper band. */
  columns: { x: number; width: number; y: number; height: number; up: boolean }[];
  /** The cumulative delta line as SVG points, in the lower band. */
  line: string;
  zeroY: number;
}

/** Geometry for the delta chart: delta bars around a zero line on top, cumulative delta below. */
export function deltaPlot(bars: FlowBar[], width: number, height: number): DeltaPlot {
  const top = height * 0.6;
  const zeroY = top / 2;
  const step = bars.length > 0 ? width / bars.length : width;
  const peak = Math.max(1, ...bars.map((bar) => Math.abs(bar.delta)));
  const columns = bars.map((bar, i) => {
    const size = (Math.abs(bar.delta) / peak) * (top / 2 - 2);
    return { x: i * step + step * 0.15, width: step * 0.7, y: bar.delta >= 0 ? zeroY - size : zeroY, height: Math.max(size, 1), up: bar.delta >= 0 };
  });
  const values = bars.map((bar) => bar.cum_delta);
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const span = high - low || 1;
  const bandTop = top + 6;
  const band = height - bandTop - 2;
  const line = bars.map((bar, i) => `${(i * step + step / 2).toFixed(1)},${(bandTop + (1 - (bar.cum_delta - low) / span) * band).toFixed(1)}`).join(" ");
  return { columns, line, zeroY };
}

/** HH:MM in IST for a UTC instant. */
export function istClock(iso: string, seconds = false): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: seconds ? "2-digit" : undefined, hour12: false, timeZone: "Asia/Kolkata" });
}

/** A size on disk: 950 bytes, 12.5 MB, 3.40 GB. */
export function sizeText(bytes: number): string {
  if (bytes < 1000) return `${bytes} bytes`;
  if (bytes < 1e6) return `${(bytes / 1e3).toFixed(1)} KB`;
  return bytes < 1e9 ? `${(bytes / 1e6).toFixed(1)} MB` : `${(bytes / 1e9).toFixed(2)} GB`;
}

/** The IST calendar day of a UTC instant, as "Fri 25 Dec". */
export function istDay(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", timeZone: "Asia/Kolkata" });
}
