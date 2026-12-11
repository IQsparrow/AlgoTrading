import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2, X } from "lucide-react";
import { apiRequest, errorMessage } from "../api/client";
import type { LiveStatus } from "../api/connections";
import type { Instrument } from "../api/types";
import { EMPTY, priceText, quoteNote, sessionMissing, tickAge, type QuoteCell } from "../lib/brokerSession";
import { formatAsOf } from "../lib/market";
import { instrumentsUrl } from "../lib/market";
import {
  activeList, addItem, createList, deleteList, loadWatchlists, moveItem, nameProblem, removeItem, renameList, saveWatchlists, seedState, setActive,
  MAX_NAME_LENGTH, type Edit, type WatchlistState,
} from "../lib/watchlistStore";
import { Button } from "./ui/Button";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";
import { SessionNotice } from "./SessionNotice";
import { useInstrumentQuotes } from "./useInstrumentQuotes";

const SEGMENTS = ["ALL", "IDX", "EQ", "FUT", "OPT"] as const;
type SegmentFilter = (typeof SEGMENTS)[number];
const DEFAULT_SYMBOL = "NIFTY 50";
const SEARCH_DEBOUNCE_MS = 250;

interface Props {
  selectedId: string;
  onSelect: (instrument: Instrument) => void;
  /** Bumped by the toolbar search button: focus the search box. */
  focusSearchSignal?: number;
  /**
   * Markets > Watchlist: show live prices for the saved rows, polled every 2 s while visible. `session` is the
   * shell's broker status (null until known); with no session the rows wait and resume after login by themselves.
   */
  liveQuotes?: boolean;
  session?: LiveStatus | null;
}

