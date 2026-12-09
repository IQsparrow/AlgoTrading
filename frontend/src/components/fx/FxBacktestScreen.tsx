import { useEffect, useMemo, useState, type FormEvent } from "react";
import { createFxBacktest, getFxReport, listFxPairs, type FxPair, type FxReport, type FxReportTrade, type FxRun } from "../../api/fx";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategySummary, StrategyVersion } from "../../api/types";
import { equitySeries } from "../../lib/backtest";
import { errorText } from "../../lib/connections";
import { backtestOnlyText } from "../../lib/legs";
import { exitReasonLabel, formatPercent } from "../../lib/format";
import { EMPTY_COSTS, costProblems, formatPrice, fxCostRows, isSynthetic, money, runOptions, runProblems, utcRange, type CostForm, type Problems, type RunForm } from "../../lib/fx";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { KpiCard } from "../ui/KpiCard";
import { Delta } from "../ui/Money";
import { SelectField } from "../ui/SelectField";
import { HelpTip } from "../ui/HelpTip";
import { InlineNote } from "../ui/InlineNote";
import { FxCostInputs } from "./FxCostInputs";
import { FxHeader, PairSelect } from "./FxHeader";
import { SourceSwitch } from "./FxBrokerSource";
import { useBrokerConnections, useFxSource } from "./useBrokerSource";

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

/** Forex backtest: broker symbols cannot be backtested yet (see the notice), so the built-in pairs stay as an offline sample. */
export function FxBacktestScreen() {
  const { connections } = useBrokerConnections();
  const { source, setSource, connectionId, setConnectionId } = useFxSource(connections);
  if (connections === null) return <p className="ui-field-hint" role="status">Loading...</p>;
  if (connections.length === 0) return <SampleBacktest />;
  return (
    <div className="fx-page">
      <FxHeader title="Forex backtest" text="Run a saved strategy version on a pair." />
      <SourceSwitch connections={connections} source={source} onSource={setSource} connectionId={connectionId} onConnection={setConnectionId} />
      {source === "broker" ? <BrokerBacktestNotice /> : <SampleBacktest headless />}
    </div>
  );
}

/** What is missing, so the work can be planned (docs/29 section 11). Nothing here runs a backtest. */
function BrokerBacktestNotice() {
  return (
    <section className="fx-card" aria-label="Broker backtest status">
      <InlineNote text="Backtests on broker symbols are not available yet. Charts, indicators and replay already use the stored broker bars."
        help={(
          <HelpTip label="What is missing">
            <span className="ui-help-para">The Forex backtest engine works on the seven built-in pairs. To run it on a broker symbol it needs:</span>
            <span className="ui-help-para">A pair record for each broker symbol, filled from its stored settings (digits, point, contract size, lot limits).</span>
            <span className="ui-help-para">Profit and swap handled by the symbol's own calculation mode, instead of the built-in pair rules.</span>
            <span className="ui-help-para">Conversion rates to the account currency taken from stored broker bars, not from the built-in sample rates.</span>
          </HelpTip>
        )} />
      <p className="ui-field-hint">Choose "Offline sample" above to backtest the built-in pairs meanwhile.</p>
    </section>
  );
}

