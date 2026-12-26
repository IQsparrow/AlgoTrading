import { useEffect, useRef, useState } from "react";
import { createChart, type UTCTimestamp } from "lightweight-charts";
import { apiRequest, errorMessage } from "../api/client";
import { createBacktest, getBacktestReport, getBacktestTrades } from "../api/backtests";
import type { BacktestRequest } from "../api/backtests";
import type { BacktestReport, BacktestRun, BacktestTrade, Instrument, StrategyVersion } from "../api/types";
import { formatIst, isIntraday } from "../lib/candles";
import {
  costModelFor,
  costRows,
  epochSeconds,
  equitySeries,
  exitsByReason,
  istRange,
  ivNote,
  rateBadges,
  resultMatch,
  tradesOptions,
} from "../lib/backtest";
import type { ResultMatch } from "../lib/backtest";
import { dataSourceLabel } from "../lib/chain";
import { premiumBadge } from "../lib/sweep";
import { featureSkips, positionsSummary, skipReasons } from "../lib/positions";
import { PositionsTable } from "./PositionsTable";
import { BreakoutDaysTable } from "./BreakoutDaysTable";
import { exitReasonLabel, formatPercent } from "../lib/format";
import { instrumentsUrl } from "../lib/market";
import { removeChart } from "../lib/chartLifecycle";
import { cssColor } from "../lib/theme";
import { InstrumentPicker } from "./InstrumentPicker";
import { Badge } from "./ui/Badge";
import { ExplainPanel } from "./ExplainPanel";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { KpiCard } from "./ui/KpiCard";
import { Delta, Money } from "./ui/Money";
import { SelectField } from "./ui/SelectField";

const DEFAULT_SYMBOL = "NIFTY 50";
const DEFAULT_CAPITAL = "100000";
const DEFAULT_SLIPPAGE_BPS = "5";

interface Result {
  request: BacktestRequest;
  run: BacktestRun;
  report: BacktestReport;
  trades: BacktestTrade[];
  instrument: Instrument | null;
}

interface Props {
  versions: StrategyVersion[];
  /** The version to select first, for example the one just opened in Strategies. */
  initialVersionId?: string;
  onDeploy?: () => void;
  onOpenAiSettings?: () => void;
}

function latestVersion(versions: StrategyVersion[]): StrategyVersion | null {
  return versions.reduce<StrategyVersion | null>(
    (best, v) => (best === null || v.version_int > best.version_int ? v : best),
    null,
  );
}

function metric(run: BacktestRun, key: string): string | null {
  const value = run.metrics[key];
  return value === null || value === undefined || value === "" ? null : String(value);
}

/** "n/a" when the run does not define the figure (for example no losing trades). */
function orNa(value: string | null, render: (v: string) => React.ReactNode): React.ReactNode {
  return value === null ? <span className="ui-number">n/a</span> : render(value);
}

export const BACKTEST_DATES_KEY = "ragent.backtest.dates";

/** The dates typed last in this browser tab. The form is rebuilt when the strategy changes; the dates must survive that. */
function savedDates(): { from: string; to: string } {
  try {
    const value: unknown = JSON.parse(window.sessionStorage.getItem(BACKTEST_DATES_KEY) ?? "null");
    const dates = (value ?? {}) as { from?: unknown; to?: unknown };
    return { from: typeof dates.from === "string" ? dates.from : "", to: typeof dates.to === "string" ? dates.to : "" };
  } catch {
    return { from: "", to: "" };
  }
}

