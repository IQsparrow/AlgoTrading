import { Columns3 } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Banner } from "./Banner";
import { EmptyState } from "./EmptyState";
import { DEFAULT_COLUMNS, defaultHidden } from "../../lib/tableColumns";

export interface TableColumn<Row> {
  key: string; label: string; numeric?: boolean; render: (row: Row) => ReactNode;
  /** Hidden first when the table has more columns than it shows by default. */
  optional?: boolean;
  /** A control column (actions, open, notes): always shown and not counted toward the default six. */
  pinned?: boolean;
}
interface Props<Row> {
  label: string; columns: TableColumn<Row>[]; rows: Row[]; rowKey: (row: Row) => string;
  stickyFirst?: boolean; loading?: boolean; error?: string; onRetry?: () => void;
  emptyMessage?: string; emptyAction?: { label: string; onClick: () => void }; dense?: boolean;
}

const STORE = "algo.tableColumns.v1.";

function readHidden(label: string): string[] | null {
  try {
    const raw = window.localStorage.getItem(STORE + label);
    const value: unknown = raw === null ? null : JSON.parse(raw);
    return Array.isArray(value) && value.every((v) => typeof v === "string") ? value : null;
  } catch {
    return null;
  }
}

function writeHidden(label: string, hidden: string[]) {
  try {
    window.localStorage.setItem(STORE + label, JSON.stringify(hidden));
  } catch {
    // Storage full or blocked: the choice lasts until the page is left.
  }
}

export function DataTable<Row>({ label, columns, rows, rowKey, stickyFirst, loading, error,
  onRetry, emptyMessage = "No rows to show.", emptyAction, dense }: Props<Row>) {
  const choosable = columns.filter((c) => !c.pinned).length > DEFAULT_COLUMNS;
  const [hidden, setHidden] = useState<string[] | null>(() => (choosable ? readHidden(label) : null));
  const [menuOpen, setMenuOpen] = useState(false);
  const hiddenKeys = useMemo(() => new Set(choosable ? hidden ?? defaultHidden(columns) : []), [choosable, hidden, columns]);
  const shown = columns.filter((c, i) => i === 0 || c.pinned || !hiddenKeys.has(c.key));

  const toggle = (key: string) => {
    const next = new Set(hiddenKeys);
    if (next.has(key)) next.delete(key); else next.add(key);
    const list = columns.filter((c) => next.has(c.key)).map((c) => c.key);
    setHidden(list);
    writeHidden(label, list);
  };

  const table = <div className={`ui-table-box ${stickyFirst ? "ui-table-sticky" : ""} ${dense ? "ui-table-dense" : ""}`}
    role="region" aria-label={label} tabIndex={0} aria-busy={loading || undefined}>
    <table className="ui-table">
      <caption className="sr-only">{label}</caption>
      <thead><tr>{shown.map((column) => <th key={column.key} scope="col"
        className={column.numeric ? "ui-number" : ""}>{column.label}</th>)}</tr></thead>
      <tbody>
        {loading ? Array.from({ length: 3 }, (_, index) => <tr key={index}>
          {shown.map((column) => <td key={column.key}><span className="ui-skeleton"
            role={column === shown[0] ? "status" : undefined}
            aria-label={column === shown[0] ? "Loading row" : undefined} /></td>)}</tr>)
          : error ? <tr><td colSpan={shown.length}><div className="ui-table-state"><Banner tone="danger" text={error}
            action={onRetry ? { label: "Retry", onClick: onRetry } : undefined} /></div></td></tr>
          : rows.length === 0 ? <tr><td colSpan={shown.length}>
            <div className="ui-table-state"><EmptyState message={emptyMessage} action={emptyAction} /></div></td></tr>
          : rows.map((row) => <tr key={rowKey(row)}>{shown.map((column) =>
            <td key={column.key} className={column.numeric ? "ui-number" : ""}>{column.render(row)}</td>)}</tr>)}
      </tbody>
    </table>
  </div>;

  if (!choosable) return table;
  const hiddenCount = columns.length - shown.length;
  return <div className="ui-table-wrap">
    <div className="ui-table-tools">
      <details className="ui-columns" open={menuOpen} onToggle={(e) => setMenuOpen(e.currentTarget.open)} onKeyDown={(e) => {
        if (e.key === "Escape" && menuOpen) { setMenuOpen(false); e.stopPropagation(); }
      }}>
        <summary aria-label={`Columns of ${label}${hiddenCount > 0 ? `, ${hiddenCount} hidden` : ""}`}>
          <Columns3 size={14} aria-hidden="true" /> Columns{hiddenCount > 0 ? ` (${hiddenCount} hidden)` : ""}
        </summary>
        {menuOpen && <div className="ui-columns-menu" role="group" aria-label={`Columns shown in ${label}`}>
          {columns.map((c, i) => c.pinned ? null : (
            <label key={c.key}>
              <input type="checkbox" checked={i === 0 || !hiddenKeys.has(c.key)} disabled={i === 0} onChange={() => toggle(c.key)} />
              {c.label || c.key}
            </label>
          ))}
        </div>}
      </details>
    </div>
    {table}
  </div>;
}
