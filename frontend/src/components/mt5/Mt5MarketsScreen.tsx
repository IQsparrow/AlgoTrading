import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getMt5Symbol, getMt5Watch, listMt5Connections, listMt5Symbols, putMt5Watch, type Mt5Connection, type Mt5Symbol } from "../../api/mt5";
import { POLL_MS } from "../../lib/mt5";
import { chartHash, chartHref, lastConnectionKey, layoutKey, loadLayout, type ChartRoute } from "../../lib/mt5Chart";
import { groupCounts, hoursTodayIst, MAX_WATCH, plainNumber, toggleWatch } from "../../lib/mt5Market";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { Drawer } from "../ui/Drawer";
import { EmptyState } from "../ui/EmptyState";
import { FormField } from "../ui/FormField";
import { SelectField } from "../ui/SelectField";
import { Mt5AccountPanel } from "./Mt5AccountPanel";
import { Mt5OrdersLog } from "./Mt5OrdersLog";
import { Mt5OrderTicket } from "./Mt5OrderTicket";
import { Mt5KillSwitch, Mt5RiskPanel } from "./Mt5RiskPanel";
import { Mt5ConnectionLine } from "./Mt5ConnectionLine";
import { Mt5SymbolDetails } from "./Mt5SymbolDetails";
import { Mt5WatchPanel } from "./Mt5WatchPanel";
import { FAST_POLL_MS, LIVE_POLL_MS, useMt5Live, useMt5OrdersLog, useMt5Risk } from "./useMt5Orders";
import { useMt5Quotes } from "./useMt5Quotes";

const PAGE = 25;
const SEARCH_DELAY_MS = 300;
const ALL = "";

/** Open a symbol in the chart workspace: here, or in its own browser tab. */
function openChart(route: ChartRoute, newTab: boolean): void {
  if (newTab) window.open(chartHref(route), "_blank", "noopener");
  else window.location.hash = chartHash(route);
}

/**
 * Forex > Markets: the symbols of a connected broker account, with their real settings, a watch list
 * with live prices, and the account. Read-only: nothing here can place an order.
 */
