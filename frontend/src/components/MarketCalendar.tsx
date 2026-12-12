import { useCallback, useEffect, useState } from "react";
import { getHolidays, putHolidays, type Holiday } from "../api/market";
import { errorText } from "../lib/connections";
import {
  CALENDAR_WARNING,
  holidayBody,
  isIsoDay,
  parseHolidayLines,
  removeHoliday,
  sameHolidays,
  sortHolidays,
  weekdayOf,
} from "../lib/marketStatus";
import { ownerGate } from "../lib/shell";

interface Props {
  role: string | null;
  /** Called after a save so the top bar status refreshes at once. */
  onSaved: () => void;
}

/** NSE holiday list: owners edit it, members read it. Save replaces the whole list. */
export function MarketCalendar({ role, onSaved }: Props) {
  const gate = ownerGate(role);
  const [saved, setSaved] = useState<Holiday[] | null>(null);
  const [loaded, setLoaded] = useState(true);
  const [rows, setRows] = useState<Holiday[]>([]);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [busy, setBusy] = useState(false);
  const [day, setDay] = useState("");
  const [name, setName] = useState("");
  const [paste, setPaste] = useState("");
  const [pasteErrors, setPasteErrors] = useState<string[]>([]);
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    setLoadError("");
    getHolidays()
      .then((calendar) => {
        const list = sortHolidays(calendar.holidays);
        setSaved(list);
        setRows(list);
        setLoaded(calendar.holidays_loaded);
      })
      .catch((err: unknown) => setLoadError(errorText(err)));
  }, []);

  useEffect(load, [load]);

  const dirty = saved !== null && !sameHolidays(saved, rows);

  function addRow() {
    if (!isIsoDay(day)) {
      setSaveError("Pick a date to add.");
      return;
    }
    setSaveError("");
    setNotice("");
    setRows(sortHolidays([...rows, { day, name: name.trim() }]));
    setDay("");
    setName("");
  }

  function addFromPaste() {
    const parsed = parseHolidayLines(paste);
    setPasteErrors(parsed.errors);
    setNotice("");
    if (parsed.rows.length > 0) {
      setRows(sortHolidays([...rows, ...parsed.rows]));
      setPaste(parsed.errors.length === 0 ? "" : paste);
    }
  }

  async function save() {
    setBusy(true);
    setSaveError("");
    setNotice("");
    try {
      const calendar = await putHolidays(holidayBody(rows));
      const list = sortHolidays(calendar.holidays);
      setSaved(list);
      setRows(list);
      setLoaded(calendar.holidays_loaded);
      setNotice("Saved. The top bar now uses this calendar.");
      onSaved();
    } catch (err) {
      setSaveError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="paper-section" aria-label="Market calendar">
      <div className="paper-head">
        <h2>Market calendar</h2>
        <button
          type="button"
          className="btn-primary"
          onClick={() => void save()}
          disabled={gate.disabled || !dirty || busy}
          title={gate.hint ?? undefined}
        >
          {busy ? "Saving…" : "Save"}
          {gate.hint !== null && <span className="btn-hint"> · {gate.hint}</span>}
        </button>
      </div>
      <p className="muted small">
        NSE trading holidays, in IST. Weekends are closed already, so only weekday holidays belong here.
      </p>
      {saved !== null && !loaded && rows.length === 0 && (
        <p className="muted small" role="status">
          {CALENDAR_WARNING}
        </p>
      )}
      {loadError !== "" && (
        <p className="error" role="alert">
          {loadError}{" "}
          <button type="button" className="btn-ghost" onClick={load}>
            Retry
          </button>
        </p>
      )}
      {saveError !== "" && (
        <p className="error" role="alert">
          {saveError}
        </p>
      )}
      {notice !== "" && !dirty && <p role="status">{notice}</p>}

      {saved === null && loadError === "" && <p className="muted">Loading holidays...</p>}
      {saved !== null && (
        <div className="table-box">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Day</th>
                <th scope="col">Name</th>
                <th scope="col">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={4} className="muted">
                    No holidays entered.
                  </td>
                </tr>
              )}
              {rows.map((row, index) => (
                <tr key={`${row.day}-${index}`}>
                  <td className="mono">{row.day}</td>
                  <td>{weekdayOf(row.day)}</td>
                  <td>{row.name === "" ? <span className="muted">no name</span> : row.name}</td>
                  <td>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => setRows(removeHoliday(rows, index))}
                      disabled={gate.disabled || busy}
                      aria-label={`Remove ${row.day}`}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="calendar-add">
        <label>
          Date
          <input type="date" value={day} onChange={(e) => setDay(e.target.value)} disabled={gate.disabled || busy} />
        </label>
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} disabled={gate.disabled || busy} />
        </label>
        <button type="button" className="ui-button" onClick={addRow} disabled={gate.disabled || busy}>
          Add
        </button>
      </div>
      <label className="calendar-paste">
        Paste holidays, one per line: YYYY-MM-DD name
        <textarea
          rows={4}
          value={paste}
          onChange={(e) => setPaste(e.target.value)}
          disabled={gate.disabled || busy}
          placeholder={"2026-01-26 Republic Day\n2026-03-03 Holi"}
        />
      </label>
      <div className="paper-actions">
        <button type="button" className="ui-button" onClick={addFromPaste} disabled={gate.disabled || busy || paste.trim() === ""}>
          Add from paste
        </button>
      </div>
      {pasteErrors.length > 0 && (
        <ul className="error conn-problems" role="alert">
          {pasteErrors.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {gate.hint !== null && <p className="muted small">{gate.hint}: members can read the calendar but not change it.</p>}
    </section>
  );
}
