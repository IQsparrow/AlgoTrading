import { ArrowUp, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getIndiaWatchList, saveIndiaWatchList, type IndiaWatch, type IndiaWatchList } from "../../api/indiaOrderflow";
import { mostContracts } from "../../lib/indiaOrderflow";
import { UnderlyingPicker } from "../UnderlyingPicker";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";

const FUTURES = [{ value: "10", label: "This month" }, { value: "11", label: "Both months" }, { value: "01", label: "Next month" }, { value: "00", label: "No future" }];
const STRIKES = [{ value: "", label: "No options" }, { value: "0", label: "At the money" }, ...[1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: `At the money ±${n}` }))];
const EXPIRIES = [{ value: "1", label: "Nearest" }, { value: "2", label: "Nearest 2" }, { value: "3", label: "Nearest 3" }];

/** The names the Indian feed follows, most important first. The contracts are worked out by the server each day, so nothing here expires. */
export function IndiaWatchTab({ running, onSaved }: { running: boolean; onSaved: () => void }) {
  const [saved, setSaved] = useState<IndiaWatchList | null>(null);
  const [items, setItems] = useState<IndiaWatch[]>([]);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const shown = useRef(true);

  useEffect(() => {
    shown.current = true;
    const controller = new AbortController();
    getIndiaWatchList(controller.signal).then((list) => {
      setSaved(list);
      setItems(list.items);
      setError("");
    }).catch((err: unknown) => { if (!controller.signal.aborted) setError(errorMessage(err)); });
    return () => { shown.current = false; controller.abort(); };
  }, [attempt]);

  function edit(next: IndiaWatch[], say = "") {
    setItems(next);
    setNote(say);
  }
  const change = (name: string, part: Partial<IndiaWatch>) => edit(items.map((item) => (item.underlying === name ? { ...item, ...part } : item)));

  function add(name: string, exchange: "NSE" | "BSE") {
    if (items.some((item) => item.underlying === name)) setNote(`${name} is already on the list.`);
    else edit([...items, { underlying: name, exchange, future: true, next_future: false, strikes_around: null, option_expiries: 1 }]);
  }

  async function save() {
    setBusy(true);
    try {
      const list = await saveIndiaWatchList(items);
      onSaved();
      if (!shown.current) return;
      setSaved(list);
      edit(list.items, running ? "Saved. The feed starts again with this list." : "Saved. The feed uses this list when you press Start.");
      setError("");
    } catch (err) {
      if (shown.current) setError(errorMessage(err));
    } finally {
      if (shown.current) setBusy(false);
    }
  }

  if (saved === null) {
    return error === ""
      ? <p className="ui-field-hint" role="status">Loading the watch list…</p>
      : <InlineNote tone="danger" text={`Could not read the watch list: ${error}`} action={{ label: "Retry", onClick: () => { setError(""); setAttempt((n) => n + 1); } }} />;
  }

  const total = items.reduce((sum, item) => sum + mostContracts(item), 0);
  const over = total > saved.limit;
  const changed = JSON.stringify(items) !== JSON.stringify(saved.items);
  return (
    <section className="flow-panel" aria-label="Watch list">
      <header className="flow-panel-head">
        <h3>Watch list</h3>
        <span className={`ui-number${over ? " of-over" : ""}`} role="status">{`${total} of ${saved.limit} contracts`}</span>
      </header>
      {error !== "" && <Banner tone="danger" text={error} onDismiss={() => setError("")} />}
      <ol className="of-watch">
        {items.map((item, index) => (
          <li key={item.underlying} aria-label={item.underlying}>
            <div className="of-watch-name">
              <strong>{item.underlying}</strong>
              <span className="ui-field-hint">{`${item.exchange} · ${mostContracts(item)} contracts`}</span>
            </div>
            <SelectField label="Futures" value={`${Number(item.future)}${Number(item.next_future)}`} options={FUTURES} disabled={busy}
              onValueChange={(value) => change(item.underlying, { future: value[0] === "1", next_future: value[1] === "1" })} />
            <SelectField label="Options" value={item.strikes_around === null ? "" : String(item.strikes_around)} options={STRIKES} disabled={busy}
              onValueChange={(value) => change(item.underlying, { strikes_around: value === "" ? null : Number(value) })} />
            <SelectField label="Option expiries" value={String(item.option_expiries)} options={EXPIRIES} disabled={busy || item.strikes_around === null}
              onValueChange={(value) => change(item.underlying, { option_expiries: Number(value) })} />
            <div className="of-watch-act">
              <Button variant="ghost" aria-label={`Move ${item.underlying} up`} title="Move up" disabled={busy || index === 0}
                onClick={() => edit([...items.slice(0, index - 1), item, items[index - 1], ...items.slice(index + 1)])}><ArrowUp size={18} aria-hidden="true" /></Button>
              <Button variant="ghost" aria-label={`Remove ${item.underlying}`} title="Remove" disabled={busy} onClick={() => edit(items.filter((other) => other !== item))}><X size={18} aria-hidden="true" /></Button>
            </div>
          </li>
        ))}
      </ol>
      {over && <InlineNote tone="warn" text={`The feed streams ${saved.limit} contracts at most. Choose fewer strikes, expiries or names.`} />}
      {items.length === 0 && <InlineNote text="Add at least one name." />}
      {note !== "" && <p className="ui-field-hint" role="status">{note}</p>}
      <div className="of-watch-foot">
        <UnderlyingPicker label="Add a name" value="" disabled={busy} onChange={(key, item) => add(key, item.exchange)} />
        <Button disabled={busy || !changed} onClick={() => edit(saved.items)}>Undo changes</Button>
        <Button variant="primary" busy={busy} busyLabel="Saving" disabled={!changed || over || items.length === 0} onClick={() => void save()}>Save</Button>
      </div>
      <p className="ui-field-hint">The index or share itself is always followed; the strikes at the money are found from its price and follow it. The most important name goes first.{running ? " Saving starts the feed again." : ""}</p>
    </section>
  );
}
