import { useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { listStrategies, listVersions } from "../api/strategies";
import type { ChartTimeframe, StrategySummary, StrategyVersion, Timeframe } from "../api/types";
import { forSide } from "../lib/strategyMarket";

/** The strategy version whose signals are drawn as markers. */
export interface StrategyPick {
  strategyId: string;
  versionInt: number;
  timeframe: Timeframe;
  label: string;
}

interface Props {
  chartTimeframe: ChartTimeframe;
  /** Stable setter from the parent; called with null when markers are off. */
  onChange: (pick: StrategyPick | null) => void;
}

/** Chooses a strategy version for replay markers. Defaults to the newest saved version. */
export function StrategyBar({ chartTimeframe, onChange }: Props) {
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [strategyId, setStrategyId] = useState("");
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [versionInt, setVersionInt] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listStrategies()
      .then((list) => setStrategies(forSide(list, "india")))
      .catch((err: unknown) => setError(errorMessage(err)));
  }, []);

  useEffect(() => {
    if (!strategyId) {
      setVersions([]);
      setVersionInt(null);
      return;
    }
    let cancelled = false;
    listVersions(strategyId)
      .then((vs) => {
        if (cancelled) {
          return;
        }
        setVersions(vs);
        setVersionInt(vs.length > 0 ? vs[vs.length - 1].version_int : null);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(errorMessage(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [strategyId]);

  const version = versions.find((v) => v.version_int === versionInt) ?? null;

  useEffect(() => {
    if (!version) {
      onChange(null);
      return;
    }
    const name = strategies.find((s) => s.id === strategyId)?.name ?? "Strategy";
    onChange({
      strategyId,
      versionInt: version.version_int,
      timeframe: version.dsl_json.context.timeframe,
      label: `${name} v${version.version_int}`,
    });
  }, [strategyId, version, strategies, onChange]);

  const strategyTf = version?.dsl_json.context.timeframe ?? null;

  return (
    <div className="strategy-bar">
      <label>
        Markers
        <select
          aria-label="Markers strategy"
          value={strategyId}
          onChange={(e) => {
            setError(null);
            setStrategyId(e.target.value);
          }}
        >
          <option value="">Off</option>
          {strategies.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      {versions.length > 0 && (
        <label>
          Version
          <select
            aria-label="Strategy version"
            value={versionInt ?? ""}
            onChange={(e) => setVersionInt(Number(e.target.value))}
          >
            {versions.map((v) => (
              <option key={v.id} value={v.version_int}>
                v{v.version_int}
              </option>
            ))}
          </select>
        </label>
      )}
      {strategyTf && strategyTf !== chartTimeframe && (
        <span className="muted small">
          Strategy runs on {strategyTf}; switch the chart to {strategyTf} to see markers.
        </span>
      )}
      {error && (
        <span role="alert" className="error">
          {error}
        </span>
      )}
    </div>
  );
}
