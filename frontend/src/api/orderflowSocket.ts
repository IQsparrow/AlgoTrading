import type { HeatColumn, TradeRow } from "../lib/flowHeatmap";
import type { FootBar } from "../lib/footprint";
import { freshToken, renewSession } from "./client";
import type { FeedStatus } from "./orderflowFeed";

/** The live OrderFlow connection (docs/orderflow/API_DESIGN.md, section 3). Read only. */
interface Message {
  type: "snapshot" | "update";
  status: FeedStatus;
  reason: string;
  /** Best bid and ask in ticks, or null without a proven book. */
  best: [number, number] | null;
}

interface Parts {
  /** True for the first part of a snapshot: what was shown before is replaced. */
  first: boolean;
  /** False while more parts of a snapshot follow. */
  last: boolean;
}

export interface HeatMessage extends Message, Parts { columns: HeatColumn[]; trades: TradeRow[] }

export interface FootMessage extends Message, Parts { bars: FootBar[] }

export interface FootParams { interval: string; row: number; bars: number; ratio: number; min_qty: string }

/** Row number, resting bid and ask, bought and sold; in lot steps. A null quantity is unknown, not empty. */
export type LadderRow = [row: number, bid: number | null, ask: number | null, buy: number, sell: number];

export interface Ladder {
  /** Highest price first; null without a proven book. */
  rows: LadderRow[] | null;
  /** Levels counted and (bids - asks) / (bids + asks) as text; null where the book is not proven that far. */
  imbalance: [number, string | null][];
  traded_since: number | null;
  /** False when the feed did not cover the whole time, or trades are missing. */
  traded_complete: boolean;
}

/** `ladder` is null when only the state or the best price changed. */
export interface DomMessage extends Message { ladder: Ladder | null }

export interface DomParams { row: number; half: number; minutes: number }

/** `text` is empty while connected. */
export type LinkState = { connected: boolean; text: string };

export interface WireMessage extends Message {
  channel: string;
  seq: number;
  data: Record<string, unknown>;
}

const SILENCE_MS = 10_000;
const BACKOFF_MS = [1_000, 2_000, 5_000, 10_000];
const NOT_SIGNED_IN = 4401;
const NOT_ALLOWED = 4403;
const TOO_MANY = 4429;

/** Base64 of 32-bit little-endian whole numbers, as every browser stores them. */
export function decodeCells(text: string): Uint32Array {
  const raw = atob(text);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return new Uint32Array(bytes.buffer);
}

/** Opens one channel of one contract, live or of a replay, and keeps it open until the returned function is called. `path` is the module's own address. */
export function openChannel(
  path: string, channel: string, instrumentId: string, params: object, replay: string | undefined, onMessage: (message: WireMessage) => void, onLink: (state: LinkState) => void,
): () => void {
  let socket: WebSocket | null = null;
  let closed = false;
  let attempt = 0;
  let seq = 0;
  let retry = 0;
  let silence = 0;

  function drop() {
    window.clearTimeout(silence);
    if (socket === null) return;
    socket.onopen = socket.onmessage = socket.onclose = null;
    socket.close();
    socket = null;
  }

  function again(text: string, wait?: number) {
    drop();
    if (closed) return;
    onLink({ connected: false, text });
    window.clearTimeout(retry);
    retry = window.setTimeout(() => void connect(), wait ?? BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)]);
    attempt += 1;
  }

  function heard() {
    window.clearTimeout(silence);
    silence = window.setTimeout(() => again("The connection went silent. Connecting again."), SILENCE_MS);
  }

  async function connect() {
    const token = await freshToken();
    if (closed) return;
    if (token === null) return again("Sign in again to see the data.");
    const address = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}${path}`;
    const opened = new WebSocket(address);
    socket = opened;
    seq = 0;
    heard();
    opened.onopen = () => {
      // The token goes in the first message, never in the address, which servers write to their logs.
      opened.send(JSON.stringify({ type: "auth", token }));
      opened.send(JSON.stringify({ type: "subscribe", channel, instrument_id: instrumentId, params, replay_id: replay }));
    };
    opened.onmessage = (event: MessageEvent<string>) => {
      heard();
      const message = JSON.parse(event.data) as WireMessage;
      if (message.channel !== channel) return;
      seq += 1;
      if (message.seq !== seq) return again("A message was lost. Loading everything again.", 0);
      attempt = 0;
      onLink({ connected: true, text: "" });
      onMessage(message);
    };
    opened.onclose = (event) => {
      if (event.code === TOO_MANY) again("Four of these screens are open already. Close one; this one then connects by itself.", 10_000);
      else if (event.code === NOT_ALLOWED) again("This screen is for the server owner only.", 60_000);
      else if (event.code === NOT_SIGNED_IN) void renewSession().then(() => again("The sign-in ended. Connecting again."));
      else again("The connection was lost. Connecting again.");
    };
  }

  onLink({ connected: false, text: "" });
  void connect();
  return () => {
    closed = true;
    window.clearTimeout(retry);
    drop();
  };
}

const open = openChannel.bind(null, "/api/v1/orderflow/ws");

const parts = (data: Record<string, unknown>): Parts => ({ first: data.first === true, last: data.last !== false });
const about = ({ type, status, reason, best }: WireMessage): Message => ({ type, status, reason, best });

export function openHeatmap(
  instrumentId: string, params: { row: number; minutes: number }, onMessage: (message: HeatMessage) => void, onLink: (state: LinkState) => void, replay?: string,
): () => void {
  return open("heatmap", instrumentId, params, replay, (message) => {
    const { columns = [], trades = [] } = message.data as { columns?: { t: number; first: number; bid: number; ask: number; cells: string }[]; trades?: TradeRow[] };
    onMessage({ ...about(message), ...parts(message.data), trades, columns: columns.map((c) => ({ ...c, cells: decodeCells(c.cells) })) });
  }, onLink);
}

export function openFootprint(instrumentId: string, params: FootParams, onMessage: (message: FootMessage) => void, onLink: (state: LinkState) => void, replay?: string): () => void {
  return open("footprint", instrumentId, params, replay, (message) => onMessage({ ...about(message), ...parts(message.data), bars: (message.data.bars as FootBar[] | undefined) ?? [] }), onLink);
}

export function openDom(instrumentId: string, params: DomParams, onMessage: (message: DomMessage) => void, onLink: (state: LinkState) => void, replay?: string): () => void {
  return open("dom", instrumentId, params, replay, (message) => onMessage({ ...about(message), ladder: "rows" in message.data ? (message.data as unknown as Ladder) : null }), onLink);
}
