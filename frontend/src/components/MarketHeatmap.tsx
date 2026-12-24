import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../api/client";
import { getHeatmap, getInstrument, importMarketSnapshot, type Heatmap, type HeatmapUniverse, type HeatTile, type SnapshotImport } from "../api/market";
import type { Instrument } from "../api/types";
import { formatMoney } from "../lib/format";
import { heatClass, signedPct, turnoverText } from "../lib/heatmap";
import { treemap } from "../lib/treemap";
import { activeList, loadWatchlists } from "../lib/watchlistStore";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { SelectField } from "./ui/SelectField";

interface Props {
  /** Only the owner may import the NSE file. */
  role: string | null;
  /** Opens a stock on the chart. Tiles for stocks we hold no instrument for do nothing. */
  onOpenChart: (instrument: Instrument) => void;
}

const REFRESH_MS = 60_000;
/** Screen area one tile should get on average, in square pixels, and the fewest tiles ever shown. */
const TILE_AREA = 1300;
const MIN_TILES = 20;
const LEGEND = ["heat-down-4", "heat-down-3", "heat-down-2", "heat-down-1", "heat-flat", "heat-up-1", "heat-up-2", "heat-up-3", "heat-up-4"];
const LEGEND_TEXT = ["−3%", "−2%", "−1%", "−0.5%", "0", "+0.5%", "+1%", "+2%", "+3%"];

function dayText(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
}

function tileLabel(tile: HeatTile): string {
  return `${tile.symbol} ${signedPct(tile.change_pct)}, ${formatMoney(tile.price)}${tile.live ? ", live" : ""}`;
}

/**
 * Markets > Heatmap (C-3, D132): stocks as tiles sized by turnover and coloured by the day's change, with top
 * movers. Prices come from the NSE end-of-day file the owner imports; in market hours a stock the live feed
 * already streams shows its live price instead.
 */
