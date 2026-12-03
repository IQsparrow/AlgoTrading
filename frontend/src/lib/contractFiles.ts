import type { MasterImportRow, MasterRefreshStatus, MasterStatus } from "../api/fno";

/** "6.9 MB", "812 KB" or "0 B". */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function shortSha(sha: string): string {
  return sha.slice(0, 12);
}

/** Rows read from the file (`counts.rows`), or null when the server did not count them. */
export function rowCount(row: Pick<MasterImportRow, "counts">): number | null {
  const rows = row.counts.rows;
  return typeof rows === "number" && Number.isFinite(rows) ? rows : null;
}

export function statusLabel(status: MasterRefreshStatus): string {
  const labels: Record<MasterRefreshStatus, string> = {
    ok: "Imported",
    unchanged: "Unchanged",
    failed: "Failed",
    off: "Off",
    busy: "Busy",
  };
  return labels[status];
}

/** "index:NFO" becomes "Indices on NFO". */
export function underlyingGroupLabel(key: string): string {
  const [kind = "", segment = ""] = key.split(":");
  const noun = kind === "index" ? "Indices" : kind === "stock" ? "Stocks" : kind;
  return segment === "" ? noun : `${noun} on ${segment}`;
}

/** Summary lines of the status card: label and value, in a fixed order. */
export function masterSummary(status: MasterStatus): { label: string; value: string }[] {
  const groups = Object.entries(status.underlyings)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, count]) => ({
      label: `${underlyingGroupLabel(key)} (underlyings)`,
      value: `${count.active} active, ${count.inactive} inactive`,
    }));
  const indices = Object.entries(status.indices)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([exchange, count]) => `${exchange} ${count}`)
    .join(", ");
  return [
    ...groups,
    { label: "Indices (instruments)", value: indices === "" ? "none" : indices },
    { label: "Not tradable indices", value: String(status.indices_not_tradable) },
    { label: "Active contracts", value: status.contracts_active.toLocaleString("en-IN") },
    {
      label: "Daily refresh",
      value: status.refresh_enabled ? `every day at ${status.refresh_at_ist} IST` : "off",
    },
  ];
}
