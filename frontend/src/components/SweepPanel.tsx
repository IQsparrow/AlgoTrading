import { useEffect, useMemo, useState } from "react";
import { apiRequest, errorMessage } from "../api/client";
import type { Instrument, StrategyDsl, StrategyVersion } from "../api/types";
import { listFxPairs, type FxPair } from "../api/fx";
import { createSweep, getSweepLimits, type RankMetric, type Sweep, type SweepLimits, type SweepRequest, type SweepRow, type SweepPart } from "../api/sweeps";
import { costModelFor, istRange, tradesOptions } from "../lib/backtest";
import { formatPercent } from "../lib/format";
import { refusalMessage } from "../lib/legs";
import { instrumentsUrl } from "../lib/market";
import {
  DEFAULT_HOLDOUT_PERCENT, MAX_COMBINATIONS, MAX_PARAMETERS, applyRowValues, expandRange, gridProblem, holdsOutOfSample, parseValues, premiumBadge,
  splitPercentFromHoldout, sweepIsSynthetic, sweepableParams, type SweepableParam,
} from "../lib/sweep";
import { EMPTY_COSTS, costProblems, runOptions, runProblems, utcRange, type CostForm, type Problems, type RunForm } from "../lib/fx";
import { errorText } from "../lib/connections";
import { FxCostInputs } from "./fx/FxCostInputs";
import { PairSelect } from "./fx/FxHeader";
import { InstrumentPicker } from "./InstrumentPicker";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";

const DEFAULT_SYMBOL = "NIFTY 50";

const RANK_LABELS: Record<RankMetric, string> = {
  net_return: "Net return", sharpe_like: "Sharpe-like", profit_factor: "Profit factor", expectancy: "Expectancy", win_rate: "Win rate", max_drawdown: "Max drawdown (lower is better)",
};
const FALLBACK_RANKS: RankMetric[] = ["net_return", "sharpe_like", "profit_factor", "expectancy", "win_rate", "max_drawdown"];

interface ParamRow {
  key: number;
  path: string;
  valuesText: string;
  from: string;
  to: string;
  step: string;
  rangeError: string;
}

const emptyRow = (key: number): ParamRow => ({ key, path: "", valuesText: "", from: "", to: "", step: "", rangeError: "" });

interface Props {
  versions: StrategyVersion[];
  initialVersionId?: string;
  /** Opens the strategy editor with these values filled in, unsaved. */
  onUseValues?: (draft: { dsl: StrategyDsl; label: string }) => void;
}

const ratio = (value: string | null, render: (v: string) => string) => (value === null ? "n/a" : render(value));
const plain = (value: string) => {
  const n = Number(value);
  return Number.isFinite(n) ? n.toFixed(2) : value;
};

function PartCells({ part }: { part: SweepPart | null }) {
  if (part === null) return <><td colSpan={5} className="ui-number">no result</td></>;
  return (
    <>
      <td className="ui-number">{ratio(part.net_return, (v) => formatPercent(v, 2))}</td>
      <td className="ui-number">{ratio(part.max_drawdown, (v) => formatPercent(v, 2))}</td>
      <td className="ui-number">{ratio(part.win_rate, (v) => formatPercent(v, 1))}</td>
      <td className="ui-number">{ratio(part.profit_factor, plain)}</td>
      <td className="ui-number">{part.trades}</td>
    </>
  );
}

