import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { getNewsEvent, listNews, type NewsEvent, type NewsEventDetail } from "../../api/news";
import { categoryLabel, CATEGORY_OPTIONS, eventWhen, IMPORTANCE_OPTIONS, statusLabel, withUnit } from "../../lib/news";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { Drawer } from "../ui/Drawer";
import { FormField } from "../ui/FormField";
import { HelpTip } from "../ui/HelpTip";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { Toast } from "../ui/Toast";
import { NewsForm } from "./NewsForm";
import { NewsImportPanel } from "./NewsImportPanel";

type Open = { kind: "add" } | { kind: "import" } | { kind: "event"; event: NewsEventDetail; editing: boolean } | null;

const weight = (value: string) => <Badge variant={value === "high" ? "review" : "status"}>{value}</Badge>;

/** News and calendar events. Records only: nothing here places, blocks or changes an order. */
export function NewsScreen({ role }: { role: string | null }) {
  const owner = role === "owner";
  const [rows, setRows] = useState<NewsEvent[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const [importance, setImportance] = useState("");
  const [category, setCategory] = useState("");
  const [currency, setCurrency] = useState("");
  const [from, setFrom] = useState("");
  const [open, setOpen] = useState<Open>(null);
  const [openError, setOpenError] = useState("");
  const [toast, setToast] = useState("");
  const [saved, setSaved] = useState(0);
  const code = currency.length === 3 ? currency : ""; // a half-typed code must not empty the list

  const load = useCallback(() => {
    let active = true;
    listNews({ importance, category, currency: code, from })
      .then((answer) => { if (active) { setRows(answer.items); setTotal(answer.total); setError(""); } })
      .catch((err: unknown) => { if (active) { setRows([]); setError(`Could not read the events: ${errorMessage(err)}`); } });
    return () => { active = false; };
  }, [importance, category, code, from]);
  useEffect(() => load(), [load, saved]);

  const show = (id: string) => {
    setOpenError("");
    getNewsEvent(id)
      .then((event) => setOpen({ kind: "event", event, editing: false }))
      .catch((err: unknown) => setOpenError(`Could not open the event: ${errorMessage(err)}`));
  };
  const done = (message: string) => { setToast(message); setSaved((n) => n + 1); };

  const columns: TableColumn<NewsEvent>[] = [
    { key: "when", label: "When", render: (e) => <span className="news-when" title={eventWhen(e).utc}>{eventWhen(e).text}</span> },
    { key: "title", label: "Event", render: (e) => <Button variant="ghost" className="news-title" onClick={() => show(e.id)}>{e.title}</Button> },
    { key: "importance", label: "Importance", render: (e) => weight(e.importance) },
    { key: "currency", label: "Currency", render: (e) => e.currency || e.country || "—" },
    { key: "actual", label: "Actual", numeric: true, render: (e) => withUnit(e.actual, e.unit) },
    { key: "consensus", label: "Expected", numeric: true, render: (e) => withUnit(e.consensus, e.unit) },
    { key: "previous", label: "Previous", numeric: true, optional: true, render: (e) => withUnit(e.previous, e.unit) },
    { key: "status", label: "Status", optional: true, render: (e) => statusLabel(e.status) },
  ];
  const filtered = importance !== "" || category !== "" || code !== "" || from !== "";

  return (
    <section className="news-page" aria-label="News events">
      <div className="ui-heading-row">
        <h2>News events</h2>
        <HelpTip label="News events">Calendar and news events you add or import. They are records only: nothing here places, blocks or changes an order.</HelpTip>
      </div>
      <div className="news-filters">
        <SelectField label="Importance" value={importance} options={[{ value: "", label: "All" }, ...IMPORTANCE_OPTIONS]} onValueChange={setImportance} />
        <SelectField label="Category" value={category} options={[{ value: "", label: "All" }, ...CATEGORY_OPTIONS]} onValueChange={setCategory} />
        <FormField label="Currency" placeholder="USD, INR" value={currency} maxLength={3} onValueChange={(v) => setCurrency(v.toUpperCase())} />
        <FormField label="From date" type="date" value={from} onValueChange={setFrom} />
        {owner && <div className="news-actions">
          <Button variant="primary" onClick={() => setOpen({ kind: "add" })}>Add event</Button>
          <Button onClick={() => setOpen({ kind: "import" })}>Import file</Button>
        </div>}
      </div>
      {openError !== "" && <InlineNote tone="danger" text={openError} />}
      <DataTable label="Events" columns={columns} rows={rows ?? []} rowKey={(e) => e.id} loading={rows === null}
        error={error} onRetry={() => setSaved((n) => n + 1)}
        emptyMessage={filtered ? "No event matches these filters." : owner ? "No events yet. Add one, or import a file." : "No events yet. The server owner adds them."} />
      {total > (rows?.length ?? 0) && <InlineNote text={`Showing ${rows?.length ?? 0} of ${total} events. Narrow the filters to see the rest.`} />}

      <Drawer open={open?.kind === "add"} title="Add event" onClose={() => setOpen(null)}>
        {open?.kind === "add" && <NewsForm event={null} onSaved={() => { setOpen(null); done("Event added."); }} />}
      </Drawer>
      <Drawer open={open?.kind === "import"} title="Import events" onClose={() => setOpen(null)}>
        {open?.kind === "import" && <NewsImportPanel onImported={(answer) => { setOpen(null); done(`Imported: ${answer.created} new, ${answer.changed} corrected.`); }} />}
      </Drawer>
      <Drawer open={open?.kind === "event"} title={open?.kind === "event" ? open.event.title : ""} onClose={() => setOpen(null)}>
        {open?.kind === "event" && (open.editing
          ? <NewsForm event={open.event} onSaved={(event) => { setOpen({ kind: "event", event, editing: false }); done("Correction saved."); }} />
          : <EventDetail event={open.event} onCorrect={owner ? () => setOpen({ ...open, editing: true }) : null} />)}
      </Drawer>
      {toast !== "" && <Toast message={toast} onDismiss={() => setToast("")} />}
    </section>
  );
}

function EventDetail({ event, onCorrect }: { event: NewsEventDetail; onCorrect: (() => void) | null }) {
  return (
    <>
      <dl className="news-detail">
        <dt>When</dt><dd title={eventWhen(event).utc}>{eventWhen(event).text}</dd>
        <dt>Category</dt><dd>{categoryLabel(event.category)}</dd>
        <dt>Importance</dt><dd>{weight(event.importance)}</dd>
        <dt>Status</dt><dd>{statusLabel(event.status)}</dd>
        <dt>Country, currency</dt><dd>{[event.country, event.currency].filter(Boolean).join(", ") || "—"}</dd>
        <dt>Actual</dt><dd className="ui-number">{withUnit(event.actual, event.unit)}</dd>
        <dt>Expected</dt><dd className="ui-number">{withUnit(event.consensus, event.unit)}</dd>
        <dt>Previous</dt><dd className="ui-number">{withUnit(event.previous, event.unit)}</dd>
        <dt>Source</dt>
        <dd>{event.source_url ? <a href={event.source_url} target="_blank" rel="noopener noreferrer">{event.source_name || event.source_url}</a> : event.source_name || "—"}</dd>
        {event.summary !== "" && <><dt>Notes</dt><dd className="news-notes">{event.summary}</dd></>}
      </dl>
      {event.backfilled && <InlineNote text="Added after it happened, so this is not what was known at the time." />}
      {onCorrect && <Button onClick={onCorrect}>Correct</Button>}
      <h3>History</h3>
      <ol className="news-history" reversed>
        {event.history.map((v) => (
          <li key={v.version}>
            {eventWhen({ scheduled_at: null, occurred_at: v.known_at }).text}: {statusLabel(v.status)}, actual {withUnit(v.actual, v.unit)}, expected {withUnit(v.consensus, v.unit)}
            {" "}({v.origin === "import" ? "imported" : "typed"})
          </li>
        ))}
      </ol>
    </>
  );
}
