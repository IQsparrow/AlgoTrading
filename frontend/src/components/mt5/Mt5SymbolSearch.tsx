import { useEffect, useState } from "react";
import { listMt5Symbols, type Mt5Symbol } from "../../api/mt5";

const SEARCH_DELAY_MS = 250;

/** Search the connection's symbols without leaving the chart. */
export function SymbolSearch({ connectionId, current, onPick }: { connectionId: string; current: string; onPick: (name: string) => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<Mt5Symbol[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const query = text.trim();
    if (query === "") {
      setFound([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      listMt5Symbols(connectionId, { search: query, active: true, limit: 8 })
        .then((page) => active && setFound(page.items))
        .catch(() => active && setFound([]));
    }, SEARCH_DELAY_MS);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [connectionId, text]);

  function pick(name: string) {
    onPick(name);
    setText("");
    setOpen(false);
  }
  return (
    <div className="mt5-search">
      <label>Symbol
        <input aria-label="Search symbols" value={text} placeholder={current === "" ? "Search a symbol" : `${current} · search another`} maxLength={64} autoComplete="off"
          onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
          onKeyDown={(e) => { if (e.key === "Enter" && found[0]) pick(found[0].name); if (e.key === "Escape") setOpen(false); }} />
      </label>
      {open && found.length > 0 && (
        <ul className="mt5-search-list" role="listbox" aria-label="Matching symbols">
          {found.map((s) => (
            <li key={s.name} role="option" aria-selected={s.name === current}>
              <button type="button" onClick={() => pick(s.name)}><strong>{s.name}</strong> <span className="ui-field-hint">{s.description}</span></button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
