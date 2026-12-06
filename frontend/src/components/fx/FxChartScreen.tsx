import { useCallback, useEffect, useMemo, useState } from "react";
import { getFxMarket, listFxCandles, listFxPairs, seedFxPairs, type FxCandleRow, type FxMarket, type FxPair } from "../../api/fx";
import { TIMEFRAMES, type Timeframe } from "../../api/types";
import { errorText } from "../../lib/connections";
import { ZONE_NOTE, cursorSeconds, formatChartTime, formatPrice, fxMarketText, isSynthetic, lastQuote, sourceLabel, toFxBars, type ChartZone } from "../../lib/fx";
import type { ParsedRoute } from "../../lib/mt5Chart";
import { ownerGate } from "../../lib/shell";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { ReplayBar } from "../ReplayBar";
import { Mt5ChartWorkspace } from "../mt5/Mt5ChartWorkspace";
import { SourceSwitch } from "./FxBrokerSource";
import { useBrokerConnections, useFxSource } from "./useBrokerSource";
import { FxChart } from "./FxChart";
import { FxHeader, PairSelect } from "./FxHeader";
import { useFxReplay } from "./useFxReplay";

/** Forex chart: broker symbols when a connection exists, the built-in pairs as an offline sample. */
export function FxChartScreen({ role, initial = null }: { role: string | null; initial?: ParsedRoute | null }) {
  const { connections } = useBrokerConnections();
  const { source, setSource, connectionId, setConnectionId } = useFxSource(connections);
  if (connections === null) return <p className="ui-field-hint" role="status">Loading...</p>;
  if (connections.length === 0) return <SampleChart role={role} />;
  // An address that names a connection and a symbol opens that chart as it is.
  if (initial !== null) return <div className="fx-page"><Mt5ChartWorkspace key={initial.connection} route={initial} onBack={() => undefined} embedded /></div>;
  return (
    <div className="fx-page">
      {source === "broker"
        ? <FxHeader title="Forex chart" text="Real symbols and prices from your MT5 connection." simulated={false} />
        : <FxHeader title="Forex pairs and chart (offline sample)" text="Built-in pairs with synthetic prices, not your broker's." />}
      <SourceSwitch connections={connections} source={source} onSource={setSource} connectionId={connectionId} onConnection={setConnectionId} />
      {source === "broker"
        ? <Mt5ChartWorkspace key={connectionId} route={{ connection: connectionId, symbol: "", timeframe: null }} onBack={() => undefined} embedded />
        : <SampleChart role={role} headless />}
    </div>
  );
}

