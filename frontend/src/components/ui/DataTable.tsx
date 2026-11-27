import type { ReactNode } from "react";
import { Banner } from "./Banner";
import { EmptyState } from "./EmptyState";

export interface TableColumn<Row> {
  key: string; label: string; numeric?: boolean; render: (row: Row) => ReactNode;
}
interface Props<Row> {
  label: string; columns: TableColumn<Row>[]; rows: Row[]; rowKey: (row: Row) => string;
  stickyFirst?: boolean; loading?: boolean; error?: string; onRetry?: () => void;
  emptyMessage?: string; emptyAction?: { label: string; onClick: () => void }; dense?: boolean;
}

export function DataTable<Row>({ label, columns, rows, rowKey, stickyFirst, loading, error,
  onRetry, emptyMessage = "No rows to show.", emptyAction, dense }: Props<Row>) {
  return <div className={`ui-table-box ${stickyFirst ? "ui-table-sticky" : ""} ${dense ? "ui-table-dense" : ""}`}
    role="region" aria-label={label} tabIndex={0} aria-busy={loading || undefined}>
    <table className="ui-table">
      <caption className="sr-only">{label}</caption>
      <thead><tr>{columns.map((column) => <th key={column.key} scope="col"
        className={column.numeric ? "ui-number" : ""}>{column.label}</th>)}</tr></thead>
      <tbody>
        {loading ? Array.from({ length: 3 }, (_, index) => <tr key={index}>
          {columns.map((column) => <td key={column.key}><span className="ui-skeleton"
            role={column === columns[0] ? "status" : undefined}
            aria-label={column === columns[0] ? "Loading row" : undefined} /></td>)}</tr>)
          : error ? <tr><td colSpan={columns.length}><div className="ui-table-state"><Banner tone="danger" text={error}
            action={onRetry ? { label: "Retry", onClick: onRetry } : undefined} /></div></td></tr>
          : rows.length === 0 ? <tr><td colSpan={columns.length}>
            <div className="ui-table-state"><EmptyState message={emptyMessage} action={emptyAction} /></div></td></tr>
          : rows.map((row) => <tr key={rowKey(row)}>{columns.map((column) =>
            <td key={column.key} className={column.numeric ? "ui-number" : ""}>{column.render(row)}</td>)}</tr>)}
      </tbody>
    </table>
  </div>;
}