import type { IndiaContract, IndiaQuality, IndiaWatch } from "../api/indiaOrderflow";
import type { PillTone } from "./shell";

const KIND = { INDEX: "index", EQ: "share", FUT: "future", CE: "call", PE: "put" } as const;

/** "NIFTY 24000 call, 29 Dec": a contract in words, from the exchange's facts. */
export function contractName(contract: Pick<IndiaContract, "underlying" | "kind" | "expiry" | "strike">): string {
  const strike = contract.strike === null ? "" : ` ${Number(contract.strike)}`;
  const day = contract.expiry === null ? "" : `, ${new Date(`${contract.expiry}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })}`;
  return `${contract.underlying}${strike} ${KIND[contract.kind]}${day}`;
}

/** The most contracts a name can take: the index or share itself, futures, and a call and a put for each strike of each expiry. */
export function mostContracts(watch: IndiaWatch): number {
  const options = watch.strikes_around === null ? 0 : 2 * (2 * watch.strikes_around + 1) * watch.option_expiries;
  return 1 + Number(watch.future) + Number(watch.next_future) + options;
}

/** What a contract's data can be trusted for, in a word. */
export const QUALITY: Record<IndiaQuality, { text: string; tone: PillTone }> = {
  VERIFIED: { text: "Verified", tone: "green" },
  PROVIDER_AGGREGATED: { text: "Good", tone: "green" },
  ESTIMATED: { text: "Estimated", tone: "amber" },
  PARTIAL: { text: "Partial", tone: "amber" },
  STALE: { text: "Stale", tone: "amber" },
  GAP_DETECTED: { text: "Gap", tone: "red" },
  UNKNOWN: { text: "No data", tone: "grey" },
};