/** Forex pairs and chart (B-24): the pair list, a mid-price chart with bid and ask, market hours. */
function SampleChart({ role, headless = false }: { role: string | null; headless?: boolean }) {
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
  const [market, setMarket] = useState<FxMarket | null>(null);
  const [marketFailed, setMarketFailed] = useState(false);
  const [pairId, setPairId] = useState("");
  const [timeframe, setTimeframe] = useState<Timeframe>("60m");
  const [rows, setRows] = useState<FxCandleRow[] | null>(null);
  const [error, setError] = useState("");
  const [chartError, setChartError] = useState("");
  const [busy, setBusy] = useState(false);
  const [zone, setZone] = useState<ChartZone>("UTC");
  const gate = ownerGate(role);

  const loadPairs = useCallback(async () => {
    setError("");
    try {
      const next = (await listFxPairs()).items;
      setPairs(next);
      setPairId((current) => (next.some((p) => p.instrument_id === current) ? current : next[0]?.instrument_id ?? ""));
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void loadPairs();
    getFxMarket().then(setMarket).catch(() => setMarketFailed(true));
  }, [loadPairs]);

  const loadCandles = useCallback(async () => {
    if (pairId === "") return;
    setRows(null);
    setChartError("");
    try {
      setRows(await listFxCandles(pairId, timeframe));
      // The first request creates the pair's history, so its data source may have changed.
      const next = (await listFxPairs()).items;
      setPairs(next);
    } catch (err) {
      setChartError(errorText(err));
    }
  }, [pairId, timeframe]);

  useEffect(() => {
    void loadCandles();
  }, [loadCandles]);

  async function createPairs() {
    setBusy(true);
    try {
      await seedFxPairs();
      await loadPairs();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const replay = useFxReplay(pairId, timeframe);
  const pair = pairs?.find((p) => p.instrument_id === pairId) ?? null;
  // In replay only the replay rows are drawn and quoted, so bid and ask follow the cursor bar.
  const shown = replay.active ? replay.rows : rows;
  const bars = useMemo(() => toFxBars(shown ?? []), [shown]);
  const quote = useMemo(() => (pair && shown ? lastQuote(shown, pair.pip_size) : null), [pair, shown]);
  const cursor = replay.active ? cursorSeconds(replay.rows) : null;
  const status = fxMarketText(market, marketFailed);
  const precision = pair?.quote_precision ?? 5;
  const loading = rows === null && chartError === "" && pairId !== "";

  return (
    <div className={headless ? "fx-sample" : "fx-page"}>
      {!headless && <FxHeader title="Forex pairs and chart" text="Mid-price candles with the latest bid and ask. Choose UTC or IST for the time axis." />}
      <div className="fx-status"><StatusPill tone={status.tone}>{status.text}</StatusPill>{market && <span className="ui-field-hint">{market.hours}</span>}</div>

      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void loadPairs() }} />}
      {pairs !== null && pairs.length === 0 && (
        <Banner tone="info" text="No Forex pairs exist yet. The owner can create the default pairs." />
      )}
      {pairs !== null && pairs.length === 0 && (
        <div className="connections-actions">
          <Button variant="primary" onClick={() => void createPairs()} disabled={gate.disabled} busy={busy} title={gate.hint ?? undefined}>Create default pairs</Button>
          {gate.hint !== null && <span className="ui-field-hint">{gate.hint}</span>}
        </div>
      )}

      {pairs !== null && pairs.length > 0 && (
        <>
          <div className="fx-form">
            <PairSelect pairs={pairs} value={pairId} onChange={setPairId} />
            <SelectField label="Timeframe" value={timeframe} onValueChange={(v) => setTimeframe(v as Timeframe)} options={TIMEFRAMES.map((t) => ({ value: t }))} />
          </div>

          {pair && isSynthetic(pair.data_source) && (
            <Banner tone="warn" text="SYNTHETIC prices: generated for testing, not real market prices. Load CSV history for real data." />
          )}
          {chartError !== "" && <Banner tone="danger" text={chartError} action={{ label: "Retry", onClick: () => void loadCandles() }} />}

          <div className="ui-kpi-grid">
            <KpiCard label="Bid" loading={loading} value={formatPrice(quote?.bid ?? null, precision)} context="You sell at this price" />
            <KpiCard label="Ask" loading={loading} value={formatPrice(quote?.ask ?? null, precision)} context="You buy at this price" />
            <KpiCard label="Spread" loading={loading} value={quote ? `${quote.spreadPips} pips` : "--"} context={replay.active ? "Ask minus bid on the cursor bar" : "Ask minus bid on the latest bar"} />
            <KpiCard label="Data" loading={loading} value={pair ? sourceLabel(pair.data_source) : "--"} context={pair ? `1 pip = ${pair.pip_size}` : ""} />
          </div>

          <section className="fx-chart-card" aria-label="Chart">
            <div className="fx-chart-tools">
              <div className="fx-zone" role="group" aria-label="Chart time zone">
                {(["UTC", "IST"] as const).map((z) => (
                  <Button key={z} variant={zone === z ? "primary" : "secondary"} aria-pressed={zone === z} onClick={() => setZone(z)}>{z}</Button>
                ))}
              </div>
              <ReplayBar
                active={replay.active}
                busy={replay.busy}
                playing={replay.playing}
                speed={replay.speed}
                onSpeed={replay.setSpeed}
                cursorLabel={cursor === null ? null : `${formatChartTime(cursor, zone)} ${zone}`}
                onStart={(date) => void replay.start(date)}
                onStep={(direction) => (direction < 0 ? replay.back() : void replay.forward())}
                onTogglePlay={replay.togglePlay}
                onExit={replay.exit}
                dateLabel="Replay start date (UTC)"
              />
            </div>
            {replay.active && <Banner tone="warn" text="Replay · bars after the cursor are hidden. Bid and ask are the cursor bar's." />}
            {replay.message !== "" && <p className="ui-field-hint" role="status">{replay.message}</p>}
            {loading && <p className="ui-field-hint" role="status">Loading bars. The first load of a pair builds its history and can take a few seconds.</p>}
            {shown !== null && bars.length === 0 && <p className="ui-field-hint">No bars for this pair and timeframe.</p>}
            <FxChart bars={bars} bid={quote ? Number(quote.bid) : null} ask={quote ? Number(quote.ask) : null} precision={precision}
              label={pair ? `${pair.symbol} ${timeframe} mid-price chart` : "Forex chart"} zone={zone} />
            <p className="ui-field-hint fx-axis-note">{ZONE_NOTE[zone]}</p>
          </section>

          <section className="rates-block">
            <h3>Pairs</h3>
            <DataTable label="Forex pairs" dense rows={pairs} rowKey={(p) => p.instrument_id} columns={[
              { key: "symbol", label: "Pair", render: (p: FxPair) => <Button variant="ghost" onClick={() => setPairId(p.instrument_id)} aria-pressed={p.instrument_id === pairId}>{p.symbol}</Button> },
              { key: "name", label: "Name", render: (p) => p.name },
              { key: "pip", label: "Pip", numeric: true, render: (p) => p.pip_size },
              { key: "lot", label: "1 lot", numeric: true, render: (p) => `${p.contract_size.toLocaleString("en-US")} ${p.base_currency}` },
              { key: "spread", label: "Typical spread", numeric: true, render: (p) => `${p.typical_spread_pips} pips` },
              { key: "source", label: "Data", render: (p) => <Badge variant={isSynthetic(p.data_source) ? "synthetic" : p.data_source === "" ? "status" : "real"}>{sourceLabel(p.data_source)}</Badge> },
            ]} />
          </section>
        </>
      )}
      {pairs === null && error === "" && <p className="ui-field-hint" role="status">Loading pairs...</p>}
    </div>
  );
}
