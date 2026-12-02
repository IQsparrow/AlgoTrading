import { useEffect, useRef, useState } from "react";
import { getMt5Symbol, type Mt5QuoteRow } from "../../api/mt5";
import { ageText, MAX_WATCH, quoteStatus, spreadPoints } from "../../lib/mt5Market";
import { priceText } from "../../lib/mt5";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { useMt5Quotes } from "./useMt5Quotes";

interface Props {
  connectionId: string;
  /** The watch list in order; the panel reads its prices. */
  watch: string[];
  onOpen?: (symbol: string) => void;
  onRemove?: (symbol: string) => void;
  /** Prices read elsewhere (the chart reads them once for its own bid and ask lines); the panel then does not poll. */
  quotes?: { rows: Mt5QuoteRow[] | null; error: string };
  /** Symbol to highlight (the one on the chart). */
  current?: string;
}

/**
 * Live bid, ask, spread in points and the age of each watched symbol. Prices are read once a second
 * and only while the panel is on screen (the browser tab is visible). A price older than 10 seconds is
 * shown as stale.
 */
export function Mt5WatchPanel({ connectionId, watch, onOpen, onRemove, quotes, current }: Props) {
  const [points, setPoints] = useState<Record<string, string>>({});
  const asked = useRef(new Set<string>());
  const own = useMt5Quotes(connectionId, quotes === undefined, watch.join("\n"));
  const { rows, error } = quotes ?? own;
  // The size of one point comes from the symbol's own settings; read once per symbol.
  useEffect(() => {
    for (const name of watch) {
      if (asked.current.has(name)) continue;
      asked.current.add(name);
      getMt5Symbol(connectionId, name)
        .then((s) => setPoints((prev) => ({ ...prev, [name]: s.point })))
        .catch(() => asked.current.delete(name));
    }
  }, [connectionId, watch]);

  const shown = watch.map((name) => rows?.find((r) => r.symbol === name) ?? { symbol: name, bid: null, ask: null, time_msc: null, digits: null, age_ms: null });
  return (
    <section className="ui-card mt5-watch" aria-label="Watch list">
      <h3>Watch list <span className="ui-field-hint" aria-label="Watch list size">{watch.length} of {MAX_WATCH}</span></h3>
      {error !== "" && <Banner tone="danger" text={error} />}
      <DataTable label="Watched symbols" dense rows={shown} loading={rows === null && error === "" && watch.length > 0} rowKey={(r) => r.symbol}
        emptyMessage={`Nothing watched yet. Star a symbol to add it (up to ${MAX_WATCH}).`}
        columns={[
          { key: "symbol", label: "Symbol", render: (r) => (onOpen ? <Button variant="ghost" aria-pressed={r.symbol === current} onClick={() => onOpen(r.symbol)}>{r.symbol}</Button> : r.symbol) },
          { key: "bid", label: "Bid", numeric: true, render: (r) => (r.bid === null ? "--" : priceText(r.bid, r.digits ?? 5)) },
          { key: "ask", label: "Ask", numeric: true, render: (r) => (r.ask === null ? "--" : priceText(r.ask, r.digits ?? 5)) },
          { key: "spread", label: "Spread (pts)", numeric: true, render: (r) => (points[r.symbol] === undefined ? "--" : spreadPoints(r.bid, r.ask, points[r.symbol]) ?? "--") },
          {
            key: "age", label: "Age", numeric: true,
            render: (r) => {
              const status = quoteStatus(r.age_ms);
              return status === "none" ? <span className="ui-field-hint">No quote yet</span>
                : <span className={status === "stale" ? "mt5-stale" : ""} title={status === "stale" ? "No price for more than 10 seconds" : undefined}>{ageText(r.age_ms)}{status === "stale" ? " · stale" : ""}</span>;
            },
          },
          ...(onRemove ? [{ key: "remove", label: "", render: (r: Mt5QuoteRow) => <Button variant="ghost" aria-label={`Stop watching ${r.symbol}`} onClick={() => onRemove(r.symbol)}>Remove</Button> }] : []),
        ]} />
    </section>
  );
}
