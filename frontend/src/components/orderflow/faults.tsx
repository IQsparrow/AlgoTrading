import type { FeedEvent } from "../../api/orderflowFeed";
import { istClock, istDay } from "../../lib/orderflow";
import type { PillTone } from "../../lib/shell";
import { DataTable } from "../ui/DataTable";
import { StatusPill } from "../ui/StatusPill";

const KIND: Record<string, string> = {
  gap: "Lost update",
  crossed: "Crossed book",
  out_of_range: "Price left the known range",
  buffer: "Snapshot too slow",
  invalid: "Unreadable message",
  disconnect: "Disconnected",
  rate_limited: "Asked to wait",
  failed: "Collector fault",
  stale: "Quiet book",
  mismatch: "Book corrected",
  check_failed: "Check failed",
  trades_missing: "Lost trades",
  not_recorded: "Not recorded",
  recorder: "Recorder stopped",
  disk: "Disk",
};
const STATE: Record<FeedEvent["state"], { text: string; tone: PillTone }> = {
  open: { text: "Open", tone: "amber" },
  repaired: { text: "Repaired", tone: "green" },
  lost: { text: "Lost", tone: "red" },
};

type Fault = Omit<FeedEvent, "seconds"> & { seconds: number | null };

/** Faults of the running feed, or of a recording (then with the day). */
export function FaultTable({ label, faults, empty, days = false }: { label: string; faults: Fault[]; empty: string; days?: boolean }) {
  return (
    <DataTable label={label} dense rows={faults} rowKey={(fault) => String(fault.number)} emptyMessage={empty} columns={[
      { key: "time", label: "Time (IST)", render: (fault) => `${days ? `${istDay(fault.started_at)}, ` : ""}${istClock(fault.started_at, true)}` },
      { key: "kind", label: "Fault", render: (fault) => KIND[fault.kind] ?? fault.kind },
      { key: "state", label: "State", render: (fault) => <StatusPill tone={STATE[fault.state].tone}>{STATE[fault.state].text}</StatusPill> },
      { key: "seconds", label: "Seconds", numeric: true, render: (fault) => (fault.seconds === null ? "–" : fault.seconds.toLocaleString("en-IN")) },
      { key: "detail", label: "What happened", render: (fault) => (fault.repeats > 0 ? `${fault.detail} (tried ${fault.repeats + 1} times)` : fault.detail) },
    ]} />
  );
}