export function Watchlist({ selectedId, onSelect, focusSearchSignal = 0, liveQuotes = false, session = null }: Props) {
  const [query, setQuery] = useState("");
  const [segment, setSegment] = useState<SegmentFilter>("ALL");
  const [items, setItems] = useState<Instrument[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [store, setStore] = useState<WatchlistState>(() => loadWatchlists(window.localStorage).state);
  const [editing, setEditing] = useState<"new" | "rename" | null>(null);
  const [nameText, setNameText] = useState("");
  const [nameError, setNameError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const list = activeList(store);
  const sessionGone = liveQuotes && sessionMissing(session);
  // Every saved row is asked: a stored copy may predate the contract import that gave it a broker token.
  const quotes = useInstrumentQuotes(list.items.map((i) => i.id), liveQuotes && !sessionGone);

  const commit = useCallback((next: WatchlistState) => {
    setStore(next);
    saveWatchlists(window.localStorage, next);
  }, []);

  const apply = (edit: Edit): boolean => {
    if (!edit.ok) {
      setNotice(edit.error);
      return false;
    }
    setNotice("");
    commit(edit.state);
    return true;
  };

  // First use: fill the default list with a few indices, once.
  useEffect(() => {
    if (store.seeded) return;
    let active = true;
    apiRequest<Instrument[]>(instrumentsUrl("", "IDX", 10))
      .then((indices) => active && setStore((current) => {
        const next = seedState(current, indices);
        saveWatchlists(window.localStorage, next);
        return next;
      }))
      .catch(() => undefined);
    return () => { active = false; };
  }, [store.seeded]);

  useEffect(() => {
    if (focusSearchSignal > 0) searchRef.current?.focus();
  }, [focusSearchSignal]);

  function submitName(event: React.FormEvent) {
    event.preventDefault();
    const problem = nameProblem(store, nameText, editing === "rename" ? list.id : undefined);
    if (problem) {
      setNameError(problem);
      return;
    }
    const edit = editing === "rename" ? renameList(store, list.id, nameText) : createList(store, nameText);
    if (apply(edit)) {
      setEditing(null);
      setNameText("");
      setNameError("");
    }
  }

  // Initial selection: exact NIFTY 50 lookup, never a result-position guess.
  useEffect(() => {
    if (selectedId) {
      return;
    }
    let active = true;
    apiRequest<Instrument[]>(instrumentsUrl("", "IDX"))
      .then((list) => {
        if (!active) {
          return;
        }
        const pick = list.find((i) => i.symbol === DEFAULT_SYMBOL) ?? list[0];
        if (pick) {
          onSelect(pick);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(errorMessage(err));
        }
      });
    return () => {
      active = false;
    };
    // Runs until something is selected; onSelect is stable enough for a one-time pick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    const timer = window.setTimeout(
      () => {
        apiRequest<Instrument[]>(instrumentsUrl(query, segment))
          .then((list) => {
            if (active) {
              setItems(list);
              setError(null);
            }
          })
          .catch((err: unknown) => {
            if (active) {
              setError(errorMessage(err));
            }
          })
          .finally(() => {
            if (active) {
              setLoading(false);
            }
          });
      },
      query ? SEARCH_DEBOUNCE_MS : 0,
    );
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, segment, retry]);

  return (
    <aside className="watchlist">
      <div className="panel-title">Watchlists</div>
      <div className="watch-lists">
        <SelectField label="Watchlist" value={list.id} onValueChange={(id) => commit(setActive(store, id))}
          options={store.lists.map((l) => ({ value: l.id, label: `${l.name} (${l.items.length})` }))} />
        <div className="watch-list-actions">
          <Button aria-label="New list" title="New list" onClick={() => { setEditing("new"); setNameText(""); setNameError(""); }}><Plus size={16} aria-hidden="true" /></Button>
          <Button aria-label="Rename list" title="Rename list" onClick={() => { setEditing("rename"); setNameText(list.name); setNameError(""); }}><Pencil size={16} aria-hidden="true" /></Button>
          <Button aria-label="Delete list" title="Delete list" onClick={() => setConfirmDelete(true)}><Trash2 size={16} aria-hidden="true" /></Button>
        </div>
      </div>
      {editing !== null && (
        <form className="watch-name-form" onSubmit={submitName} aria-label={editing === "new" ? "New list" : "Rename list"}>
          <FormField label={editing === "new" ? "New list name" : "List name"} value={nameText} onValueChange={setNameText} maxLength={MAX_NAME_LENGTH + 10}
            error={nameError || undefined} autoFocus />
          <div className="watch-list-actions">
            <Button type="submit" variant="primary">{editing === "new" ? "Create list" : "Save name"}</Button>
            <Button onClick={() => { setEditing(null); setNameError(""); }}>Cancel</Button>
          </div>
        </form>
      )}
      {notice && <Banner tone="info" text={notice} />}
      {liveQuotes && list.items.length > 0 && <SessionNotice status={session} detail="Prices resume by themselves after login." />}
      {list.items.length === 0 ? (
        <EmptyState message="This list is empty. Search below and press Add to put instruments here." />
      ) : (
        <ul className={`watch-saved${liveQuotes ? " watch-saved-live" : ""}`} aria-label={`${list.name} instruments`}>
          {list.items.map((i, index) => (
            <li key={i.id} className="watch-item">
              <Button type="button" className={`instrument-row${i.id === selectedId ? " selected" : ""}`} onClick={() => onSelect(i)}>
                <span className="sym">{i.symbol}</span>
                <span className="seg">{i.segment}</span>
                {i.expiry_date && <span className="seg">{i.expiry_date}</span>}
                {i.tradable === false && <span className="not-tradable-tag">not tradable</span>}
                <span className="name">{i.name}</span>
              </Button>
              {liveQuotes && <QuoteLine symbol={i.symbol} cell={quotes[i.id]} sessionGone={sessionGone} />}
              <span className="watch-item-actions">
                <Button aria-label={`Move ${i.symbol} up`} title="Move up" disabled={index === 0} onClick={() => commit(moveItem(store, list.id, i.id, -1))}><ArrowUp size={14} aria-hidden="true" /></Button>
                <Button aria-label={`Move ${i.symbol} down`} title="Move down" disabled={index === list.items.length - 1} onClick={() => commit(moveItem(store, list.id, i.id, 1))}><ArrowDown size={14} aria-hidden="true" /></Button>
                <Button aria-label={`Remove ${i.symbol} from ${list.name}`} title="Remove" onClick={() => commit(removeItem(store, list.id, i.id))}><X size={14} aria-hidden="true" /></Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <div className="panel-title">Search</div>
      <input
        ref={searchRef}
        className="search"
        type="search"
        placeholder="Search symbol or name"
        aria-label="Search instruments"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="chip-row" role="group" aria-label="Segment">
        {SEGMENTS.map((s) => (
          <Button
            key={s}
            type="button"
            className={`chip${s === segment ? " active" : ""}`}
            aria-pressed={s === segment}
            onClick={() => setSegment(s)}
          >
            {s}
          </Button>
        ))}
      </div>
      <div className="muted small">{loading ? "Searching..." : `${items.length} shown`}</div>
      {error && (
        <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setRetry((value) => value + 1) }} />
      )}
      {loading && <div className="chart-watchlist-loading" aria-label="Loading instruments">
        <span className="ui-skeleton" /><span className="ui-skeleton" /><span className="ui-skeleton" />
      </div>}
      {!loading && !error && items.length === 0 && <EmptyState message="No instruments match this search." />}
      <ul className="instrument-list" aria-busy={loading}>
        {items.map((i) => (
          <li key={i.id} className="watch-item">
            <Button
              type="button"
              className={`instrument-row${i.id === selectedId ? " selected" : ""}`}
              onClick={() => onSelect(i)}
            >
              <span className="sym">{i.symbol}</span>
              <span className="seg">{i.segment}</span>
              {i.expiry_date && <span className="seg">{i.expiry_date}</span>}
              {i.data_source && <Badge variant={i.data_source === "synthetic" ? "synthetic" : "real"}>{i.data_source}</Badge>}
              {i.tradable === false && <span className="not-tradable-tag">not tradable</span>}
              <span className="name">{i.name}</span>
            </Button>
            <Button aria-label={`Add ${i.symbol} to ${list.name}`} title={`Add to ${list.name}`} disabled={list.items.some((x) => x.id === i.id)} onClick={() => apply(addItem(store, list.id, i))}>
              <Plus size={14} aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
      <ConfirmDialog open={confirmDelete} title={`Delete ${list.name}?`} confirmLabel="Delete list"
        consequence={store.lists.length === 1 ? "This is your only list, so an empty one takes its place. The instruments themselves are not affected." : "The list is removed from this browser. The instruments themselves are not affected."}
        onClose={() => setConfirmDelete(false)} onConfirm={() => { commit(deleteList(store, list.id)); setConfirmDelete(false); setNotice(""); }} />
    </aside>
  );
}

/** One saved row's live numbers: LTP, change, bid/ask and tick age; a dash for anything not sent. */
function QuoteLine({ symbol, cell, sessionGone }: { symbol: string; cell: QuoteCell | undefined; sessionGone: boolean }) {
  const quote = sessionGone ? null : (cell?.quote ?? null);
  const note = quoteNote(cell, sessionGone);
  const tickAt = quote?.feed_time ?? quote?.received_at ?? null;
  return (
    <span className="watch-quote" role="group" aria-label={`${symbol} quote`}>
      <span className="watch-quote-cell"><span className="watch-quote-label">LTP</span><span className="ui-number">{priceText(quote?.ltp)}</span></span>
      <span className="watch-quote-cell" title="The quote route sends no previous close yet, so the change is not shown.">
        <span className="watch-quote-label">Chg</span><span className="ui-number">{EMPTY}</span>
      </span>
      <span className="watch-quote-cell"><span className="watch-quote-label">Bid / Ask</span>
        <span className="ui-number">{priceText(quote?.bid)} / {priceText(quote?.ask)}</span></span>
      <span className="watch-quote-cell" title={tickAt === null ? undefined : `Last tick ${formatAsOf(tickAt)}`}>
        <span className="watch-quote-label">Age</span><span className="ui-number">{tickAge(quote?.age_seconds)}</span>
      </span>
      {note !== null && <span className="watch-quote-note" title={note.title}>{note.text}</span>}
      {cell === undefined && !sessionGone && <span className="watch-quote-note">loading</span>}
    </span>
  );
}
