import type { Mt5Account, Mt5Connection, Mt5Quote, Mt5State } from "../api/mt5";
import { formatMoney } from "./format";
import { formatAsOf } from "./market";

export const POLL_MS = 3000;
export const BRIDGE_FILE = "mt5/AlgoBridge.mq5";
export const TOKEN_WARNING = "Copy it now; it is not shown again.";
export const ROTATE_CONSEQUENCE = "The bridge stops until the new token is pasted in. The old token stops working at once.";
export const DELETE_CONSEQUENCE = "The connection and its pairing token are deleted. The bridge in MT5 can no longer connect.";

/** The six owner steps of docs/29 section 8. */
export const HOW_TO_STEPS: string[] = [
  "In the app: create an MT5 connection here and copy the token.",
  "On the Mac: find its address on the network shared with the Windows PC, set BACKEND_BIND_ADDR=<that address> in .env, then run make up.",
  `On the Windows PC: copy ${BRIDGE_FILE} into the terminal's MQL5/Experts folder, open it in MetaEditor and press Compile.`,
  "In MT5: allow WebRequest for http://<the Mac's address>:8000.",
  "Log in to the demo account, drag AlgoBridge onto any chart, paste the token and the address into its inputs, and allow algorithmic trading for the EA.",
  "The chart corner shows \"AlgoBridge: connected\". The connection here shows online, the demo account and a moving price.",
];

const STATE_LABEL: Record<Mt5State, string> = { never_seen: "Never seen", online: "Online", offline: "Offline" };

export const stateLabel = (state: Mt5State): string => STATE_LABEL[state] ?? state;

export function stateVariant(state: Mt5State): "reviewed" | "review" | "status" {
  return state === "online" ? "reviewed" : state === "offline" ? "review" : "status";
}

/** "2026-11-28T10:00:00+00:00" in IST, or a note while the bridge has never called. */
export const lastSeenText = (iso: string | null): string => (iso === null ? "Not yet" : formatAsOf(iso));

/** A price as text with exactly `digits` decimals, rounded half up on the digits; no float is used. */
export function priceText(value: string, digits: number): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match || !Number.isInteger(digits) || digits < 0 || digits > 8) return value;
  const [, sign = "", whole = "0", fraction = ""] = match;
  const kept = fraction.slice(0, digits).padEnd(digits, "0");
  let units = BigInt(whole + kept);
  if (fraction.length > digits && Number(fraction[digits]) >= 5) units += 1n;
  const text = units.toString().padStart(digits + 1, "0");
  const body = digits === 0 ? text : `${text.slice(0, -digits)}.${text.slice(-digits)}`;
  return `${units === 0n ? "" : sign}${body}`;
}

export function quoteText(quote: Mt5Quote): { symbol: string; bid: string; ask: string } {
  return { symbol: quote.symbol, bid: priceText(quote.bid, quote.digits), ask: priceText(quote.ask, quote.digits) };
}

export interface AccountRow {
  label: string;
  value: string;
}

/** Account facts as plain text rows. Server, login and currency are outside text and are shown as they come. */
export function accountRows(account: Mt5Account): AccountRow[] {
  return [
    { label: "Login", value: account.login },
    { label: "Server", value: account.server },
    { label: "Currency", value: account.currency },
    { label: "Leverage", value: `1:${account.leverage}` },
    { label: "Balance", value: `${formatMoney(account.balance, 2)} ${account.currency}` },
    { label: "Equity", value: `${formatMoney(account.equity, 2)} ${account.currency}` },
  ];
}

/** The short badge for the kind of account. An account the bridge has not described is never called demo. */
export function accountKind(isDemo: boolean | null | undefined): { text: "DEMO" | "NOT DEMO" | "TYPE UNKNOWN"; variant: "paper" | "review" } {
  if (isDemo === true) return { text: "DEMO", variant: "paper" };
  if (isDemo === false) return { text: "NOT DEMO", variant: "review" };
  return { text: "TYPE UNKNOWN", variant: "review" };
}

/** Demo status for the card: true, false, or not known before the first check-in. */
export function demoText(connection: Pick<Mt5Connection, "is_demo">): { text: string; variant: "reviewed" | "review" | "status" } {
  if (connection.is_demo === true) return { text: "Demo account", variant: "reviewed" };
  if (connection.is_demo === false) return { text: "NOT A DEMO ACCOUNT", variant: "review" };
  return { text: "Demo status unknown", variant: "status" };
}
