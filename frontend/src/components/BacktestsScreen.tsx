import { useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { listStrategies, listVersions } from "../api/strategies";
import type { StrategySummary, StrategyVersion } from "../api/types";
import type { StrategyDsl } from "../api/types";
import { BacktestPanel } from "./BacktestPanel";
import { CompareRuns } from "./CompareRuns";
import { SweepPanel } from "./SweepPanel";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";
import { SelectField } from "./ui/SelectField";
import { Tabs } from "./ui/Tabs";
import { HelpTip } from "./ui/HelpTip";
import { forSide } from "../lib/strategyMarket";

interface Props {
  /** The strategy and version to open first, for example from "Backtest this version". */
  target?: { strategyId: string; versionId: string } | null;
  onDeploy?: () => void;
  onOpenAiSettings?: () => void;
  /** Opens Strategies with sweep values filled in, unsaved. */
  onUseSweepValues?: (draft: { strategyId: string; dsl: StrategyDsl; label: string }) => void;
  onOpenStrategies?: () => void;
}

/** Backtests as a screen of its own: choose a strategy, then run and read results. */
export function BacktestsScreen({ target = null, onDeploy, onOpenAiSettings, onUseSweepValues, onOpenStrategies }: Props) {
  const [tab, setTab] = useState("run");
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [strategyId, setStrategyId] = useState(target?.strategyId ?? "");
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    listStrategies()
      .then((list) => {
        if (!active) return;
        setStrategies(list);
        setStrategyId((current) => current || forSide(list, "india")[0]?.id || "");
      })
      .catch((err: unknown) => active && setError(errorMessage(err)))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [retry]);

  useEffect(() => {
    if (!strategyId) {
      setVersions([]);
      return;
    }
    let active = true;
    listVersions(strategyId)
      .then((list) => active && setVersions(list))
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [strategyId]);

  return (
    <div className="backtests-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Backtests</h2><HelpTip label="Backtests">Replay a saved strategy version on stored bars. Results are reproducible and carry their cost model and rates.</HelpTip></div>
        </div>
      </div>
      {error && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />}
      {loading && <p className="ui-field-hint" role="status">Loading strategies...</p>}
      {!loading && strategies.length === 0 && !error && <EmptyState message="No strategies yet. A backtest runs a saved strategy version, so build one first."
        action={onOpenStrategies ? { label: "Build a strategy", onClick: onOpenStrategies } : undefined} />}
      {strategies.length > 0 && (
        <>
          {tab !== "compare" && <SelectField label="Strategy" value={strategyId} onValueChange={setStrategyId}
            options={(tab === "sweep" ? strategies : forSide(strategies, "india", strategyId)).map((s) => ({ value: s.id, label: s.name }))} />}
          <Tabs label="Backtest mode" value={tab} onChange={setTab} items={[{ id: "run", label: "Run" }, { id: "sweep", label: "Sweep" }, { id: "compare", label: "Compare" }]} />
          {tab === "compare" ? <CompareRuns />
            : tab === "run"
            ? <BacktestPanel key={strategyId} versions={versions} initialVersionId={target?.strategyId === strategyId ? target.versionId : ""} onDeploy={onDeploy} onOpenAiSettings={onOpenAiSettings} />
            : <SweepPanel key={strategyId} versions={versions} initialVersionId={target?.strategyId === strategyId ? target.versionId : ""}
                onUseValues={onUseSweepValues && ((draft) => onUseSweepValues({ strategyId, ...draft }))} />}
        </>
      )}
    </div>
  );
}