/** Backtest runner and report: KPIs, equity curve, itemized costs, exits by reason and trades. */
export function BacktestPanel({ versions, initialVersionId = "", onDeploy, onOpenAiSettings }: Props) {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [contractMode, setContractMode] = useState("specific");
  const [lots, setLots] = useState("");
  const [versionId, setVersionId] = useState(initialVersionId);
  const [fromDate, setFromDate] = useState(() => savedDates().from);
  const [toDate, setToDate] = useState(() => savedDates().to);
  const [capital, setCapital] = useState(DEFAULT_CAPITAL);
  const [slippage, setSlippage] = useState(DEFAULT_SLIPPAGE_BPS);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [match, setMatch] = useState<ResultMatch | null>(null);
  const chartHost = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let active = true;
    apiRequest<Instrument[]>(instrumentsUrl(DEFAULT_SYMBOL, "ALL"))
      .then((list) => {
        const pick = list.find((i) => i.symbol === DEFAULT_SYMBOL) ?? list[0];
        if (active && pick) setInstrument(pick);
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    try {
      window.sessionStorage.setItem(BACKTEST_DATES_KEY, JSON.stringify({ from: fromDate, to: toDate }));
    } catch {
      // Storage is off (private mode): the dates then last only until the strategy changes.
    }
  }, [fromDate, toDate]);

  // Keep the current choice while it still exists; otherwise take the newest saved version.
  useEffect(() => {
    if (!versions.some((v) => v.id === versionId)) {
      setVersionId(versions.some((v) => v.id === initialVersionId) ? initialVersionId : (latestVersion(versions)?.id ?? ""));
    }
  }, [versions, versionId, initialVersionId]);

  useEffect(() => {
    const el = chartHost.current;
    if (!el || !result) return;
    const chart = createChart(el, {
      width: el.clientWidth,
      height: 240,
      layout: { background: { color: cssColor("--surface") }, textColor: cssColor("--text-2"), fontSize: 12, fontFamily: "IBM Plex Mono" },
      grid: { vertLines: { color: cssColor("--border") }, horzLines: { color: cssColor("--border") } },
      rightPriceScale: { borderColor: cssColor("--border") },
      timeScale: { borderColor: cssColor("--border"), timeVisible: true },
    });
    const series = chart.addLineSeries({ color: cssColor("--accent"), lineWidth: 2 });
    series.setData(equitySeries(result.report.equity_curve).map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    chart.timeScale().fitContent();
    const observer = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }));
    observer.observe(el);
    return () => {
      observer.disconnect();
      removeChart(chart);
    };
  }, [result]);

  const buildRequest = (): BacktestRequest | string => {
    if (!versionId) return "Save a strategy version first.";
    if (!instrument) return "Select an instrument.";
    const range = istRange(fromDate, toDate);
    if (!range.ok) return range.error;
    const hasOption = tradesOptions(versions.find((v) => v.id === versionId)?.dsl_json);
    const parsedLots = lots.trim();
    if (parsedLots && !/^[1-9]\d*$/.test(parsedLots)) return "Lots must be a positive whole number.";
    return {
      strategy_version_id: versionId,
      instrument_id: instrument.id,
      from_ts: range.from_ts,
      to_ts: range.to_ts,
      initial_capital: capital.trim(),
      slippage_bps: slippage.trim(),
      cost_model: costModelFor({ contractMode, segment: instrument.segment, hasOption }),
      contract_mode: contractMode,
      ...(parsedLots ? { lots: Number(parsedLots) } : {}),
    };
  };

  const execute = async (request: BacktestRequest, previous: Result | null) => {
    setBusy(true);
    setError("");
    try {
      const run = await createBacktest(request);
      const [report, trades] = await Promise.all([getBacktestReport(run.id), getBacktestTrades(run.id)]);
      setResult({ request, run, report, trades, instrument: instrument?.id === run.instrument_id ? instrument : null });
      setMatch(previous ? resultMatch(previous.run.result_sha256, run.result_sha256) : null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const onRun = () => {
    const request = buildRequest();
    if (typeof request === "string") {
      setError(request);
      return;
    }
    void execute(request, null);
  };

  const run = result?.run;
  const badges = run ? rateBadges(run.cost_model) : null;
  // Where the run's bars came from. The instrument's own tag can say "real" over generated bars.
  const barSource = run?.data_snapshot.bar_source;
  const source = typeof barSource === "string" && barSource ? barSource : result?.instrument?.data_source;
  const intraday = run ? isIntraday(run.timeframe) : false;
  const symbol = result?.instrument?.symbol ?? "Instrument unavailable";
  const premium = premiumBadge(run?.premium_source ?? result?.report.premium_source);
  // The assumed-IV note is about modelled option premiums only, not futures runs on the same cost model.
  const positions = result?.report.positions ?? [];
  const multiLeg = result?.report.multi_leg;
  const skips = result ? featureSkips(result.report.skipped) : [];
  const note = run && premium && !premium.real ? ivNote(run.cost_model.model_id) : null;

  return (
    <div className="bt">
      <section className="bt-inputs" aria-label="Backtest inputs">
        <SelectField label="Strategy version" value={versionId} onValueChange={setVersionId} disabled={versions.length === 0 || busy}
          options={versions.length === 0 ? [{ value: "", label: "Save a version first" }] : versions.map((v) => ({ value: v.id, label: `v${v.version_int}` }))} />
        <InstrumentPicker label="Instrument" selected={instrument} onSelect={setInstrument} disabled={busy} />
        <SelectField label="Contract mode" value={contractMode} onValueChange={setContractMode} disabled={busy}
          options={[{ value: "specific" }, { value: "continuous" }]} />
        <FormField label="Lots" value={lots} onValueChange={setLots} hint="Optional" disabled={busy} />
        <FormField label="From date" type="date" value={fromDate} onValueChange={setFromDate} hint="IST" disabled={busy} />
        <FormField label="To date" type="date" value={toDate} onValueChange={setToDate} hint="IST" disabled={busy} />
        <FormField label="Initial capital" value={capital} onValueChange={setCapital} disabled={busy} />
        <FormField label="Slippage bps" value={slippage} onValueChange={setSlippage} disabled={busy} />
      </section>
      <div className="bt-actions">
        <Button variant="primary" onClick={onRun} busy={busy} busyLabel="Running..." disabled={versionId === "" || instrument === null}>Run backtest</Button>
        {result && <Button onClick={() => void execute(result.request, result)} disabled={busy}>Re-run and compare</Button>}
        {result && <Button onClick={onDeploy} disabled={!onDeploy}>Deploy to paper</Button>}
        {match && (
          <Badge variant={match === "IDENTICAL" ? "reviewed" : "review"}>
            Rerun: {match === "IDENTICAL" ? "identical result hash" : "different result hash"}
          </Badge>
        )}
      </div>

      {error && <Banner tone="danger" text={error} action={result || versionId === "" ? undefined : { label: "Retry", onClick: onRun }} />}
      {busy && <div className="ui-kpi-grid" aria-label="Running backtest">{["Net P&L", "Final equity", "Win rate", "Max drawdown", "Trades", "Costs"].map((l) =>
        <KpiCard key={l} label={l} value="--" context="Running" loading />)}</div>}
      {!result && !busy && <EmptyState message="Pick a version, an instrument and a date range, then run a backtest." />}

      {result && run && badges && !busy && (
        <div className="bt-result">
          <div className="bt-badges" aria-label="Result labels">
            <strong>{symbol}</strong>
            <span className="ui-field-hint">{run.timeframe}</span>
            {source && <Badge variant={dataSourceLabel(source) === "SYNTHETIC" ? "synthetic" : "real"}>{dataSourceLabel(source)}</Badge>}
            {premium && <span title={premium.tooltip}><Badge variant={premium.real ? "real" : "synthetic"}>{premium.text}</Badge></span>}
            <Badge variant="status">Cost model {badges.costModel}</Badge>
            <Badge variant="status">{badges.rateSet}</Badge>
            <Badge variant={badges.status === "REVIEWED" ? "reviewed" : "review"}>{badges.status === "REVIEWED" ? "RATES REVIEWED" : "RATES TO REVIEW"}</Badge>
          </div>
          {premium && <p className="ui-field-hint">{premium.detail}</p>}
          {note && <p className="ui-field-hint">{note}</p>}
          {multiLeg && (
            <div className="bt-multileg" aria-label="Multi-leg notes">
              <p className="ui-field-hint">{multiLeg.margin.note}</p>
              <p className="ui-field-hint">{multiLeg.level_test}</p>
            </div>
          )}

          <div className="ui-kpi-grid">
            <KpiCard label="Net P&L" value={orNa(metric(run, "net_pnl"), (v) => <Delta value={v} />)} context="realized" />
            <KpiCard label="Final equity" value={orNa(metric(run, "final_equity"), (v) => <Money value={v} />)} context="includes open positions at mark" />
            <KpiCard label="Win rate" value={orNa(metric(run, "win_rate"), (v) => <span className="ui-number">{formatPercent(v, 1)}</span>)} context="winning trades" />
            <KpiCard label="Max drawdown" value={orNa(metric(run, "max_drawdown"), (v) => <span className="ui-number">{formatPercent(v, 1)}</span>)} context="peak to trough" />
            <KpiCard label="Trades" value={orNa(metric(run, "number_of_trades"), (v) => <span className="ui-number">{v}</span>)} context={positions.length > 0 ? `${positionsSummary(positions.length, result.trades.length)} · ${result.report.skipped.length} signals skipped` : `${result.report.skipped.length} signals skipped`} />
            <KpiCard label="Costs" value={orNa(metric(run, "total_costs"), (v) => <Money value={v} />)} context="both legs, all trades" />
          </div>

          <section className="bt-card-block" aria-label="Equity curve">
            <h3>Equity curve</h3>
            <div className="bt-chart" ref={chartHost} />
          </section>

          <div className="bt-pair">
            <section className="bt-card-block">
              <h3>Costs (itemized)</h3>
              <DataTable label="Itemized costs" rows={costRows(run.costs_itemized)} rowKey={(r) => r.key} dense emptyMessage="No costs recorded." columns={[
                { key: "item", label: "Charge", render: (r) => r.label },
                { key: "amount", label: "Amount", numeric: true, render: (r) => <Money value={r.value} /> },
              ]} />
            </section>
            <section className="bt-card-block">
              <h3>Exits by reason</h3>
              <DataTable label="Exits by reason" rows={exitsByReason(result.trades)} rowKey={(r) => r.reason} dense emptyMessage="No exits in this range." columns={[
                { key: "reason", label: "Reason", render: (r) => exitReasonLabel(r.reason) },
                { key: "count", label: "Trades", numeric: true, render: (r) => r.count },
                { key: "pnl", label: "Net P&L", numeric: true, render: (r) => <Delta value={r.pnl} /> },
              ]} />
            </section>
          </div>

          {result.trades.length === 0 && result.report.skipped.length > 0 && (
            <section className="bt-card-block" aria-label="Why there are no trades">
              <h3>Why there are no trades</h3>
              <ul>{skipReasons(result.report.skipped).map((k) => <li key={k.reason}>{k.reason} ({k.count} signals)</li>)}</ul>
              <p className="ui-field-hint">For a size or lot reason, raise the initial capital, or set the strategy's quantity to a whole number of lots.</p>
            </section>
          )}

          {skips.length > 0 && (
            <section className="bt-card-block" aria-label="Skipped steps">
              <h3>Skipped</h3>
              <ul>{skips.map((k) => <li key={`${k.ts}:${k.reason}`}>{k.reason}</li>)}</ul>
            </section>
          )}

          {result.report.premium_breakout && <BreakoutDaysTable block={result.report.premium_breakout} />}

          {positions.length > 0 ? (
            <section className="bt-card-block">
              <h3>Positions</h3>
              <p className="ui-field-hint">The metrics above count trade rows; a position with partial exits or legs has several. {positionsSummary(positions.length, result.trades.length)}.</p>
              <PositionsTable positions={positions} trades={result.trades} intraday={intraday} />
            </section>
          ) : (
          <section className="bt-card-block">
            <h3>Trades</h3>
            <DataTable label="Trade list" rows={result.trades} rowKey={(t) => String(t.seq)} stickyFirst emptyMessage="No trades in this range." columns={[
              { key: "seq", label: "#", render: (t) => t.seq },
              { key: "side", label: "Side", render: (t) => t.side },
              { key: "qty", label: "Qty", numeric: true, render: (t) => t.qty },
              { key: "entry", label: "Entry IST", render: (t) => formatIst(epochSeconds(t.entry_ts), intraday) },
              { key: "entryPrice", optional: true, label: "Entry", numeric: true, render: (t) => <Money value={t.entry_price} /> },
              { key: "exit", label: "Exit IST", render: (t) => formatIst(epochSeconds(t.exit_ts), intraday) },
              { key: "exitPrice", optional: true, label: "Exit", numeric: true, render: (t) => <Money value={t.exit_price} /> },
              { key: "reason", optional: true, label: "Reason", render: (t) => exitReasonLabel(t.exit_reason) },
              { key: "gross", optional: true, label: "Gross", numeric: true, render: (t) => <Delta value={t.gross_pnl} /> },
              { key: "costs", optional: true, label: "Costs", numeric: true, render: (t) => <Money value={t.costs} /> },
              { key: "pnl", label: "Net P&L", numeric: true, render: (t) => <Delta value={t.pnl} /> },
              { key: "margin", optional: true, label: "Margin", numeric: true, render: (t) => (t.margin ? <Money value={t.margin} /> : "--") },
            ]} />
          </section>
          )}
          <ExplainPanel key={run.id} runId={run.id} onOpenAiSettings={onOpenAiSettings} />
          <p className="ui-field-hint">Result hash <code>{run.result_sha256}</code></p>
        </div>
      )}
    </div>
  );
}
