import { useCallback, useEffect, useState, Fragment } from "react";
import { getMasterStatus, refreshMaster, type MasterFile, type MasterRefreshResult, type MasterStatus } from "../api/fno";
import { errorText } from "../lib/connections";
import { formatBytes, masterSummary, rowCount, shortSha, statusLabel } from "../lib/contractFiles";
import { formatAsOf } from "../lib/market";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable, type TableColumn } from "./ui/DataTable";

function importedAt(file: MasterFile): string {
  const row = file.latest;
  const at = row === null ? null : (row.finished_at ?? row.started_at);
  return at === null ? "Never" : formatAsOf(at);
}

const COLUMNS: TableColumn<MasterFile>[] = [
  { key: "label", label: "File", render: (f) => <>{f.label}{!f.enabled && <> <Badge variant="status">OFF</Badge></>}</> },
  {
    key: "status",
    label: "Latest import",
    render: (f) => {
      if (f.latest === null) return "Not imported yet";
      return (
        <>
          <Badge variant={f.latest.status === "failed" ? "review" : "reviewed"}>{statusLabel(f.latest.status)}</Badge>
          {f.latest.reason !== "" && <span className="contract-files-reason"> {f.latest.reason}</span>}
          {f.latest.status === "failed" && f.last_good !== null && (
            <span className="ui-field-hint"> Last good import: {formatAsOf(f.last_good.finished_at ?? f.last_good.started_at)}</span>
          )}
        </>
      );
    },
  },
  { key: "at", label: "Imported at (IST)", render: importedAt },
  { key: "size", label: "Size", numeric: true, render: (f) => (f.latest === null ? "--" : formatBytes(f.latest.size_bytes)) },
  {
    key: "rows",
    label: "Rows",
    numeric: true,
    render: (f) => {
      const rows = f.latest === null ? null : rowCount(f.latest);
      return rows === null ? "--" : rows.toLocaleString("en-IN");
    },
  },
  {
    key: "sha",
    label: "SHA-256",
    render: (f) => (f.latest === null || f.latest.sha256 === "" ? "--" : <code title={f.latest.sha256}>{shortSha(f.latest.sha256)}</code>),
  },
];

/** What the broker's contract files hold and when they were last imported. The owner can import them now. */
export function ContractFilesCard({ role = null }: { role?: string | null }) {
  const [status, setStatus] = useState<MasterStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState<MasterRefreshResult[] | null>(null);
  const [refreshError, setRefreshError] = useState("");

  const load = useCallback(() => getMasterStatus().then((next) => {
    setStatus(next);
    setLoadError("");
  }), []);

  useEffect(() => {
    let active = true;
    load().catch((err: unknown) => active && setLoadError(errorText(err)));
    return () => {
      active = false;
    };
  }, [load]);

  async function onRefresh() {
    setRunning(true);
    setRefreshError("");
    setResults(null);
    try {
      setResults((await refreshMaster()).results);
    } catch (err) {
      setRefreshError(
        err instanceof DOMException && err.name === "TimeoutError"
          ? "The import is taking longer than expected. It may still be running on the server; reload the status in a minute."
          : errorText(err),
      );
    }
    try {
      await load();
    } catch (err) {
      setLoadError(errorText(err));
    } finally {
      setRunning(false);
    }
  }

  return (
    <section className="ui-card contract-files" aria-label="Contract files">
      <div className="deployment-page-head">
        <div>
          <h3>Contract files</h3>
          <p className="ui-field-hint">F&O underlyings, indices and contracts come from the broker's contract files.</p>
        </div>
        {role === "owner" && (
          <Button variant="primary" onClick={() => void onRefresh()} busy={running} busyLabel="Refreshing...">
            Refresh now
          </Button>
        )}
      </div>
      {running && <p className="ui-field-hint" role="status">Downloading and importing the files. This can take a minute or two.</p>}
      {refreshError !== "" && <Banner tone="danger" text={refreshError} />}
      {results !== null && (
        <ul className="contract-files-results" aria-label="Refresh results">
          {results.map((r) => (
            <li key={r.kind}>
              <strong>{r.label}</strong>: {statusLabel(r.status)}{r.reason !== "" ? ` - ${r.reason}` : ""}
            </li>
          ))}
        </ul>
      )}
      {loadError !== "" && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => void load().catch((err: unknown) => setLoadError(errorText(err))) }} />}
      {status === null && loadError === "" && <p className="ui-field-hint" role="status">Loading contract files...</p>}
      {status !== null && (
        <>
          <DataTable label="Contract file imports" dense rows={status.files} rowKey={(f) => f.kind} columns={COLUMNS} emptyMessage="No contract files are configured." />
          <dl className="contract-files-summary">
            {masterSummary(status).map((line) => (
              <Fragment key={line.label}>
                <dt>{line.label}</dt>
                <dd>{line.value}</dd>
              </Fragment>
            ))}
          </dl>
        </>
      )}
    </section>
  );
}
