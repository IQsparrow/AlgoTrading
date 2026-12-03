import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { listUnderlyings, type Underlying, type UnderlyingExchange, type UnderlyingKind } from "../api/fno";
import { errorMessage } from "../api/client";
import { groupUnderlyings, lotSizeText, underlyingTags } from "../lib/underlyings";

const SEARCH_DEBOUNCE_MS = 250;
const PAGE_SIZE = 50;

interface Props {
  /** The selected underlying key, for example "NIFTY" or "M&M". */
  value: string;
  onChange: (key: string, item: Underlying) => void;
  /** Restrict the list to indices or to stocks. */
  kind?: UnderlyingKind;
  exchange?: UnderlyingExchange;
  /** Also list names that are no longer in the broker's files. */
  includeInactive?: boolean;
  disabled?: boolean;
  id?: string;
  label?: string;
}

/** Searchable F&O underlying picker. The list is the server's search result (50 at most), grouped by kind and exchange. */
export function UnderlyingPicker({
  value, onChange, kind, exchange, includeInactive = false, disabled = false, id, label = "Underlying",
}: Props) {
  const generated = useId();
  const inputId = id ?? `${generated}-input`;
  const listId = `${generated}-list`;
  const box = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<Underlying[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [active, setActive] = useState(0);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    const timer = window.setTimeout(
      () => {
        listUnderlyings(
          { search: query, kind, exchange, active: includeInactive ? undefined : true, limit: PAGE_SIZE },
          controller.signal,
        )
          .then((page) => {
            if (controller.signal.aborted) return;
            setItems(page.items);
            setTotal(page.total);
            setActive(0);
            setError("");
            setLoading(false);
          })
          .catch((err: unknown) => {
            if (controller.signal.aborted) return;
            setItems([]);
            setTotal(0);
            setError(errorMessage(err));
            setLoading(false);
          });
      },
      query.trim() ? SEARCH_DEBOUNCE_MS : 0,
    );
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [open, query, kind, exchange, includeInactive, attempt]);

  const groups = groupUnderlyings(items);
  const flat = groups.flatMap((group) => group.items);
  const optionId = (index: number) => `${generated}-o${index}`;

  function close() {
    setOpen(false);
    setQuery("");
  }

  function pick(item: Underlying) {
    onChange(item.key, item);
    close();
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
        return;
      }
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((current) => (flat.length === 0 ? 0 : (current + step + flat.length) % flat.length));
    } else if (event.key === "Home" && open && flat.length > 0) {
      event.preventDefault();
      setActive(0);
    } else if (event.key === "End" && open && flat.length > 0) {
      event.preventDefault();
      setActive(flat.length - 1);
    } else if (event.key === "Enter" && open) {
      event.preventDefault();
      const item = flat[active];
      if (item) pick(item);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      close();
    }
  }

  const starts = groups.map((_, i) => groups.slice(0, i).reduce((n, g) => n + g.items.length, 0));
  return (
    <div
      className="ui-field underlying-picker"
      ref={box}
      onBlur={(event) => {
        if (!box.current?.contains(event.relatedTarget as Node | null)) close();
      }}
    >
      <label htmlFor={inputId}>{label}</label>
      <input
        id={inputId}
        type="text"
        role="combobox"
        autoComplete="off"
        disabled={disabled}
        aria-expanded={open}
        aria-controls={open && flat.length > 0 ? listId : undefined}
        aria-autocomplete="list"
        aria-activedescendant={open && flat.length > 0 ? optionId(active) : undefined}
        placeholder="Search name or key"
        value={open ? query : value}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onChange={(event) => {
          setOpen(true);
          setQuery(event.target.value);
        }}
        onKeyDown={onKeyDown}
      />
      {open && (
        <div className="underlying-popup">
          {error !== "" && (
            <div className="underlying-error" role="alert">
              <span>{error}</span>
              <button type="button" className="ui-button ui-button-ghost" onClick={() => setAttempt((n) => n + 1)}>Retry</button>
            </div>
          )}
          {error === "" && (
            <p className="ui-field-hint" role="status">
              {loading
                ? "Searching..."
                : flat.length === 0
                  ? "No matching underlyings."
                  : total > flat.length
                    ? `Showing ${flat.length} of ${total}. Type to narrow the list.`
                    : `${total} found`}
            </p>
          )}
          {flat.length > 0 && (
            <div id={listId} role="listbox" aria-label={label}>
              {groups.map((group, groupIndex) => {
                const start = starts[groupIndex];
                return (
                  <div key={group.id} role="group" aria-label={group.label}>
                    <div className="underlying-group" aria-hidden="true">{group.label}</div>
                    {group.items.map((item, index) => {
                      const flatIndex = start + index;
                      const tags = underlyingTags(item);
                      return (
                        <div
                          key={`${item.exchange}:${item.key}`}
                          id={optionId(flatIndex)}
                          role="option"
                          aria-selected={item.key === value}
                          className={`underlying-option${flatIndex === active ? " active" : ""}${item.active ? "" : " inactive"}`}
                          onMouseDown={(event) => event.preventDefault()}
                          onMouseEnter={() => setActive(flatIndex)}
                          onClick={() => pick(item)}
                        >
                          <strong>{item.key}</strong>
                          {item.display_name !== item.key && <span className="underlying-name">{item.display_name}</span>}
                          {item.lot_size !== null && <span className="ui-number underlying-lot">{lotSizeText(item)}</span>}
                          {tags.map((tag) => <span key={tag} className="underlying-tag">{tag}</span>)}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
