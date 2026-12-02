import { ApiError } from "../api/client";
import { createMt5HistoryRequest, listMt5HistoryRequests, type Mt5HistoryRequest, type Mt5Timeframe } from "../api/mt5";

/** One history request at a time per connection (docs/29 section 10.3): make it, wait for the bridge, report progress. */

/** Waits, in milliseconds. A request still busy elsewhere after `giveUp` is given up on; the server expires a stuck one after 5 minutes. Tests shorten them. */
export const timing = { poll: 1000, busyWait: 2000, giveUp: 90_000 };

export class Cancelled extends Error {
  constructor() {
    super("cancelled");
    this.name = "Cancelled";
  }
}

export interface Control {
  cancelled: boolean;
}

export interface Progress {
  request: Mt5HistoryRequest | null;
  note: string;
}

export interface RequestBody {
  symbol: string;
  timeframe: Mt5Timeframe;
  from: string;
  to: string;
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/**
 * Creates the request and polls until it is done. A refusal is thrown with the server's own message
 * (for example over 200,000 bars, an unknown symbol). When another request is running, on this or
 * another tab, it waits its turn.
 */
export async function runHistoryRequest(
  connectionId: string,
  body: RequestBody,
  control: Control,
  onProgress: (progress: Progress) => void,
): Promise<Mt5HistoryRequest> {
  let made: Mt5HistoryRequest | null = null;
  let waited = 0;
  while (made === null) {
    if (control.cancelled) throw new Cancelled();
    try {
      made = await createMt5HistoryRequest(connectionId, body);
    } catch (err) {
      if (!(err instanceof ApiError) || err.code !== "MT5_HISTORY_BUSY") throw err;
      if (waited >= timing.giveUp) throw err;
      onProgress({ request: null, note: "Another history request is running. Waiting for it to finish." });
      await sleep(timing.busyWait);
      waited += timing.busyWait;
    }
  }
  onProgress({ request: made, note: "Waiting for the bridge." });
  for (;;) {
    await sleep(timing.poll);
    if (control.cancelled) throw new Cancelled();
    const latest = (await listMt5HistoryRequests(connectionId)).items.find((r) => r.id === made.id);
    if (!latest) throw new Error("The history request disappeared.");
    onProgress({ request: latest, note: progressNote(latest) });
    if (latest.status === "done") return latest;
    if (latest.status === "failed" || latest.status === "expired") {
      throw new Error(latest.error !== "" ? latest.error : `The history request ${latest.status}.`);
    }
  }
}

export function progressNote(request: Mt5HistoryRequest): string {
  if (request.status === "queued") return "Waiting for the bridge.";
  if (request.status === "running") return `Loading ${request.symbol} ${request.timeframe}: ${request.bars_received.toLocaleString("en-US")} bars received.`;
  if (request.status === "done") return `Loaded ${request.bars_received.toLocaleString("en-US")} bars (${request.bars_stored.toLocaleString("en-US")} new).`;
  return request.error !== "" ? request.error : `The request ${request.status}.`;
}
