import { useCallback, useEffect, useMemo, useState } from "react";
import { errorMessage } from "../api/client";
import { getOrderDetail, getOrders, listAccounts } from "../api/paper";
import type { PaperAccount, PaperOrderDetail } from "../api/types";
import {
  csvFileName, fillsFromOrders, filterTrades, mapLimit, pairTrades, totals, tradesToCsv, withSubtotals, type JournalRow, type Trade,
} from "../lib/journal";
import { loadNotes, parseTags, saveNotes, withNote, MAX_NOTE_LENGTH, type NotesMap } from "../lib/journalNotesStore";
import { formatAsOf } from "../lib/market";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { KpiCard } from "./ui/KpiCard";
import { Delta, Money } from "./ui/Money";
import { SelectField } from "./ui/SelectField";
import { TextAreaField } from "./ui/TextAreaField";

const DETAIL_PARALLEL = 6;

function download(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function NoteForm({ trade, initial, onSave, onCancel }: { trade: Trade; initial: { note: string; tags: string[] }; onSave: (note: string, tags: string[]) => void; onCancel: () => void }) {
  const [note, setNote] = useState(initial.note);
  const [tags, setTags] = useState(initial.tags.join(", "));
  return (
    <form className="ai-panel" aria-label="Trade note" onSubmit={(e) => { e.preventDefault(); onSave(note, parseTags(tags)); }}>
      <p className="ui-field-hint">{trade.symbol} · {trade.direction} {trade.qty} · exit {formatAsOf(trade.exitTs)}. Notes stay in this browser only.</p>
      <TextAreaField label="Note" value={note} onValueChange={setNote} maxLength={MAX_NOTE_LENGTH} />
      <FormField label="Tags" value={tags} onValueChange={setTags} hint="Separate with commas. Up to 8 tags." />
      <div className="ui-dialog-actions">
        <Button onClick={onCancel}>Cancel</Button>
        <Button variant="primary" type="submit">Save note</Button>
      </div>
    </form>
  );
}

/** Journal (B-06): closed paper trades rebuilt from filled orders, with filters, day subtotals, local notes and CSV. */
export function JournalScreen() {
  const [accounts, setAccounts] = useState<PaperAccount[] | null>(null);
  const [accountId, setAccountId] = useState("");
  const [details, setDetails] = useState<PaperOrderDetail[] | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [symbol, setSymbol] = useState("");
  const [notes, setNotes] = useState<NotesMap>(() => loadNotes(window.localStorage));
  const [editing, setEditing] = useState<Trade | null>(null);

  useEffect(() => {
    let active = true;
    setError("");
    listAccounts()
      .then((list) => {
        if (!active) return;
        setAccounts(list);
        setAccountId((current) => current || list[0]?.id || "");
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => { active = false; };
  }, [retry]);

  useEffect(() => {
    if (!accountId) return;
    let active = true;
    setDetails(null);
    setProgress(null);
    getOrders(accountId)
      .then(async (orders) => {
        const filled = orders.filter((o) => o.status === "FILLED");
        setProgress({ done: 0, total: filled.length });
        const loaded = await mapLimit(filled, DETAIL_PARALLEL, (o) => getOrderDetail(o.id), (done) => active && setProgress({ done, total: filled.length }));
        if (active) setDetails(loaded);
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => { active = false; };
  }, [accountId, retry]);

  const paired = useMemo(() => (details ? pairTrades(fillsFromOrders(details)) : null), [details]);
  const visible = useMemo(() => (paired ? filterTrades(paired.trades, { from, to, symbol }) : []), [paired, from, to, symbol]);
  const rows = useMemo(() => withSubtotals(visible), [visible]);
  const sum = totals(visible);
  const account = accounts?.find((a) => a.id === accountId);
  const loading = accountId !== "" && details === null && error === "";

  const saveNote = useCallback((trade: Trade, note: string, tags: string[]) => {
    setNotes((current) => {
      const next = withNote(current, trade.key, { note, tags });
      saveNotes(window.localStorage, next);
      return next;
    });
    setEditing(null);
  }, []);

  const numeric = (render: (row: JournalRow) => React.ReactNode) => ({ numeric: true, render });

  return (
    <div className="journal-page">
      <div className="deployment-page-head">
        <div>
          <h2>Journal</h2>
          <p className="ui-field-hint">Closed paper trades, rebuilt from filled orders (first in, first out). Notes and tags stay in this browser.</p>
        </div>
        <div className="connections-actions">
          <Badge variant="paper">PAPER</Badge>
          <Button onClick={() => download(csvFileName(account?.name ?? "", from, to), tradesToCsv(visible, notes))} disabled={visible.length === 0}>Export CSV</Button>
        </div>
      </div>

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />}
      {accounts !== null && accounts.length === 0 && <EmptyState message="No paper account yet. Create one in Deployments to start a journal." />}

      {accounts !== null && accounts.length > 0 && (
        <>
          <div className="summary-filters">
            <SelectField label="Account" value={accountId} onValueChange={setAccountId} options={accounts.map((a) => ({ value: a.id, label: a.name }))} />
            <FormField label="From (IST day)" type="date" value={from} onValueChange={setFrom} />
            <FormField label="To (IST day)" type="date" value={to} onValueChange={setTo} />
            <FormField label="Symbol" value={symbol} onValueChange={setSymbol} placeholder="NIFTY" />
          </div>
          {loading && <p className="ui-field-hint" role="status">Loading fills{progress && progress.total > 0 ? ` (${progress.done} of ${progress.total})` : ""}...</p>}
          {paired && paired.open.length > 0 && (
            <p className="ui-field-hint">Still open, so not listed: {paired.open.map((o) => `${o.symbol} ${o.direction} ${o.qty}`).join(", ")}.</p>
          )}

          <div className="ui-kpi-grid">
            <KpiCard label="Net P&L" value={<Delta value={sum.net} />} context="closed trades shown" loading={loading} />
            <KpiCard label="Gross P&L" value={<Delta value={sum.gross} />} context="before costs" loading={loading} />
            <KpiCard label="Costs" value={<Money value={sum.costs} />} context="both legs" loading={loading} />
            <KpiCard label="Trades" value={<span className="ui-number">{sum.count}</span>} context="after filters" loading={loading} />
          </div>

          <DataTable label="Journal trades" rows={rows} rowKey={(r: JournalRow) => r.key} loading={loading} dense
            emptyMessage={paired && paired.trades.length > 0 ? "No trades match these filters." : "No closed trades yet."} columns={[
              { key: "when", label: "Exit (IST)", render: (r) => (r.kind === "trade" ? formatAsOf(r.trade.exitTs) : <strong>{r.day} total</strong>) },
              { key: "symbol", label: "Symbol", render: (r) => (r.kind === "trade" ? r.trade.symbol : `${r.count} trade${r.count === 1 ? "" : "s"}`) },
              { key: "side", label: "Side", render: (r) => (r.kind === "trade" ? r.trade.direction : "") },
              { key: "qty", label: "Qty", ...numeric((r) => (r.kind === "trade" ? r.trade.qty : "")) },
              { key: "entry", label: "Entry", ...numeric((r) => (r.kind === "trade" ? <Money value={r.trade.entryPrice} /> : "")) },
              { key: "exit", label: "Exit", ...numeric((r) => (r.kind === "trade" ? <Money value={r.trade.exitPrice} /> : "")) },
              { key: "gross", label: "Gross", ...numeric((r) => <Delta value={r.kind === "trade" ? r.trade.gross : r.gross} />) },
              { key: "costs", label: "Costs", ...numeric((r) => <Money value={r.kind === "trade" ? r.trade.costs : r.costs} />) },
              { key: "net", label: "Net P&L", ...numeric((r) => <Delta value={r.kind === "trade" ? r.trade.net : r.net} />) },
              { key: "reason", label: "Exit reason", render: (r) => (r.kind === "trade" ? r.trade.exitReason || "--" : "") },
              { key: "notes", label: "Notes", render: (r) => {
                if (r.kind !== "trade") return "";
                const note = notes[r.trade.key];
                return (
                  <span className="connections-actions">
                    {note?.tags.map((t) => <Badge key={t} variant="status">{t}</Badge>)}
                    {note?.note && <span className="ui-field-hint">{note.note}</span>}
                    <Button variant="ghost" onClick={() => setEditing(r.trade)} aria-label={`${note ? "Edit" : "Add"} note for ${r.trade.symbol} exited ${formatAsOf(r.trade.exitTs)}`}>{note ? "Edit" : "Add note"}</Button>
                  </span>
                );
              } },
            ]} />
        </>
      )}

      <Drawer open={editing !== null} title="Trade note" onClose={() => setEditing(null)}>
        {editing && <NoteForm key={editing.key} trade={editing} initial={notes[editing.key] ?? { note: "", tags: [] }} onCancel={() => setEditing(null)} onSave={(note, tags) => saveNote(editing, note, tags)} />}
      </Drawer>
    </div>
  );
}
