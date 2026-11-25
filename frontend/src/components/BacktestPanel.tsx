import { useEffect, useRef, useState } from "react";
import { createChart, type UTCTimestamp } from "lightweight-charts";
import { apiRequest, errorMessage } from "../api/client";
import { createBacktest, getBacktestReport, getBacktestTrades } from "../api/backtests";
import type { BacktestRequest } from "../api/backtests";
import type {
  BacktestReport,
  BacktestRun,
  BacktestTrade,
  Instrument,
  StrategyVersion,
} from "../api/types";
import { formatIst, isIntraday } from "../lib/candles";
import {
  HEADLINE_METRICS,
  costRows,
  costModelFor,
  epochSeconds,
  equitySeries,
  formatMetric,
  istRange,
  ivNote,
  resultMatch,
} from "../lib/backtest";
import type { ResultMatch } from "../lib/backtest";
import { InstrumentPicker } from "./InstrumentPicker";
import { instrumentsUrl } from "../lib/market";

const DEFAULT_SYMBOL = "NIFTY 50";
const DEFAULT_CAPITAL = "100000";
const DEFAULT_SLIPPAGE_BPS = "5";

interface Result {
  request: BacktestRequest;
  run: BacktestRun;
  report: BacktestReport;
  trades: BacktestTrade[];
}

interface Props {
  versions: StrategyVersion[];
}

function latestVersion(versions: StrategyVersion[]): StrategyVersion | null {
  return versions.reduce<StrategyVersion | null>(
    (best, v) => (best === null || v.version_int > best.version_int ? v : best),
    null,
  );
}