/** Parameter sweep (B-28): one saved version over a grid, ranked on the first part, checked on the second. */
export function SweepPanel({ versions, initialVersionId = "", onUseValues }: Props) {
  const [versionId, setVersionId] = useState(initialVersionId);
  const [instrument, setInstrument] = useState<Instrument | null>(null);
  const [market, setMarket] = useState<"india" | "forex">("india");
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
  const [fxForm, setFxForm] = useState({ pairId: "", currency: "USD", leverage: "30", maxLots: "", flatten: false });
  const [costs, setCosts] = useState<CostForm>(EMPTY_COSTS);
  const [problems, setProblems] = useState<Problems>({});
  const [contractMode, setContractMode] = useState("specific");
  const [lots, setLots] = useState("");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [capital, setCapital] = useState("100000");
  const [slippage, setSlippage] = useState("5");
  const [rows, setRows] = useState<ParamRow[]>([emptyRow(1)]);
  const [nextKey, setNextKey] = useState(2);
  const [splitMode, setSplitMode] = useState<"percent" | "date">("percent");
  const [holdout, setHoldout] = useState(String(DEFAULT_HOLDOUT_PERCENT));
  const [splitDate, setSplitDate] = useState("");
  const [rankBy, setRankBy] = useState<RankMetric>("net_return");
  const [limits, setLimits] = useState<SweepLimits | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sweep, setSweep] = useState<Sweep | null>(null);
  const [usedVersionId, setUsedVersionId] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest<Instrument[]>(instrumentsUrl(DEFAULT_SYMBOL, "ALL"))
      .then((list) => {
        const pick = list.find((i) => i.symbol === DEFAULT_SYMBOL) ?? list[0];
        if (active && pick) setInstrument(pick);
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    getSweepLimits().then((l) => active && setLimits(l)).catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  // Forex pairs are loaded when the Forex market is first chosen.
  useEffect(() => {
    if (market !== "forex" || pairs !== null) return;
    let active = true;
    listFxPairs()
      .then((body) => {
        if (!active) return;
        setPairs(body.items);
        setFxForm((f) => ({ ...f, pairId: f.pairId || body.items[0]?.instrument_id || "" }));
      })
      .catch((err: unknown) => active && setError(errorText(err)));
    return () => { active = false; };
  }, [market, pairs]);

  useEffect(() => {
    if (!versions.some((v) => v.id === versionId)) {
      const newest = versions.reduce<StrategyVersion | null>((best, v) => (best === null || v.version_int > best.version_int ? v : best), null);
      setVersionId(versions.some((v) => v.id === initialVersionId) ? initialVersionId : (newest?.id ?? ""));
    }
  }, [versions, versionId, initialVersionId]);

  const version = versions.find((v) => v.id === versionId) ?? null;
  const sweepable = useMemo(() => sweepableParams(version?.dsl_json), [version]);
  const byPath = useMemo(() => new Map(sweepable.map((p) => [p.path, p])), [sweepable]);

  // A different version has different values: rows that no longer exist are cleared.
  useEffect(() => {
    setRows((current) => current.map((r) => (r.path !== "" && !byPath.has(r.path) ? { ...r, path: "" } : r)));
  }, [byPath]);

  const maxParameters = limits?.max_parameters ?? MAX_PARAMETERS;
  const maxCombinations = limits?.max_combinations ?? MAX_COMBINATIONS;
  const rankMetrics = limits?.rank_by.map((r) => r.metric) ?? FALLBACK_RANKS;

  const parsed = rows.map((r) => {
    const param = byPath.get(r.path);
    return { row: r, param, values: param && r.valuesText.trim() !== "" ? parseValues(r.valuesText, param.whole) : null };
  });
  const counts = parsed.map((p) => (p.values?.ok ? p.values.values.length : 0));
  const total = counts.reduce((product, n) => product * n, 1);
  const grid = gridProblem(rows.map((r, i) => ({ path: r.path, count: counts[i] ?? 0 })));
  const valueProblem = parsed.map((p) => (p.values && !p.values.ok ? p.values.error : "")).find((m) => m !== "") ?? "";
  const missingValues = parsed.some((p) => p.param && p.values === null);
  const complete = counts.length > 0 && counts.every((n) => n > 0);
  const overLimit = complete && total > maxCombinations;

  const update = (key: number, patch: Partial<ParamRow>) => setRows((cur) => cur.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const fill = (row: ParamRow, param: SweepableParam) => {
    const range = expandRange(row.from, row.to, row.step, param.whole);
    if (range.ok) update(row.key, { valuesText: range.values.join(", "), rangeError: "" });
    else update(row.key, { rangeError: range.error });
  };

  const forex = market === "forex";
  const setFx = (key: keyof typeof fxForm) => (value: string) => setFxForm((f) => ({ ...f, [key]: key === "currency" ? value.toUpperCase() : value }));
  const chooseMarket = (next: "india" | "forex") => {
    setMarket(next);
    setCapital(next === "forex" ? "10000" : "100000");
    setProblems({});
    setError("");
  };

  const buildRequest = (): SweepRequest | string => {
    if (!versionId) return "Save a strategy version first.";
    if (forex) {
      const runForm: RunForm = { versionId, pairId: fxForm.pairId, fromDate, toDate, capital, currency: fxForm.currency, leverage: fxForm.leverage, maxLots: fxForm.maxLots, flatten: fxForm.flatten };
      const found = { ...runProblems(runForm), ...costProblems(costs) };
      setProblems(found);
      if (Object.keys(found).length > 0) return "Fix the Forex settings marked in the form.";
    } else {
      if (!instrument) return "Select an instrument.";
      const range = istRange(fromDate, toDate);
      if (!range.ok) return range.error;
    }
    if (grid) return grid;
    if (valueProblem) return valueProblem;
    if (missingValues) return "Enter values for every row.";
    const lotText = lots.trim();
    if (!forex && lotText && !/^[1-9]\d*$/.test(lotText)) return "Lots must be a positive whole number.";
    const split: Pick<SweepRequest, "split_percent" | "split_ts"> = {};
    if (splitMode === "percent") {
      const pct = splitPercentFromHoldout(holdout);
      if (!pct.ok) return pct.error;
      split.split_percent = pct.percent;
    } else {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(splitDate)) return "Pick the date the checking part starts on.";
      split.split_ts = `${splitDate}T00:00:00+05:30`;
    }
    const parameters = parsed.flatMap((p) => (p.param && p.values?.ok ? [{ path: p.param.path, values: p.values.values }] : []));
    if (forex) {
      const runForm: RunForm = { versionId, pairId: fxForm.pairId, fromDate, toDate, capital, currency: fxForm.currency, leverage: fxForm.leverage, maxLots: fxForm.maxLots, flatten: fxForm.flatten };
      return {
        strategy_version_id: versionId, instrument_id: fxForm.pairId, ...utcRange(fromDate, toDate), initial_capital: capital.trim(),
        fx: runOptions(runForm, costs), parameters, rank_by: rankBy, ...split,
      };
    }
    const range = istRange(fromDate, toDate);
    if (!range.ok || !instrument) return "Select an instrument.";
    return {
      strategy_version_id: versionId,
      instrument_id: instrument.id,
      from_ts: range.from_ts,
      to_ts: range.to_ts,
      initial_capital: capital.trim(),
      slippage_bps: slippage.trim(),
      cost_model: costModelFor({ contractMode, segment: instrument.segment, hasOption: tradesOptions(version?.dsl_json) }),
      contract_mode: contractMode,
      ...(lotText ? { lots: Number(lotText) } : {}),
      parameters,
      rank_by: rankBy,
      ...split,
    };
  };

  const run = async () => {
    const request = buildRequest();
    if (typeof request === "string") {
      setError(request);
      return;
    }
    setBusy(true);
    setError("");
    try {
      setSweep(await createSweep(request));
      setUsedVersionId(versionId);
    } catch (err) {
      setError(refusalMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const applyRow = (row: SweepRow) => {
    const source = versions.find((v) => v.id === usedVersionId);
    if (!source || !onUseValues) return;
    onUseValues({ dsl: applyRowValues(source.dsl_json, row.params), label: `Sweep row ${row.index + 1}` });
  };

  const label = (path: string) => byPath.get(path)?.label ?? sweep?.parameters.find((p) => p.path === path)?.path ?? path;
  const synthetic = sweep ? sweepIsSynthetic(sweep.instrument_data_source) : false;
  const premium = sweep ? premiumBadge(sweep.premium_source) : null;
  const paths = sweep?.parameters.map((p) => p.path) ?? [];

  return (
    <div className="bt sweep">
      <section className="bt-inputs" aria-label="Sweep inputs">
        <SelectField label="Market" value={market} onValueChange={(v) => chooseMarket(v as "india" | "forex")} disabled={busy}
          options={[{ value: "india", label: "Indian instrument" }, { value: "forex", label: "Forex pair (simulation)" }]} />
        <SelectField label="Strategy version" value={versionId} onValueChange={setVersionId} disabled={versions.length === 0 || busy}
          options={versions.length === 0 ? [{ value: "", label: "Save a version first" }] : versions.map((v) => ({ value: v.id, label: `v${v.version_int}` }))} />
        {forex ? (
          pairs === null ? <p className="ui-field-hint" role="status">Loading pairs...</p>
            : pairs.length === 0 ? <p className="ui-field-hint">No Forex pairs exist yet. Create them from Forex → Pairs and chart.</p>
            : <PairSelect pairs={pairs} value={fxForm.pairId} onChange={setFx("pairId")} error={problems.pairId} />
        ) : (
          <>
            <InstrumentPicker label="Instrument" selected={instrument} onSelect={setInstrument} disabled={busy} />
            <SelectField label="Contract mode" value={contractMode} onValueChange={setContractMode} disabled={busy} options={[{ value: "specific" }, { value: "continuous" }]} />
            <FormField label="Lots" value={lots} onValueChange={setLots} hint="Optional" disabled={busy} />
          </>
        )}
        <FormField label={forex ? "From (UTC date)" : "From date"} type="date" value={fromDate} onValueChange={setFromDate} hint={forex ? undefined : "IST"} disabled={busy} error={problems.fromDate} />
        <FormField label={forex ? "To (UTC date)" : "To date"} type="date" value={toDate} onValueChange={setToDate} hint={forex ? undefined : "IST"} disabled={busy} error={problems.toDate} />
        <FormField label={forex ? "Starting capital" : "Initial capital"} value={capital} onValueChange={setCapital} disabled={busy} error={problems.capital} />
        {forex ? (
          <>
            <FormField label="Account currency" value={fxForm.currency} onValueChange={setFx("currency")} maxLength={3} disabled={busy} error={problems.currency} />
            <FormField label="Leverage" value={fxForm.leverage} onValueChange={setFx("leverage")} inputMode="decimal" hint="1 to 500" disabled={busy} error={problems.leverage} />
            <FormField label="Largest size (lots)" value={fxForm.maxLots} onValueChange={setFx("maxLots")} inputMode="decimal" hint="Optional cap" disabled={busy} error={problems.maxLots} />
            <label className="rates-check fx-check">
              <input type="checkbox" checked={fxForm.flatten} disabled={busy} onChange={(e) => setFxForm((f) => ({ ...f, flatten: e.target.checked }))} /> Close positions before the weekend
            </label>
          </>
        ) : (
          <FormField label="Slippage bps" value={slippage} onValueChange={setSlippage} disabled={busy} />
        )}
      </section>
      {forex && <FxCostInputs value={costs} onChange={setCosts} problems={problems} />}

      <section className="sweep-params" aria-label="Values to sweep">
        <h3>Values to sweep</h3>
        {sweepable.length === 0 && version && <p className="ui-field-hint">This version has no value a sweep can change.</p>}
        {rows.map((r, i) => {
          const param = byPath.get(r.path);
          const issue = parsed[i]?.values && !parsed[i]!.values!.ok ? (parsed[i]!.values as { error: string }).error : "";
          return (
            <div key={r.key} className="sweep-row" role="group" aria-label={`Sweep value ${i + 1}`}>
              <SelectField label="Value" value={r.path} onValueChange={(path) => update(r.key, { path, valuesText: "", rangeError: "" })} disabled={busy || sweepable.length === 0}
                options={[{ value: "", label: "Choose a value..." }, ...sweepable.map((p) => ({ value: p.path, label: `${p.label} (now ${p.stored})` }))]} />
              <FormField label="Try these values" value={r.valuesText} onValueChange={(v) => update(r.key, { valuesText: v })} disabled={busy || !param}
                hint={param ? (param.whole ? "Whole numbers, separated by commas." : "Plain numbers, separated by commas.") : "Choose a value first."} error={issue || undefined} />
              <div className="sweep-range" role="group" aria-label={`Range for sweep value ${i + 1}`}>
                <FormField label="From" value={r.from} onValueChange={(v) => update(r.key, { from: v })} disabled={busy || !param} />
                <FormField label="To" value={r.to} onValueChange={(v) => update(r.key, { to: v })} disabled={busy || !param} />
                <FormField label="Step" value={r.step} onValueChange={(v) => update(r.key, { step: v })} disabled={busy || !param} error={r.rangeError || undefined} />
                <Button onClick={() => param && fill(r, param)} disabled={busy || !param}>Fill values</Button>
              </div>
              {rows.length > 1 && <Button variant="ghost" onClick={() => setRows((cur) => cur.filter((x) => x.key !== r.key))} disabled={busy} aria-label={`Remove sweep value ${i + 1}`}>Remove</Button>}
            </div>
          );
        })}
        <div className="bt-actions">
          <Button onClick={() => { setRows((cur) => [...cur, emptyRow(nextKey)]); setNextKey((k) => k + 1); }} disabled={busy || rows.length >= maxParameters}>Add a value</Button>
          <span className={overLimit ? "ui-field-error" : "ui-field-hint"} role={overLimit ? "alert" : undefined}>
            {complete ? `${total} combination${total === 1 ? "" : "s"}` : "Enter values to count the combinations"} (at most {maxCombinations})
            {overLimit ? ` — ${total} is over the limit` : ""}
          </span>
        </div>
      </section>

      <section className="sweep-split" aria-label="Checking part">
        <SelectField label="Hold out for checking" value={splitMode} onValueChange={(v) => setSplitMode(v as "percent" | "date")} disabled={busy}
          options={[{ value: "percent", label: "The last N % of the bars" }, { value: "date", label: "From a date" }]} />
        {splitMode === "percent"
          ? <FormField label="Hold out the last N %" value={holdout} onValueChange={setHoldout} hint="10 to 90" disabled={busy} />
          : <FormField label="Checking part starts" type="date" value={splitDate} onValueChange={setSplitDate} hint="IST" disabled={busy} />}
        <SelectField label="Rank by" value={rankBy} onValueChange={(v) => setRankBy(v as RankMetric)} disabled={busy}
          options={rankMetrics.map((m) => ({ value: m, label: RANK_LABELS[m] ?? m }))} />
        <p className="ui-field-hint">Combinations are ranked on the first part only. The second part was not used to choose.</p>
      </section>

      <div className="bt-actions">
        <Button variant="primary" onClick={() => void run()} busy={busy} busyLabel="Sweeping..." disabled={versionId === "" || (forex ? fxForm.pairId === "" : instrument === null) || overLimit}>Run sweep</Button>
        {busy && <span className="ui-field-hint" role="status">A large grid can take a while.</span>}
      </div>

      {error && <Banner tone="danger" text={error} />}
      {!sweep && !busy && <EmptyState message="Pick a version, the values to try and a date range, then run a sweep." />}

      {sweep && !busy && (
        <div className="bt-result" aria-label="Sweep result">
          <div className="bt-badges" aria-label="Result labels">
            <strong>{sweep.symbol}</strong>
            <span className="ui-field-hint">{sweep.timeframe}</span>
            <Badge variant={synthetic ? "synthetic" : "real"}>{synthetic ? "SYNTHETIC" : "REAL"}</Badge>
            {sweep.config.fx != null && <Badge variant="synthetic">GLOBAL-SIM</Badge>}
            {premium && <span title={premium.tooltip}><Badge variant={premium.real ? "real" : "synthetic"}>{premium.text}</Badge></span>}
          </div>
          <p><strong>{sweep.combinations_tried} combinations were tried</strong> · {sweep.combinations_ranked} ranked{sweep.combinations_refused > 0 ? ` · ${sweep.combinations_refused} refused` : ""} · ranked by {RANK_LABELS[sweep.rank_by] ?? sweep.rank_by}</p>
          {premium && <p className="ui-field-hint">{premium.detail}</p>}
          {sweep.notes.length > 0 && <ul aria-label="Sweep notes">{sweep.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          {sweep.warnings.length > 0 && (
            <div className="sweep-warnings" aria-label="Sweep warnings">
              {sweep.warnings.map((w) => <Banner key={w.code} tone="warn" text={w.message} />)}
            </div>
          )}
          <p className="ui-field-hint">
            First part (used to rank): {sweep.split.in_sample.bars} bars. Second part (not used to rank): {sweep.split.out_of_sample.bars} bars.
            A row is highlighted only when it also made money on the second part.
          </p>

          <div className="ui-table-box" role="region" aria-label="Sweep results" tabIndex={0}>
            <table className="ui-table ui-table-dense">
              <caption className="sr-only">Sweep results</caption>
              <thead>
                <tr>
                  <th rowSpan={2} scope="col">Rank</th>
                  <th rowSpan={2} scope="col">Out-of-sample rank</th>
                  {paths.map((p) => <th key={p} rowSpan={2} scope="col">{label(p)}</th>)}
                  <th colSpan={5} scope="colgroup">In-sample (used to rank)</th>
                  <th colSpan={5} scope="colgroup">Out-of-sample (not used to rank)</th>
                  <th rowSpan={2} scope="col">Check</th>
                  <th rowSpan={2} scope="col"><span className="sr-only">Action</span></th>
                </tr>
                <tr>
                  {["Net return", "Max drawdown", "Win rate", "Profit factor", "Trades"].map((c) => <th key={`i${c}`} scope="col" className="ui-number">{c}</th>)}
                  {["Net return", "Max drawdown", "Win rate", "Profit factor", "Trades"].map((c) => <th key={`o${c}`} scope="col" className="ui-number">{c}</th>)}
                </tr>
              </thead>
              <tbody>
                {sweep.rows.map((row) => {
                  const holds = holdsOutOfSample(row);
                  return (
                    <tr key={row.index} className={holds ? "sweep-row-holds" : undefined}>
                      <td className="ui-number">{row.rank ?? "--"}</td>
                      <td className="ui-number">{row.out_of_sample_rank ?? "--"}</td>
                      {paths.map((p) => <td key={p} className="ui-number">{String(row.params[p] ?? "--")}</td>)}
                      {row.refused
                        ? <td colSpan={10}>Refused ({row.refused.stage.replace(/_/g, "-")}): {row.refused.reason}</td>
                        : <><PartCells part={row.in_sample} /><PartCells part={row.out_of_sample} /></>}
                      <td>{row.refused ? "--" : holds ? <Badge variant="reviewed">Positive out of sample</Badge> : <Badge variant="status">Not confirmed</Badge>}</td>
                      <td>{!row.refused && <Button onClick={() => applyRow(row)} disabled={!onUseValues} aria-label={`Use these values, row ${row.index + 1}`}>Use these values</Button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="ui-field-hint">Result hash <code>{sweep.result_sha256}</code></p>
        </div>
      )}
    </div>
  );
}
