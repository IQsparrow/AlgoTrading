import { useEffect, useMemo, useState } from "react";
import { listBacktests } from "../api/backtests";
import { errorMessage } from "../api/client";
import { getInstrument } from "../api/market";
import { listStrategies, listVersions } from "../api/strategies";
import type { BacktestRun } from "../api/types";
import { configRows, differingInputs, MAX_COMPARE, metricRows, MIN_COMPARE } from "../lib/compare";
import { formatIstDate } from "../lib/format";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";

const shortId = (id: string) => id.slice(0, 8);

/** Pick two or three stored runs and read their results and set-up side by side. Nothing is re-run. */
export function CompareRuns() {
  const [runs, setRuns] = useState<BacktestRun[]>([]);
  const [versionNames, setVersionNames] = useState<Record<string, string>>({});
  const [instrumentNames, setInstrumentNames] = useState<Record<string, string>>({});
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    listBacktests()
      .then((list) => {
        if (!active) return;
        setRuns(list);
        setSelected((current) => current.filter((id) => list.some((run) => run.id === id)));
        // Names are a convenience: a failed lookup falls back to a short id.
        const instruments = [...new Set(list.map((run) => run.instrument_id))];
        void Promise.all(instruments.map((id) => getInstrument(id).then((i) => [id, i.symbol] as const, () => null)))
          .then((pairs) => active && setInstrumentNames(Object.fromEntries(pairs.filter((p) => p !== null))));
        void listStrategies().then((strategies) => Promise.all(strategies.map((s) =>
          listVersions(s.id).then((versions) => versions.map((v) => [v.id, `${s.name} v${v.version_int}`] as const), () => []))))
          .then((groups) => active && setVersionNames(Object.fromEntries(groups.flat())), () => undefined);
      })
      .catch((err: unknown) => active && setError(errorMessage(err)))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [retry]);

  const versionName = (run: BacktestRun) => versionNames[run.strategy_version_id] ?? `version ${shortId(run.strategy_version_id)}`;
  const instrumentName = (run: BacktestRun) => instrumentNames[run.instrument_id] ?? `instrument ${shortId(run.instrument_id)}`;

  const chosen = useMemo(
    () => selected.map((id) => runs.find((run) => run.id === id)).filter((run): run is BacktestRun => run !== undefined),
    [selected, runs],
  );
  const ready = chosen.length >= MIN_COMPARE;
  const config = useMemo(() => (ready ? configRows(chosen, { version: versionName, instrument: instrumentName }) : []), [ready, chosen, versionNames, instrumentNames]); // eslint-disable-line react-hooks/exhaustive-deps
  const metrics = useMemo(() => (ready ? metricRows(chosen) : []), [ready, chosen]);
  const differences = differingInputs(config);

  const toggle = (id: string) =>
    setSelected((current) => (current.includes(id) ? current.filter((x) => x !== id) : current.length >= MAX_COMPARE ? current : [...current, id]));

  return (
    <div className="compare">
      <p className="ui-field-hint">
        Choose {MIN_COMPARE} or {MAX_COMPARE} stored runs. Differences are measured from the first run you tick. Nothing is re-run.
      </p>
      {error && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />}
      {loading && <p className="ui-field-hint" role="status">Loading runs...</p>}
      {!loading && !error && runs.length === 0 && <EmptyState message="No backtest runs yet. Run one in the Run tab." />}
      {runs.length > 0 && (
        <fieldset className="compare-list">
          <legend>Stored runs ({selected.length} of {MAX_COMPARE} chosen)</legend>
          {runs.map((run) => {
            const on = selected.includes(run.id);
            const full = !on && selected.length >= MAX_COMPARE;
            return (
              <label key={run.id} className={`compare-run ${on ? "compare-run-on" : ""}`}>
                <input type="checkbox" checked={on} disabled={full} onChange={() => toggle(run.id)} />
                <span>
                  <strong>{versionName(run)}</strong> · {instrumentName(run)} · {run.timeframe}
                  <span className="ui-field-hint"> {formatIstDate(run.from_ts)} to {formatIstDate(run.to_ts)} · run {formatIstDate(run.created_at)}</span>
                </span>
              </label>
            );
          })}
        </fieldset>
      )}
      {selected.length === 1 && <p className="ui-field-hint" role="status">Choose one more run to compare.</p>}
      {ready && (
        <div className="compare-result">
          {differences.length === 0
            ? <Banner tone="info" text="These runs used the same set-up, so a different result would mean the code changed. Check the result fingerprints below." />
            : <Banner tone="info" text={`Set-up differs in: ${differences.join(", ")}. Read the results with that in mind.`} />}
          <h3>Results</h3>
          <div className="ui-table-box" role="region" aria-label="Metric comparison" tabIndex={0}>
            <table className="ui-table ui-table-dense">
              <caption className="sr-only">Metric comparison</caption>
              <thead>
                <tr>
                  <th scope="col">Metric</th>
                  {chosen.map((run, i) => <th key={run.id} scope="col">Run {i + 1}</th>)}
                </tr>
              </thead>
              <tbody>
                {metrics.map((row) => (
                  <tr key={row.spec.key}>
                    <th scope="row">{row.spec.label}</th>
                    {row.cells.map((cell, i) => (
                      <td key={chosen[i].id} className="ui-number" data-best={cell.best || undefined}>
                        {cell.text}
                        {cell.best && <span className="compare-best"> best</span>}
                        {cell.delta && <span className="ui-field-hint compare-delta"> ({cell.delta})</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Set-up</h3>
          <div className="ui-table-box" role="region" aria-label="Set-up comparison" tabIndex={0}>
            <table className="ui-table ui-table-dense">
              <caption className="sr-only">Set-up comparison</caption>
              <thead>
                <tr>
                  <th scope="col">Input</th>
                  {chosen.map((run, i) => <th key={run.id} scope="col">Run {i + 1}</th>)}
                </tr>
              </thead>
              <tbody>
                {config.map((row) => (
                  <tr key={row.label} className={row.same ? "" : "compare-differs"}>
                    <th scope="row">{row.label}{!row.same && <span className="compare-best"> differs</span>}</th>
                    {row.values.map((value, i) => <td key={chosen[i].id}><code>{value}</code></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