/** Backtest runner and report: inputs, metrics, itemized costs, trades, equity curve, and rerun comparison. */
export function BacktestPanel({ versions }: Props) {
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [contractMode, setContractMode] = useState("specific");
  const [lots, setLots] = useState("");
  const [versionId, setVersionId] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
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
        if (!active) {
          return;
        }
        const pick = list.find((i) => i.symbol === DEFAULT_SYMBOL) ?? list[0];
        if (pick) {
          setInstrument(pick);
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
  }, []);

  // Default to the newest saved version; keep the current choice while it still exists.
  useEffect(() => {
    if (!versions.some((v) => v.id === versionId)) {
      setVersionId(latestVersion(versions)?.id ?? "");
    }
  }, [versions, versionId]);

  // Equity chart is rebuilt for each result and removed on change or unmount.
  useEffect(() => {
    const el = chartHost.current;
    if (!el || !result) {
      return;
    }
    const chart = createChart(el, {
      width: el.clientWidth,
      height: 220,
      layout: { background: { color: "#0d1117" }, textColor: "#8b949e", fontSize: 12 },
      grid: { vertLines: { color: "#161b22" }, horzLines: { color: "#161b22" } },
      rightPriceScale: { borderColor: "#21262d" },
      timeScale: { borderColor: "#21262d", timeVisible: true },
    });
    const series = chart.addLineSeries({ color: "#58a6ff", lineWidth: 2 });
    series.setData(
      equitySeries(result.report.equity_curve).map((p) => ({
        time: p.time as UTCTimestamp,
        value: p.value,
      })),
    );
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [result]);

  /** Returns the request, or a user-facing message when an input is missing or invalid. */
  const buildRequest = (): BacktestRequest | string => {
    if (!versionId) {
      return "Save a strategy version first";
    }
    if (!instrument) {
      return "Select an instrument";
    }
    const range = istRange(fromDate, toDate);
    if (!range.ok) {
      return range.error;
    }
    const hasOption = Boolean(versions.find((v) => v.id === versionId)?.dsl_json.option);
    const parsedLots = lots.trim();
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
      const [report, trades] = await Promise.all([
        getBacktestReport(run.id),
        getBacktestTrades(run.id),
      ]);
      setResult({ request, run, report, trades });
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

  const onRerun = () => {
    if (result) {
      void execute(result.request, result);
    }
  };

  const ready = versionId !== "" && instrument !== null;
  const symbolFor = (id: string) => (instrument?.id === id ? instrument.symbol : id);

  return (
    <div className="bt">
      <div className="bt-form">
        <label>
          Strategy version
          <select
            aria-label="Strategy version"
            value={versionId}
            onChange={(e) => setVersionId(e.target.value)}
            disabled={versions.length === 0}
          >
            {versions.length === 0 && <option value="">(save a version first)</option>}
            {versions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version_int}
              </option>
            ))}
          </select>
        </label>
        <InstrumentPicker label="Instrument" selected={instrument} onSelect={setInstrument} />
        <label>
          Contract
          <select aria-label="Contract mode" value={contractMode} onChange={(e) => setContractMode(e.target.value)}>
            <option value="specific">specific</option>
            <option value="continuous">continuous</option>
          </select>
        </label>
        <label>
          Lots
          <input aria-label="Lots" value={lots} onChange={(e) => setLots(e.target.value)} placeholder="optional" />
        </label>
        <label>
          From (IST)
          <input type="date" aria-label="From date" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
        </label>
        <label>
          To (IST)
          <input type="date" aria-label="To date" value={toDate} onChange={(e) => setToDate(e.target.value)} />
        </label>
        <label>
          Initial capital
          <input aria-label="Initial capital" value={capital} onChange={(e) => setCapital(e.target.value)} />
        </label>
        <label>
          Slippage (bps)
          <input aria-label="Slippage bps" value={slippage} onChange={(e) => setSlippage(e.target.value)} />
        </label>
      </div>

      <div className="studio-row">
        <button type="button" onClick={onRun} disabled={busy || !ready}>
          {busy ? "Running..." : "Run backtest"}
        </button>
        {result && (
          <button type="button" onClick={onRerun} disabled={busy}>
            Re-run and compare
          </button>
        )}
        {match && (
          <span className="bt-match" data-match={match}>
            Rerun: {match === "IDENTICAL" ? "identical result hash" : "different result hash"}
          </span>
        )}
      </div>

      {error && (
        <p className="bt-error" role="alert">
          {error}
        </p>
      )}

      {result && (
        <div className="bt-result">
          <div className="bt-summary">
            <span>
              Instrument <strong>{symbolFor(result.run.instrument_id)}</strong>
            </span>
            <span>Timeframe {result.run.timeframe}</span>
            <span>Skipped signals {result.report.skipped.length}</span>
            <span>
              Result hash <code>{result.run.result_sha256}</code>
            </span>
          </div>

          <div className="bt-cards">
            {HEADLINE_METRICS.map(([key, label]) => (
              <div className="bt-card" key={key}>
                <span className="bt-card-label">{label}</span>
                <span className="bt-card-value">{formatMetric(result.run.metrics[key])}</span>
              </div>
            ))}
          </div>

          <h3>Equity curve</h3>
          <div className="bt-chart" ref={chartHost} />

          <h3>Costs (itemized)</h3>
          <table className="bt-table" aria-label="Costs">
            <tbody>
              {costRows(result.run.costs_itemized).map((row) => (
                <tr key={row.key} className={row.key === "total" ? "bt-total" : undefined}>
                  <td>{row.label}</td>
                  <td className="num">{row.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            Cost model {result.run.cost_model.model_id}.{" "}
            {result.run.cost_model.model_id === "in_fno_v1"
              ? "Rates to review: these F&O charges are placeholders, not an official schedule."
              : "Rates are approximate; review them before relying on cost figures."}
            {ivNote(result.run.cost_model.model_id) && <> {ivNote(result.run.cost_model.model_id)}</>}
          </p>

          <h3>Trades</h3>
          {result.trades.length === 0 ? (
            <p className="muted">No trades in this range.</p>
          ) : (
            <div className="bt-trades">
              <table className="bt-table" aria-label="Trades">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Side</th>
                    <th className="num">Qty</th>
                    <th>Entry (IST)</th>
                    <th className="num">Entry</th>
                    <th>Exit (IST)</th>
                    <th className="num">Exit</th>
                    <th>Reason</th>
                    <th className="num">Gross</th>
                    <th className="num">Costs</th>
                    <th className="num">Net P&amp;L</th>
                    <th className="num">Margin</th>
                  </tr>
                </thead>
                <tbody>
                  {result.trades.map((t) => {
                    const intraday = isIntraday(result.run.timeframe);
                    return (
                      <tr key={t.seq}>
                        <td>{t.seq}</td>
                        <td>{t.side}</td>
                        <td className="num">{t.qty}</td>
                        <td>{formatIst(epochSeconds(t.entry_ts), intraday)}</td>
                        <td className="num">{t.entry_price}</td>
                        <td>{formatIst(epochSeconds(t.exit_ts), intraday)}</td>
                        <td className="num">{t.exit_price}</td>
                        <td>{t.exit_reason}</td>
                        <td className="num">{t.gross_pnl}</td>
                        <td className="num">{t.costs}</td>
                        <td className="num">{t.pnl}</td>
                        <td className="num">{t.margin ?? "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
