import { useEffect, useMemo, useState, type FormEvent } from "react";
import { createFxBacktest, getFxReport, listFxPairs, type FxPair, type FxReport, type FxReportTrade, type FxRun } from "../../api/fx";
import { listMt5Series, type Mt5Connection, type Mt5SeriesItem } from "../../api/mt5";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategySummary, StrategyVersion } from "../../api/types";
import { equitySeries } from "../../lib/backtest";
import { errorText } from "../../lib/connections";
import { backtestOnlyText } from "../../lib/legs";
import { exitReasonLabel, formatPercent } from "../../lib/format";
import { BRIDGE_TIMEFRAME, EMPTY_COSTS, accountLeverage, costProblems, formatPrice, fxCostRows, isSynthetic, money, pairLabel, runOptions, runProblems, utcRange, type CostForm, type Problems, type RunForm } from "../../lib/fx";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { EmptyState } from "../ui/EmptyState";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { KpiCard } from "../ui/KpiCard";
import { Delta } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { InlineNote } from "../ui/InlineNote";
import { FxCostInputs } from "./FxCostInputs";
import { FxHeader, PairSelect } from "./FxHeader";
import { useBrokerConnections } from "./useBrokerSource";
import { useSelectedConnection } from "../../lib/mt5Selected";
import { forSide } from "../../lib/strategyMarket";

const text = (value: unknown): string => (typeof value === "string" || typeof value === "number" ? String(value) : "");
const dateOnly = (iso: string) => iso.slice(0, 16).replace("T", " ");