/** Forex backtest (B-24): run a saved strategy version on a pair and read the result. */
function SampleBacktest({ headless = false }: { headless?: boolean }) {
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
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
        setStrategies(list);
        setForm((f) => ({ ...f, pairId: pairBody.items[0]?.instrument_id ?? "" }));
        setStrategyId(list[0]?.id ?? "");
      })
      .catch((err) => setLoadError(errorText(err)));
  }, []);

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
        setForm((f) => ({ ...f, versionId: newestFirst[0]?.id ?? "" }));
      })
      .catch((err) => active && setLoadError(errorText(err)));
    return () => {
      active = false;
    };
  }, [strategyId]);

  const set = (key: keyof RunForm) => (value: string) => setForm((f) => ({ ...f, [key]: key === "currency" ? value.toUpperCase() : value }));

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
        initial_capital: form.capital.trim(), fx: runOptions(form, costs),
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
  const precision = pairs?.find((p) => p.instrument_id === run?.instrument_id)?.quote_precision ?? 5;
  const metric = (key: string) => run?.metrics[key] ?? null;
  const ratio = (key: string) => (metric(key) === null ? "--" : formatPercent(String(metric(key))));

  return (
    <div className={headless ? "fx-sample" : "fx-page"}>
      {!headless && <FxHeader title="Forex backtest" text="Run a saved strategy version on a pair. A buy fills at the ask and a sell at the bid." />}
      {loadError !== "" && <Banner tone="danger" text={loadError} />}
      {pairs === null && loadError === "" && <p className="ui-field-hint" role="status">Loading...</p>}
      {strategies !== null && strategies.length === 0 && <Banner tone="info" text="No strategies yet. Save one under Build → Strategies first." />}
      {pairs !== null && pairs.length === 0 && <Banner tone="info" text="No Forex pairs exist yet. Create them from Forex → Pairs and chart." />}

      {pairs !== null && pairs.length > 0 && strategies !== null && strategies.length > 0 && (
        <form className="fx-card fx-form" onSubmit={(e) => void submit(e)} noValidate aria-label="Backtest settings">
          <SelectField label="Strategy" value={strategyId} onValueChange={setStrategyId} options={strategies.map((s) => ({ value: s.id, label: s.name }))} />
          <SelectField label="Version" value={form.versionId} onValueChange={set("versionId")} error={problems.versionId}
            options={versions.length === 0 ? [{ value: "", label: "No saved version" }] : versions.map((v) => ({ value: v.id, label: `v${v.version_int} · ${v.dsl_json.context.timeframe}` }))} />
          <PairSelect pairs={pairs} value={form.pairId} onChange={set("pairId")} error={problems.pairId} />
          <FormField label="From (UTC date)" type="date" value={form.fromDate} onValueChange={set("fromDate")} error={problems.fromDate} />
          <FormField label="To (UTC date)" type="date" value={form.toDate} onValueChange={set("toDate")} error={problems.toDate} />
          <FormField label="Starting capital" value={form.capital} onValueChange={set("capital")} inputMode="decimal" error={problems.capital} />
          <FormField label="Account currency" value={form.currency} onValueChange={set("currency")} maxLength={3} hint="All results are shown in this currency" error={problems.currency} />
          <FormField label="Leverage" value={form.leverage} onValueChange={set("leverage")} inputMode="decimal" hint="1 to 500. The margin must fit the equity." error={problems.leverage} />
          <FormField label="Largest size (lots)" value={form.maxLots} onValueChange={set("maxLots")} inputMode="decimal" hint="Optional cap" error={problems.maxLots} />
          <label className="rates-check fx-check">
            <input type="checkbox" checked={form.flatten} onChange={(e) => setForm((f) => ({ ...f, flatten: e.target.checked }))} /> Close positions before the weekend
          </label>
          <FxCostInputs value={costs} onChange={setCosts} problems={problems} />
          <p className="ui-field-hint fx-wide">On a pair, a fixed quantity in the strategy means lots, percent of capital means position value against equity, and risk per trade means the share of equity lost at the stop.</p>
          <div className="fx-actions"><Button type="submit" variant="primary" busy={busy} busyLabel="Running...">Run backtest</Button></div>
        </form>
      )}

      {runError !== "" && <Banner tone="danger" text={runError} />}

      {run && (
        <section className="fx-result" role="region" aria-label="Backtest result">
          <h3>Result · {text(run.config.symbol)} · {run.timeframe} <Badge variant="synthetic">GLOBAL-SIM</Badge></h3>
          {isSynthetic(text(run.data_snapshot.data_source)) && <Banner tone="warn" text="SYNTHETIC prices: this result tests the rules, not a real market." />}
          {report?.stopped_out && <Banner tone="danger" text="The account was stopped out: equity fell below the margin level and the test took no more entries." />}
          <div className="ui-kpi-grid">
            <KpiCard label="Net profit" value={<Delta value={text(metric("net_pnl")) || "0"} />} context={`In ${currency}, after commission and swap`} />
            <KpiCard label="Final equity" value={money(metric("final_equity"), currency)} context={`Started with ${money(metric("initial_capital"), currency)}`} />
            <KpiCard label="Trades" value={text(metric("number_of_trades")) || "0"} context={`Win rate ${ratio("win_rate")}`} />
            <KpiCard label="Largest drawdown" value={ratio("max_drawdown")} context={`Leverage ${text(run.config.leverage)}`} />
          </div>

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