export function Mt5MarketsScreen({ userId }: { userId: string | null }) {
  const user = userId ?? "anonymous";
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [connectionId, setConnectionId] = useState<string>(() => window.localStorage.getItem(lastConnectionKey(user)) ?? "");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState(ALL);
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<Mt5Symbol[] | null>(null);
  const [total, setTotal] = useState(0);
  const [tableError, setTableError] = useState("");
  const [groups, setGroups] = useState<{ group: string; count: number }[]>([]);
  const [watch, setWatch] = useState<string[]>([]);
  const [watchNote, setWatchNote] = useState("");
  const [drawer, setDrawer] = useState<Mt5Symbol | null>(null);
  const [ticket, setTicket] = useState<Mt5Symbol | null>(null);
  const [ordersOpen, setOrdersOpen] = useState(false);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const next = (await listMt5Connections()).items;
      setConnections(next);
      setLoadError("");
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void refresh();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  // The remembered connection, or the first one, when the remembered one is gone.
  const connection = useMemo(() => connections?.find((c) => c.id === connectionId) ?? connections?.[0] ?? null, [connections, connectionId]);
  const id = connection?.id ?? "";
  const syncedAt = connection?.symbols_synced_at ?? null;

  function pickConnection(next: string) {
    setConnectionId(next);
    window.localStorage.setItem(lastConnectionKey(user), next);
    setGroup(ALL);
    setSearch("");
    setQuery("");
    setOffset(0);
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search.trim());
      setOffset(0);
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [search]);

  const loadPage = useCallback(async () => {
    if (id === "") return;
    setTableError("");
    try {
      const page = await listMt5Symbols(id, { search: query, group, active: true, limit: PAGE, offset });
      setItems(page.items);
      setTotal(page.total);
    } catch (err) {
      setTableError(errorMessage(err));
      setItems([]);
    }
  }, [id, query, group, offset]);

  useEffect(() => {
    setItems(null);
    void loadPage();
  }, [loadPage, syncedAt]);

  // Groups come from every symbol's path; read all active symbols once per sync.
  useEffect(() => {
    if (id === "") return;
    let active = true;
    void (async () => {
      const all: Mt5Symbol[] = [];
      try {
        for (let at = 0; ; at += 500) {
          const page = await listMt5Symbols(id, { active: true, limit: 500, offset: at });
          all.push(...page.items);
          if (all.length >= page.total || page.items.length === 0) break;
        }
        if (active) setGroups(groupCounts(all));
      } catch {
        if (active) setGroups([]);
      }
    })();
    return () => {
      active = false;
    };
  }, [id, syncedAt]);

  useEffect(() => {
    if (id === "") return;
    let active = true;
    setWatch([]);
    getMt5Watch(id).then((w) => active && setWatch(w.symbols)).catch((err) => active && setWatchNote(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [id]);

  async function star(name: string) {
    const change = toggleWatch(watch, name);
    if (change.error) {
      setWatchNote(change.error);
      return;
    }
    const before = watch;
    setWatch(change.next);
    setWatchNote("");
    try {
      setWatch((await putMt5Watch(id, change.next)).symbols);
    } catch (err) {
      setWatch(before);
      setWatchNote(errorMessage(err));
    }
  }

  async function showDetails(name: string) {
    try {
      setDrawer(await getMt5Symbol(id, name));
    } catch (err) {
      setTableError(errorMessage(err));
    }
  }

  const route = (symbol: string): ChartRoute => ({
    connection: id,
    symbol,
    timeframe: loadLayout(window.localStorage, layoutKey(user, id)).timeframe,
  });

  const pages = Math.max(1, Math.ceil(total / PAGE));
  const page = Math.floor(offset / PAGE) + 1;

  // Orders: the app's log (every second), the terminal's positions, the risk settings and a price for the ticket.
  const log = useMt5OrdersLog(id, id !== "");
  const live = useMt5Live(id, id !== "", log.busy ? FAST_POLL_MS : LIVE_POLL_MS);
  const riskState = useMt5Risk(id);
  const quotes = useMt5Quotes(id, id !== "", watch.join("\n"));
  const ticketQuote = ticket ? quotes.rows?.find((q) => q.symbol === ticket.name) ?? null : null;

  if (connections === null && loadError === "") return <p className="ui-field-hint" role="status">Loading connections...</p>;
  return (
    <div className="connections-page mt5-page mt5-markets">
      <div className="deployment-page-head">
        <div>
          <h2>Markets <Badge variant="paper">{connection?.is_demo === false ? "MT5 · NOT DEMO" : "MT5 · DEMO"}</Badge></h2>
          <p className="ui-field-hint">The symbols of your broker account, with their real settings and live prices. Orders go to a demo account only, after the app's risk checks.</p>
        </div>
        {connection && <Mt5KillSwitch connection={connection} onChanged={() => { void refresh(); void riskState.reload(); }} />}
      </div>

      {loadError !== "" && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => void refresh() }} />}
      {connections !== null && connections.length === 0 && <EmptyState message="No MT5 connections yet. Create one on the MT5 screen, then come back." />}

      {connection && (
        <>
          <section className="ui-card" aria-label="Connection picker">
            <div className="mt5-picker">
              <SelectField label="Connection" value={connection.id} onValueChange={pickConnection}
                options={(connections ?? []).map((c) => ({ value: c.id, label: c.label }))} />
              <Mt5ConnectionLine connection={connection} />
            </div>
            {connection.state === "never_seen" && <Banner tone="info" text="The bridge has not checked in yet. Symbols appear after it connects." />}
            {connection.state === "offline" && <Banner tone="warn" text="The bridge is offline. The list below is what it last sent; prices are not live." />}
          </section>

          <div className="mt5-markets-grid">
            <section className="ui-card mt5-symbols" aria-label="Symbols">
              <div className="mt5-filters">
                <FormField label="Search" value={search} onValueChange={setSearch} placeholder="Name or description" maxLength={64} />
                <SelectField label="Group" value={group} onValueChange={(g) => { setGroup(g); setOffset(0); }}
                  options={[{ value: ALL, label: `All groups (${groups.reduce((n, g) => n + g.count, 0) || total})` }, ...groups.map((g) => ({ value: g.group, label: `${g.group} (${g.count})` }))]} />
                <p className="ui-field-hint mt5-limit" role="status">Watch list: {watch.length} of {MAX_WATCH}</p>
              </div>
              {watchNote !== "" && <Banner tone="warn" text={watchNote} onDismiss={() => setWatchNote("")} />}
              {tableError !== "" && <Banner tone="danger" text={tableError} action={{ label: "Retry", onClick: () => void loadPage() }} />}
              <DataTable label="Broker symbols" dense stickyFirst rows={items ?? []} loading={items === null && tableError === ""} rowKey={(s) => s.name}
                emptyMessage={connection.symbols_count === 0 ? "No symbols yet. They arrive after the bridge's first sync." : "No symbols match."}
                columns={[
                  {
                    key: "star", label: "Watch",
                    render: (s) => {
                      const on = watch.includes(s.name);
                      return <Button variant="ghost" aria-pressed={on} aria-label={`${on ? "Remove" : "Add"} ${s.name} ${on ? "from" : "to"} the watch list`}
                        title={on ? "Remove from the watch list" : watch.length >= MAX_WATCH ? `The watch list is full (${MAX_WATCH})` : "Add to the watch list"} onClick={() => void star(s.name)}>{on ? "★" : "☆"}</Button>;
                    },
                  },
                  { key: "symbol", label: "Symbol", render: (s) => <Button variant="ghost" title="Open in the chart" onClick={() => openChart(route(s.name), false)}>{s.name}</Button> },
                  { key: "description", label: "Description", render: (s) => s.description === "" ? "--" : s.description },
                  { key: "digits", label: "Digits", numeric: true, render: (s) => String(s.digits) },
                  { key: "contract", label: "Contract size", numeric: true, render: (s) => plainNumber(s.contract_size) },
                  { key: "lots", label: "Lot min / step / max", numeric: true, render: (s) => `${plainNumber(s.volume_min)} / ${plainNumber(s.volume_step)} / ${plainNumber(s.volume_max)}` },
                  { key: "swap", label: "Swap long / short", numeric: true, render: (s) => `${plainNumber(s.swap_long)} / ${plainNumber(s.swap_short)}` },
                  { key: "hours", label: "Hours today (IST)", render: (s) => hoursTodayIst(s.sessions) },
                  {
                    key: "actions", label: "",
                    render: (s) => (
                      <span className="mt5-row-actions">
                        <Button variant="ghost" onClick={() => setTicket(s)} aria-label={`Trade ${s.name}`}>Trade</Button>
                        <Button variant="ghost" onClick={() => void showDetails(s.name)} aria-label={`Details of ${s.name}`}>Details</Button>
                        <Button variant="ghost" onClick={() => openChart(route(s.name), true)} aria-label={`Open ${s.name} in a new tab`}>New tab</Button>
                      </span>
                    ),
                  },
                ]} />
              <div className="mt5-range">
                <Button onClick={() => setOffset(Math.max(0, offset - PAGE))} disabled={offset === 0}>Previous</Button>
                <span className="ui-field-hint">Page {page} of {pages} · {total.toLocaleString("en-US")} symbols</span>
                <Button onClick={() => setOffset(offset + PAGE)} disabled={page >= pages}>Next</Button>
              </div>
            </section>

            <Mt5WatchPanel connectionId={connection.id} watch={watch} quotes={quotes} onRemove={(n) => void star(n)} onOpen={(n) => openChart(route(n), false)} />
          </div>

          <Mt5AccountPanel connection={connection} live={live} log={log} onOrder={() => void log.reload()} />

          <section className="mt5-ws-account">
            <Button aria-expanded={ordersOpen} onClick={() => setOrdersOpen(!ordersOpen)}>
              {ordersOpen ? "Hide orders and risk" : `Orders log and risk settings (${log.total})`}
            </Button>
            {ordersOpen && (
              <>
                <Mt5OrdersLog log={log} />
                <Mt5RiskPanel connection={connection} risk={riskState.risk} error={riskState.error} save={riskState.save} />
              </>
            )}
          </section>
        </>
      )}

      <Drawer open={ticket !== null} title={ticket ? `Trade ${ticket.name}` : "Trade"} onClose={() => setTicket(null)}>
        {ticket && connection && (
          <Mt5OrderTicket connection={connection} symbol={ticket} bid={ticketQuote?.bid ?? null} ask={ticketQuote?.ask ?? null}
            watched={watch.includes(ticket.name)} risk={riskState.risk} log={log} onWatch={() => void star(ticket.name)}
            onPlaced={() => { void log.reload(); void live.reload(); }} />
        )}
      </Drawer>

      <Drawer open={drawer !== null} title={drawer ? `${drawer.name} settings` : "Symbol"} onClose={() => setDrawer(null)}>
        {drawer && <Mt5SymbolDetails symbol={drawer} />}
      </Drawer>
    </div>
  );
}