/** Equity over time as a simple line. Values are numbers for drawing only. */
function EquityLine({ curve }: { curve: { ts: string; equity: string }[] }) {
  const points = useMemo(() => equitySeries(curve), [curve]);
  if (points.length < 2) return <p className="ui-field-hint">Not enough points to draw the equity line.</p>;
  const values = points.map((p) => p.value);
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const first = points[0].time;
  const width = points[points.length - 1].time - first || 1;
  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${(((p.time - first) / width) * 1000).toFixed(1)} ${(200 - ((p.value - low) / span) * 200).toFixed(1)}`).join(" ");
  return (
    <svg className="fx-equity" viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label="Equity over the test">
      <path d={path} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** The version "Backtest this version" was clicked on. */
type Target = { strategyId: string; versionId: string };

/** Forex backtest: the connection's broker symbols that have stored bars come first, then the offline sample pairs (docs/29 section 11.4). */
export function FxBacktestScreen({ userId = null, target = null, onOpenStrategies }: { userId?: string | null; target?: Target | null; onOpenStrategies?: () => void }) {
  const { connections } = useBrokerConnections();
  if (connections === null) return <p className="ui-field-hint" role="status">Loading...</p>;
  return <ForexBacktest connections={connections} userId={userId} target={target} onOpenStrategies={onOpenStrategies} />;
}

const SAMPLE_START = { currency: "USD", leverage: "30" };

/** Forex backtest (B-24, W-6): run a saved strategy version on a broker symbol with stored bars or on a sample pair, and read the result. */
function ForexBacktest({ connections, userId, target, onOpenStrategies }: { connections: Mt5Connection[]; userId: string | null; target: Target | null; onOpenStrategies?: () => void }) {
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
  const [picked, setConnectionId] = useSelectedConnection(userId);
  const connectionId = connections.some((c) => c.id === picked) ? picked : connections[0]?.id ?? "";
  const [series, setSeries] = useState<Mt5SeriesItem[] | null>(connections.length === 0 ? [] : null);
  const [seriesError, setSeriesError] = useState("");
  const [strategies, setStrategies] = useState<StrategySummary[] | null>(null);
  const [strategyId, setStrategyId] = useState("");
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [form, setForm] = useState<RunForm>({ versionId: "", pairId: "", fromDate: "", toDate: "", capital: "10000", currency: "USD", leverage: "30", maxLots: "", flatten: false });
  const [costs, setCosts] = useState<CostForm>(EMPTY_COSTS);
  const [problems, setProblems] = useState<Problems>({});
  const [loadError, setLoadError] = useState("");
  const [runError, setRunError] = useState("");
  const [busy, setBusy] = useState(false);
  const [run, setRun] = useState<FxRun | null>(null);
  const [report, setReport] = useState<FxReport | null>(null);

  useEffect(() => {
    Promise.all([listFxPairs(), listStrategies()])
      .then(([pairBody, list]) => {
        setPairs(pairBody.items);
        setStrategies(forSide(list, "forex", target?.strategyId));
        setStrategyId((list.find((s) => s.id === target?.strategyId) ?? forSide(list, "forex")[0])?.id ?? "");
      })
      .catch((err) => setLoadError(errorText(err)));
  }, [target]);

  // The connection's symbols that have stored bars. Reloaded when another connection is chosen.
  useEffect(() => {
    if (connectionId === "") return;
    let active = true;
    setSeries(null);
    setSeriesError("");
    listMt5Series(connectionId)
      .then((body) => active && setSeries(body.items))
      .catch((err) => {
        if (!active) return;
        setSeries([]);
        setSeriesError(errorText(err));
      });
    return () => {
      active = false;
    };
  }, [connectionId]);

  // Start on the first broker symbol, else the first sample pair; keep the choice while it is still on the list.
  useEffect(() => {
    if (pairs === null || series === null) return;
    setForm((f) => {
      const known = series.some((s) => s.instrument_id === f.pairId) || pairs.some((p) => p.instrument_id === f.pairId);
      return known ? f : { ...f, pairId: series[0]?.instrument_id ?? pairs[0]?.instrument_id ?? "" };
    });
  }, [pairs, series]);

  useEffect(() => {
    if (strategyId === "") {
      setVersions([]);
      return;
    }
    let active = true;
    listVersions(strategyId)
      .then((list) => {
        if (!active) return;
        const newestFirst = [...list].sort((a, b) => b.version_int - a.version_int);
        setVersions(newestFirst);
        setForm((f) => ({ ...f, versionId: (newestFirst.find((v) => v.id === target?.versionId) ?? newestFirst[0])?.id ?? "" }));
      })
      .catch((err) => active && setLoadError(errorText(err)));
    return () => {
      active = false;
    };
  }, [strategyId, target]);

  const set = (key: keyof RunForm) => (value: string) => setForm((f) => ({ ...f, [key]: key === "currency" ? value.toUpperCase() : value }));

  const chosen = (series ?? []).find((s) => s.instrument_id === form.pairId) ?? null;
  const isBroker = chosen !== null;
  const connection = connections.find((c) => c.id === connectionId) ?? null;
  const account = connection?.account ?? null;
  const startingPoint = isBroker && account ? { currency: account.currency, leverage: accountLeverage(account.leverage) } : SAMPLE_START;

  // Currency and leverage start as the connection's account for a broker symbol, and as the sample's defaults otherwise.
  const startKey = `${isBroker ? connectionId : "sample"}`;
  const [lastStart, setLastStart] = useState("sample");
  useEffect(() => {
    if (startKey === lastStart) return;
    setLastStart(startKey);
    setForm((f) => ({ ...f, currency: startingPoint.currency, leverage: startingPoint.leverage }));
  }, [startKey, lastStart, startingPoint.currency, startingPoint.leverage]);

  const version = versions.find((v) => v.id === form.versionId);
  const timeframe = version?.dsl_json.context.timeframe ?? "";
  const needed = BRIDGE_TIMEFRAME[timeframe] ?? timeframe;
  const noBars = chosen !== null && timeframe !== "" && !chosen.timeframes.some((t) => t.timeframe === needed);
  const blocked = noBars || (chosen?.refusal ?? null) !== null;
  const heldText = chosen?.timeframes.map((t) => `${t.timeframe}: ${t.bars} bars`).join(" · ") ?? "";
  const pickerOptions = connections.length === 0 || pairs === null ? [] : [
    { value: "__broker", label: "Broker symbols with stored bars", disabled: true },
    ...(series ?? []).map((s) => ({ value: s.instrument_id, label: `${s.symbol} · ${s.timeframes.map((t) => t.timeframe).join(", ")}` })),
    ...((series ?? []).length === 0 ? [{ value: "__none", label: "None yet: load history from Forex > Markets", disabled: true }] : []),
    { value: "__sample", label: "Offline sample (synthetic prices)", disabled: true },
    ...pairs.map((p) => ({ value: p.instrument_id, label: `${pairLabel(p)} · offline sample` })),
  ];

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = { ...runProblems(form), ...costProblems(costs) };
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    setBusy(true);
    setRunError("");
    try {
      const next = await createFxBacktest({
        strategy_version_id: form.versionId, instrument_id: form.pairId, ...utcRange(form.fromDate, form.toDate),
        initial_capital: form.capital.trim(), fx: runOptions(form, costs, isBroker),
      });
      setRun(next);
      setReport(null);
      setReport(await getFxReport(next.id));
    } catch (err) {
      setRunError(backtestOnlyText(err) ?? errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const currency = run ? text(run.config.account_currency) || "USD" : "USD";
  const brokerRun = run !== null && text(run.config.source) === "fx_mt5";
  const settings = (run?.data_snapshot.symbol_settings ?? null) as { digits?: number } | null;
  const precision = brokerRun ? (settings?.digits ?? 5) : (pairs?.find((p) => p.instrument_id === run?.instrument_id)?.quote_precision ?? 5);
  const converted = brokerRun ? ((run?.data_snapshot.conversion_symbols ?? []) as { symbol: string }[]).map((c) => c.symbol) : [];
  const metric = (key: string) => run?.metrics[key] ?? null;
  const ratio = (key: string) => (metric(key) === null ? "--" : formatPercent(String(metric(key))));

  return (
    <div className="fx-page">
      <FxHeader
        title="Forex backtest"
        simulated={!isBroker}
        text={isBroker ? "Run a saved strategy version on stored broker bars. A buy fills at the ask and a sell at the bid." : "Run a saved strategy version on a pair. A buy fills at the ask and a sell at the bid."}
      />
      {loadError !== "" && <Banner tone="danger" text={loadError} />}
      {seriesError !== "" && <Banner tone="danger" text={seriesError} />}
      {(pairs === null || series === null) && loadError === "" && <p className="ui-field-hint" role="status">Loading...</p>}
      {strategies !== null && strategies.length === 0 && <EmptyState message="No Forex strategies yet. A backtest runs a saved strategy version, so build one first."
        action={onOpenStrategies ? { label: "Build a strategy", onClick: onOpenStrategies } : undefined} />}
      {pairs !== null && series !== null && pairs.length === 0 && series.length === 0 && <Banner tone="info" text="No Forex pairs exist yet. Create them from Forex → Pairs and chart." />}

      {pairs !== null && series !== null && (pairs.length > 0 || series.length > 0) && strategies !== null && strategies.length > 0 && (
        <form className="fx-card fx-form" onSubmit={(e) => void submit(e)} noValidate aria-label="Backtest settings">
          <SelectField label="Strategy" value={strategyId} onValueChange={setStrategyId} options={strategies.map((s) => ({ value: s.id, label: s.name }))} />
          <SelectField label="Version" value={form.versionId} onValueChange={set("versionId")} error={problems.versionId}
            options={versions.length === 0 ? [{ value: "", label: "No saved version" }] : versions.map((v) => ({ value: v.id, label: `v${v.version_int} · ${v.dsl_json.context.timeframe}` }))} />
          {connections.length > 1 && (
            <SelectField label="Connection" value={connectionId} onValueChange={setConnectionId} options={connections.map((c) => ({ value: c.id, label: c.label }))} />
          )}
          {connections.length === 0
            ? <PairSelect pairs={pairs} value={form.pairId} onChange={set("pairId")} error={problems.pairId} />
            : <SelectField label="Symbol" value={form.pairId} onValueChange={set("pairId")} error={problems.pairId} options={pickerOptions}
              hint={isBroker ? heldText : "Offline sample: synthetic prices made for testing, not your broker's symbol"} />}
          <FormField label="From (UTC date)" type="date" value={form.fromDate} onValueChange={set("fromDate")} error={problems.fromDate} />
          <FormField label="To (UTC date)" type="date" value={form.toDate} onValueChange={set("toDate")} error={problems.toDate} />
          <FormField label="Starting capital" value={form.capital} onValueChange={set("capital")} inputMode="decimal" error={problems.capital} />
          <FormField label="Account currency" value={form.currency} onValueChange={set("currency")} maxLength={3} hint={isBroker ? "Starts as the connection's account currency; all results are shown in it" : "All results are shown in this currency"} error={problems.currency} />
          <FormField label="Leverage" value={form.leverage} onValueChange={set("leverage")} inputMode="decimal" hint={isBroker ? "Starts as the account's leverage (at most 500 here). The margin must fit the equity." : "1 to 500. The margin must fit the equity."} error={problems.leverage} />
          <FormField label="Largest size (lots)" value={form.maxLots} onValueChange={set("maxLots")} inputMode="decimal" hint="Optional cap" error={problems.maxLots} />
          <label className="rates-check fx-check">
            <input type="checkbox" checked={form.flatten} onChange={(e) => setForm((f) => ({ ...f, flatten: e.target.checked }))} /> Close positions before the weekend
          </label>
          <FxCostInputs value={costs} onChange={setCosts} problems={problems} broker={isBroker} />
          {noBars && <InlineNote tone="warn" text={`${chosen?.symbol} has no stored ${needed} bars. Load ${needed} history from Forex > Markets, then run again.`} />}
          {chosen?.refusal && <InlineNote tone="warn" text={`${chosen.symbol} cannot be backtested: ${chosen.refusal}.`} />}
          <p className="ui-field-hint fx-wide">On a pair, a fixed quantity in the strategy means lots, percent of capital means position value against equity, and risk per trade means the share of equity lost at the stop.</p>
          <div className="fx-actions"><Button type="submit" variant="primary" busy={busy} busyLabel="Running..." disabled={blocked}>Run backtest</Button></div>
        </form>
      )}

      {runError !== "" && <Banner tone="danger" text={runError} />}

      {run && (
        <section className="fx-result" role="region" aria-label="Backtest result">
          <h3>Result · {text(run.config.symbol)} · {run.timeframe} {brokerRun ? <Badge variant="real" title="Stored bars from your broker's MT5 terminal">MT5 BROKER DATA</Badge> : <Badge variant="synthetic">GLOBAL-SIM</Badge>}</h3>
          {isSynthetic(text(run.data_snapshot.data_source)) && <Banner tone="warn" text="SYNTHETIC prices: this result tests the rules, not a real market." />}
          {report?.stopped_out && <Banner tone="danger" text="The account was stopped out: equity fell below the margin level and the test took no more entries." />}
          <div className="ui-kpi-grid">
            <KpiCard label="Net profit" value={<Delta value={text(metric("net_pnl")) || "0"} />} context={`In ${currency}, after commission and swap`} />
            <KpiCard label="Final equity" value={money(metric("final_equity"), currency)} context={`Started with ${money(metric("initial_capital"), currency)}`} />
            <KpiCard label="Trades" value={text(metric("number_of_trades")) || "0"} context={`Win rate ${ratio("win_rate")}`} />
            <KpiCard label="Largest drawdown" value={ratio("max_drawdown")} context={`Leverage ${text(run.config.leverage)}`} />
            {brokerRun && <KpiCard label="Spread cost" value={money(run.costs_itemized.spread, currency)} context="Paid inside the fill prices" />}
            {brokerRun && <KpiCard label="Swap" value={money(run.costs_itemized.swap, currency)} context="Charged on top; negative is a credit" />}
          </div>
          {brokerRun && (
            <p className="ui-field-hint">
              Worked out by the symbol's own rules: calculation mode {text(run.config.calc_mode)}, swap mode {text(run.config.swap_mode)}. Fills at the stored bar spread.
              {" "}Swap is per night held, three on Wednesday's rollover.{converted.length > 0 ? ` Converted to ${currency} with ${converted.join(", ")}.` : ` Profit is already in ${currency}.`}
            </p>
          )}

          <div className="rates-block">
            <h3>Costs in {currency}</h3>
            <DataTable label="Forex costs" dense rows={fxCostRows(run.costs_itemized)} rowKey={(r) => r.key} columns={[
              { key: "label", label: "Cost", render: (r) => r.label },
              { key: "value", label: currency, numeric: true, render: (r) => money(r.value, currency) },
              { key: "note", label: "Note", render: (r) => r.note },
            ]} />
          </div>

          <div className="rates-block">
            <h3>Equity</h3>
            {report === null ? <p className="ui-field-hint" role="status">Loading the report...</p> : <EquityLine curve={report.equity_curve} />}
          </div>

          <div className="rates-block">
            <h3>Trades</h3>
            <DataTable label="Forex trades" dense stickyFirst rows={report?.trades ?? []} rowKey={(t) => String(t.seq)} loading={report === null}
              emptyMessage="No trades in this test." columns={[
                { key: "seq", label: "#", render: (t: FxReportTrade) => t.seq },
                { key: "side", label: "Side", render: (t) => (t.side === "BUY" ? "Long" : "Short") },
                { key: "lots", label: "Lots", numeric: true, render: (t) => t.lots },
                { key: "entry", label: "Entry (UTC)", render: (t) => dateOnly(t.entry_ts) },
                { key: "entryPrice", optional: true, label: "Entry price", numeric: true, render: (t) => formatPrice(t.entry_price, precision) },
                { key: "exit", label: "Exit (UTC)", render: (t) => dateOnly(t.exit_ts) },
                { key: "exitPrice", optional: true, label: "Exit price", numeric: true, render: (t) => formatPrice(t.exit_price, precision) },
                { key: "pips", optional: true, label: "Pips", numeric: true, render: (t) => t.pips },
                { key: "gross", optional: true, label: "Gross", numeric: true, render: (t) => <Delta value={t.gross_pnl} /> },
                { key: "costs", optional: true, label: "Charged", numeric: true, render: (t) => money(t.costs, currency) },
                { key: "net", label: "Net", numeric: true, render: (t) => <Delta value={t.net_pnl} /> },
                { key: "nights", optional: true, label: "Nights", numeric: true, render: (t) => t.fx_costs.nights },
                { key: "reason", optional: true, label: "Exit reason", render: (t) => exitReasonLabel(t.exit_reason) },
              ]} />
          </div>

          {report !== null && report.skipped.length > 0 && (
            <div className="rates-block">
              <h3>Entries not taken ({report.skipped.length})</h3>
              <DataTable label="Skipped entries" dense rows={report.skipped.slice(0, 50)} rowKey={(s) => `${s.ts}-${s.reason}`} columns={[
                { key: "ts", label: "Time (UTC)", render: (s) => dateOnly(s.ts) },
                { key: "reason", label: "Reason", render: (s) => s.reason },
              ]} />
              {report.skipped.length > 50 && <p className="ui-field-hint">Showing the first 50.</p>}
            </div>
          )}
          <p className="ui-field-hint mono">Result id {run.result_sha256.slice(0, 16)} · cost model {text(run.cost_model.model_id)} {text(run.cost_model.model_hash)}</p>
        </section>
      )}
    </div>
  );
}
