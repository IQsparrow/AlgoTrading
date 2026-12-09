import { useCallback, useEffect, useMemo, useState } from "react";
import { errorMessage } from "../api/client";
import { getTrades, listAccounts, type TradesPage } from "../api/paper";
import type { PaperAccount } from "../api/types";
import {
  csvFileName, filterBySymbol, migrateNotes, totals, tradeRange, tradesToCsv, tradeSymbol, truncatedNote, withSubtotals, type JournalRow, type Trade,
} from "../lib/journal";
import { loadNotes, parseTags, saveNotes, withNote, MAX_NOTE_LENGTH, type NotesMap } from "../lib/journalNotesStore";
import { exitReasonLabel } from "../lib/format";
import { formatAsOf } from "../lib/market";
import { describeInstrument } from "../lib/paper";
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
import { HelpTip } from "./ui/HelpTip";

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
      <p className="ui-field-hint">{tradeSymbol(trade)} · {trade.direction} {trade.qty} · exit {formatAsOf(trade.exit_ts)}. Notes stay in this browser only.</p>
      <TextAreaField label="Note" value={note} onValueChange={setNote} maxLength={MAX_NOTE_LENGTH} />
      <FormField label="Tags" value={tags} onValueChange={setTags} hint="Separate with commas. Up to 8 tags." />
      <div className="ui-dialog-actions">
        <Button onClick={onCancel}>Cancel</Button>
        <Button variant="primary" type="submit">Save note</Button>
      </div>
    </form>
  );
}

/** Journal (B-06b): closed paper trades from the server, with filters, day subtotals, local notes and CSV. */
export function JournalScreen() {
  const [accounts, setAccounts] = useState<PaperAccount[] | null>(null);
  const [accountId, setAccountId] = useState("");
  const [page, setPage] = useState<TradesPage | null>(null);
  const [subtotals, setSubtotals] = useState(false);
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
    setPage(null);
    getTrades(accountId, tradeRange(from, to))
      .then((result) => active && setPage(result))
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => { active = false; };
  }, [accountId, from, to, retry]);

  // Notes made before trade ids existed move to the matching trade once.
  useEffect(() => {
    if (!page) return;
    const moved = migrateNotes(notes, page.items);
    if (moved.changed) {
      saveNotes(window.localStorage, moved.notes);
      setNotes(moved.notes);
    }
  }, [page, notes]);

  const visible = useMemo(() => (page ? filterBySymbol(page.items, symbol) : []), [page, symbol]);
  const rows = useMemo(() => withSubtotals(visible), [visible]);
  const sum = totals(visible);
  const account = accounts?.find((a) => a.id === accountId);
  const loading = accountId !== "" && page === null && error === "";
  const cut = page ? truncatedNote(page) : null;

  const saveNote = useCallback((trade: Trade, note: string, tags: string[]) => {
    setNotes((current) => {
      const next = withNote(current, trade.id, { note, tags });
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
          <div className="ui-heading-row"><h2>Journal</h2><HelpTip label="Journal">Closed paper trades, first in, first out, as the server works them out. Notes and tags stay in this browser.</HelpTip></div>
        </div>
        <div className="connections-actions">
          <Badge variant="paper">PAPER</Badge>
          <Button onClick={() => download(csvFileName(account?.name ?? "", from, to), tradesToCsv(visible, notes, { subtotals }))} disabled={visible.length === 0}>Export CSV</Button>
          <label className="rates-check"><input type="checkbox" checked={subtotals} onChange={(e) => setSubtotals(e.target.checked)} /> Include day subtotals</label>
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
          {loading && <p className="ui-field-hint" role="status">Loading trades...</p>}
          {cut && <Banner tone="info" text={cut} />}
          {page && page.open.length > 0 && (
            <section className="ui-card" aria-label="Still open">
              <h3>Still open</h3>
              <ul className="ui-field-hint">
                {page.open.map((o, i) => (
                  <li key={`${o.instrument_id}-${i}`}>{describeInstrument(o.instrument, "Instrument unavailable")} {o.direction} {o.qty} at {o.entry_price}, since {formatAsOf(o.entry_ts)}</li>
                ))}
              </ul>
            </section>
          )}

          <div className="ui-kpi-grid">
            <KpiCard label="Net P&L" value={<Delta value={sum.net} />} context="closed trades shown" loading={loading} />
            <KpiCard label="Gross P&L" value={<Delta value={sum.gross} />} context="before costs" loading={loading} />
            <KpiCard label="Costs" value={<Money value={sum.costs} />} context="both legs" loading={loading} />
            <KpiCard label="Trades" value={<span className="ui-number">{sum.count}</span>} context="after filters" loading={loading} />
          </div>

          <DataTable label="Journal trades" rows={rows} rowKey={(r: JournalRow) => r.key} loading={loading} dense
            emptyMessage={page && page.items.length > 0 ? "No trades match these filters." : "No closed trades yet."} columns={[
              { key: "when", label: "Exit (IST)", render: (r) => (r.kind === "trade" ? formatAsOf(r.trade.exit_ts) : <strong>{r.day} total</strong>) },
              { key: "symbol", label: "Symbol", render: (r) => (r.kind === "trade" ? tradeSymbol(r.trade) : `${r.count} trade${r.count === 1 ? "" : "s"}`) },
              { key: "side", label: "Side", render: (r) => (r.kind === "trade" ? r.trade.direction : "") },
              { key: "qty", label: "Qty", ...numeric((r) => (r.kind === "trade" ? r.trade.qty : "")) },
              { key: "entry", optional: true, label: "Entry", ...numeric((r) => (r.kind === "trade" ? <Money value={r.trade.entry_price} /> : "")) },
              { key: "exit", optional: true, label: "Exit", ...numeric((r) => (r.kind === "trade" ? <Money value={r.trade.exit_price} /> : "")) },
              { key: "gross", optional: true, label: "Gross", ...numeric((r) => <Delta value={r.kind === "trade" ? r.trade.gross : r.gross} />) },
              { key: "costs", optional: true, label: "Costs", ...numeric((r) => <Money value={r.kind === "trade" ? r.trade.costs : r.costs} />) },
              { key: "net", label: "Net P&L", ...numeric((r) => <Delta value={r.kind === "trade" ? r.trade.net : r.net} />) },
              { key: "reason", label: "Exit reason", render: (r) => (r.kind === "trade" ? exitReasonLabel(r.trade.exit_reason) : "") },
              { key: "notes", pinned: true, label: "Notes", render: (r) => {
                if (r.kind !== "trade") return "";
                const note = notes[r.trade.id];
                return (
                  <span className="connections-actions">
                    {note?.tags.map((t) => <Badge key={t} variant="status">{t}</Badge>)}
                    {note?.note && <span className="ui-field-hint">{note.note}</span>}
                    <Button variant="ghost" onClick={() => setEditing(r.trade)} aria-label={`${note ? "Edit" : "Add"} note for ${tradeSymbol(r.trade)} exited ${formatAsOf(r.trade.exit_ts)}`}>{note ? "Edit" : "Add note"}</Button>
                  </span>
                );
              } },
            ]} />
        </>
      )}

      <Drawer open={editing !== null} title="Trade note" onClose={() => setEditing(null)}>
        {editing && <NoteForm key={editing.id} trade={editing} initial={notes[editing.id] ?? { note: "", tags: [] }} onCancel={() => setEditing(null)} onSave={(note, tags) => saveNote(editing, note, tags)} />}
      </Drawer>
    </div>
  );
}