export function MarketHeatmap({ role, onOpenChart }: Props) {
  const [universe, setUniverse] = useState<HeatmapUniverse>("fno");
  const [data, setData] = useState<Heatmap | null>(null);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [imported, setImported] = useState<SnapshotImport | null>(null);
  const [importError, setImportError] = useState("");
  // Stays open after an import so its result (or the refusal) is on screen.
  const [importOpen, setImportOpen] = useState(false);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const boxRef = useRef<HTMLDivElement | null>(null);
  const owner = role === "owner";

  const watch = useMemo(() => activeList(loadWatchlists(window.localStorage).state), []);
  const watchSymbols = useMemo(() => watch.items.filter((i) => i.exchange === "NSE" && i.segment === "EQ").map((i) => i.symbol), [watch]);

  const load = useCallback((signal?: AbortSignal) => {
    getHeatmap(universe, universe === "symbols" ? watchSymbols : [], 250, signal)
      .then((next) => { setData(next); setError(""); })
      .catch((err: unknown) => { if (!signal?.aborted) setError(`Could not load the heatmap: ${errorMessage(err)}`); });
  }, [universe, watchSymbols]);

  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    load(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(controller.signal); }, REFRESH_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  const hasTiles = data !== null && data.tiles.length > 0;
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const measure = () => setSize({ width: box.clientWidth, height: box.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, [hasTiles]);

  // A tile needs room to be read and tapped: a small box shows only the largest stocks by turnover.
  const fits = Math.max(MIN_TILES, Math.floor((size.width * size.height) / TILE_AREA));
  const placed = useMemo(
    () => (data ? treemap(data.tiles.slice(0, fits), (t) => Number(t.turnover), size.width, size.height, 0.0015) : []),
    [data, size, fits],
  );
  const cut = data !== null && size.width > 0 && data.tiles.length > fits;

  const openChart = (instrumentId: string) => {
    getInstrument(instrumentId).then(onOpenChart).catch((err: unknown) => setError(`Could not open the chart: ${errorMessage(err)}`));
  };

  const runImport = async () => {
    if (!file) return;
    setImporting(true);
    setImportError("");
    setImported(null);
    try {
      setImported(await importMarketSnapshot(file));
      setFile(null);
      load();
    } catch (err: unknown) {
      setImportError(`Import refused: ${errorMessage(err)}`);
    } finally {
      setImporting(false);
    }
  };

  const importForm = owner && (
    <details className="heat-import" open={importOpen || (data !== null && data.trade_date === null)} onToggle={(e) => setImportOpen(e.currentTarget.open)}>
      <summary>Import the NSE end-of-day file</summary>
      <p className="ui-field-hint">
        On nseindia.com open All Reports &gt; Equities and download “CM - UDiFF Common Bhavcopy Final (zip)” for the day. Choose that .zip here.
        The app never downloads from NSE itself. Importing a day again replaces it.
      </p>
      <div className="heat-import-row">
        <input type="file" accept=".zip,.csv" aria-label="NSE end-of-day file" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setImported(null); setImportError(""); }} />
        <Button variant="primary" disabled={file === null} busy={importing} busyLabel="Importing" onClick={() => void runImport()}>Import</Button>
      </div>
      {imported !== null && (
        <p className="ui-field-hint" role="status">
          Imported {dayText(imported.trade_date)}: {imported.rows.toLocaleString("en-IN")} stocks, {imported.matched.toLocaleString("en-IN")} matched to our instruments.
        </p>
      )}
      {importError !== "" && <Banner tone="danger" text={importError} />}
    </details>
  );

  const universes = [
    { value: "fno", label: "F&O stocks" },
    { value: "all", label: "All NSE stocks (top 250 by turnover)" },
    { value: "symbols", label: `Watchlist: ${watch.name}` },
  ];

  return (
    <section className="heatmap" aria-label="Heatmap">
      <header className="heat-head">
        <h2>Heatmap</h2>
        <SelectField label="Stocks" options={universes} value={universe} onValueChange={(v) => setUniverse(v as HeatmapUniverse)} />
        {data !== null && data.trade_date !== null && data.breadth !== null && (
          <p className="heat-summary" role="status">
            <span>{dayText(data.trade_date)}</span>
            <span>{data.count.toLocaleString("en-IN")} stocks</span>
            <span className="up">▲ {data.breadth.advances} up</span>
            <span className="down">▼ {data.breadth.declines} down</span>
            <span>{data.breadth.unchanged} unchanged</span>
            {data.live > 0 ? <Badge variant="status">{data.live} live</Badge> : <Badge variant="status">End of day</Badge>}
          </p>
        )}
      </header>
      {error !== "" && <Banner tone="danger" text={error} />}
      {data !== null && data.trade_date === null && (
        <EmptyState message={owner
          ? "No end-of-day file is imported yet. Import the free NSE file below to see the heatmap and movers."
          : "No end-of-day file is imported yet. The owner imports the free NSE file on this screen."} />
      )}
      {data !== null && data.trade_date !== null && !hasTiles && (
        <EmptyState message={universe === "symbols"
          ? "None of this watchlist's NSE stocks are in the imported file."
          : universe === "fno" ? "No F&O stocks are known yet. Refresh the contract files under Settings, or choose All NSE stocks." : "The imported file has no stocks."} />
      )}
      {hasTiles && data !== null && (
        <>
          <div className="heat-box" ref={boxRef} role="group" aria-label="Stocks by turnover and change">
            {placed.map(({ item, x, y, w, h }) => {
              const roomy = w >= 64 && h >= 40;
              const text = w >= 44 && h >= 22;
              return (
                <button key={item.symbol} type="button" className={`heat-tile ${heatClass(item.change_pct)}`}
                  style={{ left: x, top: y, width: w, height: h }} aria-label={tileLabel(item)} aria-disabled={item.instrument_id === null || undefined}
                  title={`${item.name}\n${formatMoney(item.price)}  ${signedPct(item.change_pct)}\nTurnover ${turnoverText(item.turnover)}${item.instrument_id === null ? "\nNot in our instrument list" : ""}`}
                  onClick={() => { if (item.instrument_id !== null) openChart(item.instrument_id); }}>
                  {text && <span className="heat-symbol">{item.symbol}</span>}
                  {roomy && <span className="heat-pct">{signedPct(item.change_pct)}</span>}
                </button>
              );
            })}
          </div>
          {cut && <p className="ui-field-hint heat-cut">Showing the {fits} largest by turnover of {data.count.toLocaleString("en-IN")}. The lists below cover them all.</p>}
          <ul className="heat-legend" aria-label="Colour scale: change on the day">
            {LEGEND.map((name, i) => <li key={name} className={name}>{LEGEND_TEXT[i]}</li>)}
          </ul>
          <div className="heat-movers">
            <Movers title="Top gainers" rows={data.movers.gainers} onOpenChart={openChart} />
            <Movers title="Top losers" rows={data.movers.losers} onOpenChart={openChart} />
            <Movers title="Most active" rows={data.movers.active} onOpenChart={openChart} turnover />
          </div>
        </>
      )}
      {importForm}
    </section>
  );
}

function Movers({ title, rows, onOpenChart, turnover = false }: { title: string; rows: HeatTile[]; onOpenChart: (id: string) => void; turnover?: boolean }) {
  return (
    <section className="heat-list" aria-label={title}>
      <h3>{title}</h3>
      {rows.length === 0 ? <p className="ui-field-hint">None.</p> : (
        <table className="ui-table">
          <thead><tr><th scope="col">Stock</th><th scope="col" className="ui-number">Price</th><th scope="col" className="ui-number">{turnover ? "Turnover" : "Change"}</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.symbol}>
                <td>
                  {row.instrument_id !== null
                    ? <button type="button" className="link-button" onClick={() => onOpenChart(row.instrument_id as string)}>{row.symbol}</button>
                    : row.symbol}
                </td>
                <td className="ui-number">{formatMoney(row.price)}</td>
                <td className={`ui-number ${turnover ? "" : Number(row.change_pct) > 0 ? "up" : Number(row.change_pct) < 0 ? "down" : ""}`}>
                  {turnover ? turnoverText(row.turnover) : signedPct(row.change_pct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
