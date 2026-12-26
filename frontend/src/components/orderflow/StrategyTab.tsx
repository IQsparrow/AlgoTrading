import { useEffect, useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { checkStrategy, getFlowConditions, type CheckedBar, type FlowMetric, type RuleCheck, type StrategyCheck } from "../../api/orderflowStrategy";
import { listStrategies, listVersions } from "../../api/strategies";
import type { RuleGroup, StrategyDsl, StrategySummary, StrategyVersion } from "../../api/types";
import { istClock, istDay } from "../../lib/orderflow";
import { SIDE_NAMES, cameToHold, describeRule, type RuleSide } from "../../lib/orderflowRules";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { InlineNote } from "../ui/InlineNote";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { StrategyAlertPanel } from "./StrategyAlertPanel";
import { price } from "./text";
import { forSide } from "../../lib/strategyMarket";

const POLL_MS = 3000;
const BARS = [60, 120, 200];
const SECTIONS: { key: "entry" | "exit" | "short_entry" | "short_exit"; side: RuleSide }[] = [
  { key: "entry", side: "long_entry" }, { key: "exit", side: "long_exit" }, { key: "short_entry", side: "short_entry" }, { key: "short_exit", side: "short_exit" },
];

/** The strategy version on show. Kept outside the tab, so the live feed and a replay show the same one. */
export interface FlowPick { strategyId: string; versionId: string }

interface Row { check: RuleCheck; text: string; depth: number; group: boolean; yesNo: boolean }

/** The conditions of a section in the document's order, each with its check. */
function rowsOf(group: RuleGroup, path: string, depth: number, dsl: StrategyDsl, checks: Map<string, RuleCheck>, metrics: FlowMetric[]): Row[] {
  return group.conditions.flatMap((cond, i) => {
    const at = `${path}.conditions[${i}]`;
    const check = checks.get(at);
    if (check === undefined) return [];
    const row: Row = { check, text: describeRule(cond, dsl, metrics), depth, group: cond.type === "group", yesNo: cond.type === "orderflow" && cond.op == null };
    return cond.type === "group" ? [row, ...rowsOf(cond, at, depth + 1, dsl, checks, metrics)] : [row];
  });
}

const met = (yes: boolean) => <span className={yes ? "up" : "of-unmet"}>{yes ? "Met" : "Not met"}</span>;
const barTime = (bar: CheckedBar) => `${istDay(bar.time)}, ${istClock(bar.time)} to ${istClock(bar.known)}`;

function reading({ check, group, yesNo }: Row): string {
  if (group) return "";
  if (check.why !== "") return `Not known: ${check.why}`;
  if (check.value === null) return "";
  if (yesNo) return check.value === "0" ? "No" : "Yes";
  return check.other === null ? check.value : `${check.value} against ${check.other}`;
}

/** A saved strategy checked against the order flow at the end of each bar (OF-1003). It places no order. */
export function StrategyTab({ instrument, replay, owner = false, pick, onPick }: {
  instrument: FeedInstrument; replay?: string; owner?: boolean; pick: FlowPick | null; onPick: (next: FlowPick | null) => void;
}) {
  const id = instrument.instrument_id;
  const [strategies, setStrategies] = useState<StrategySummary[] | null>(null);
  const [versions, setVersions] = useState<StrategyVersion[] | null>(null);
  const [metrics, setMetrics] = useState<FlowMetric[]>([]);
  const [bars, setBars] = useState(BARS[0]);
  const [at, setAt] = useState<string | null>(null);
  const [found, setFound] = useState<StrategyCheck | null>(null);
  const [errors, setErrors] = useState({ list: "", check: "" });
  const strategyId = pick?.strategyId ?? "";
  const versionId = pick?.versionId ?? "";

  useEffect(() => {
    let gone = false;
    Promise.all([listStrategies(), getFlowConditions()]).then(([list, known]) => { if (!gone) { setStrategies(forSide(list, "forex")); setMetrics(known); } })
      .catch((err: unknown) => { if (!gone) setErrors((e) => ({ ...e, list: errorMessage(err) })); });
    return () => { gone = true; };
  }, []);

  useEffect(() => {
    if (strategyId === "") return;
    let gone = false;
    setVersions(null);
    listVersions(strategyId).then((list) => {
      if (gone) return;
      setVersions(list);
      if (versionId === "" && list.length > 0) onPick({ strategyId, versionId: list[list.length - 1].id });
    }).catch((err: unknown) => { if (!gone) setErrors((e) => ({ ...e, list: errorMessage(err) })); });
    return () => { gone = true; };
    // Only another strategy asks for the versions again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [strategyId]);

  useEffect(() => {
    setFound(null);
    setErrors((e) => ({ ...e, check: "" }));
    if (versionId === "") return;
    const controller = new AbortController();
    let asking = false;
    const load = () => {
      if (asking) return; // an answer slower than the interval is not asked for twice
      asking = true;
      checkStrategy(id, { versionId, bars, at }, controller.signal, replay).then((next) => {
        if (controller.signal.aborted) return;
        setFound(next);
        if (at !== null && next.shown !== at) setAt(null); // that bar has left the stretch
        setErrors((e) => ({ ...e, check: "" }));
      }).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setFound(null); // never leave an old answer on screen as if it were current
        setErrors((e) => ({ ...e, check: errorMessage(err) }));
      }).finally(() => { asking = false; });
    };
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [id, replay, versionId, bars, at]);

  const checks = useMemo(() => new Map((found?.checks ?? []).map((c) => [c.path, c])), [found]);
  const times = useMemo(() => cameToHold(found?.bars ?? []), [found]);
  const shown = found?.bars.find((b) => b.time === found.shown) ?? null;
  const name = strategies?.find((s) => s.id === strategyId)?.name ?? "";
  const version = versions?.find((v) => v.id === versionId);
  const dsl = found?.strategy.dsl;
  const partial = found?.bars.filter((b) => !b.complete).length ?? 0;

  return (
    <>
      <section className="flow-panel" aria-label="Strategy check">
        <header className="flow-panel-head of-controls">
          <h3>Strategy check</h3>
          {strategies !== null && strategies.length > 0 && (
            <>
              <SelectField label="Strategy" value={strategyId} onValueChange={(v) => { setAt(null); onPick(v === "" ? null : { strategyId: v, versionId: "" }); }}
                options={[...(strategyId === "" ? [{ value: "", label: "Choose..." }] : []), ...strategies.map((s) => ({ value: s.id, label: s.name }))]} />
              {versions !== null && versions.length > 0 && (
                <SelectField label="Version" value={versionId} onValueChange={(v) => { setAt(null); onPick({ strategyId, versionId: v }); }}
                  options={[...versions].reverse().map((v) => ({ value: v.id, label: `v${v.version_int}` }))} />
              )}
              <SelectField label="Bars back" value={String(bars)} onValueChange={(v) => setBars(Number(v))} options={BARS.map((b) => ({ value: String(b) }))} />
            </>
          )}
        </header>
        {errors.list !== "" && <Banner tone="danger" text={`Could not read the strategies: ${errors.list}`} />}
        {errors.check !== "" && <Banner tone="danger" text={`Could not check the strategy: ${errors.check}`} />}
        {strategies?.length === 0 && <EmptyState message="No saved strategies yet. Build one under Strategies; there, Add order-flow rule offers the figures of this page." />}
        {strategies !== null && strategies.length > 0 && strategyId === "" && <EmptyState message="Choose a strategy to see which of its rules hold now." />}
        {strategyId !== "" && versions?.length === 0 && <p className="ui-field-hint">This strategy has no saved version.</p>}
        {versionId !== "" && found === null && errors.check === "" && <p className="ui-field-hint" role="status">Checking...</p>}
        {found !== null && shown === null && <EmptyState message="No finished bar with trades yet." />}
        {found !== null && shown !== null && dsl !== undefined && (
          <>
            <div className="flow-panel-head">
              <span>Bar <strong>{barTime(shown)}</strong> IST, close {price(shown.close ?? undefined)}</span>
              {at !== null && <Button onClick={() => setAt(null)}>Back to the newest bar</Button>}
            </div>
            {!shown.complete && <InlineNote tone="warn" text="Trades are missing in this bar. A rule that needs them is not met." />}
            {!shown.in_session && <InlineNote text="This bar is outside the strategy's entry times, so its entry rules do not count." />}
            <div className="ui-kpi-grid">
              {SECTIONS.filter(({ side }) => shown[side] !== null).map(({ side }) => <KpiCard key={side} label={SIDE_NAMES[side]} value={met(shown[side] === true)} context={side.endsWith("entry") ? "rules and entry times" : "rules"} />)}
            </div>
            <div className="of-pair">
              {SECTIONS.map(({ key, side }) => {
                const group = dsl[key];
                if (group == null) return null;
                return (
                  <div key={key}>
                    <h4>{SIDE_NAMES[side]}: {group.op === "AND" ? "all of these" : "any of these"}</h4>
                    <DataTable label={`${SIDE_NAMES[side]} rules`} dense rows={rowsOf(group, key, 0, dsl, checks, metrics)} rowKey={(r) => r.check.path} emptyMessage="No rules." columns={[
                      { key: "rule", label: "Rule", render: (r) => <div style={{ paddingLeft: r.depth * 16 }}>{r.text}</div> },
                      { key: "value", label: "Reading", render: reading },
                      { key: "met", label: "Result", render: (r) => met(r.check.met) },
                    ]} />
                  </div>
                );
              })}
            </div>
          </>
        )}
        <p className="ui-field-hint">
          Rules are checked when a bar ends, on the {instrument.symbol} perpetual, with what was known at that moment. This is analysis of your own rules: nothing is bought or sold, and stops, targets and sizes are not used here. The day begins at 00:00 UTC (05:30 IST); volume rows are 10 ticks.
        </p>
      </section>

      {found !== null && found.bars.length > 0 && (
        <section className="flow-panel" aria-label="When the rules came to hold">
          <header className="flow-panel-head">
            <h3>When the rules came to hold</h3>
            <span className="ui-field-hint">{`${found.bars.length} bars of ${found.strategy.timeframe}${partial > 0 ? `, ${partial} with missing trades` : ""}`}</span>
          </header>
          <div className="of-scroll">
            <DataTable label="Bars at which rules came to hold" dense rows={times} rowKey={(r) => r.bar.time} emptyMessage="At no bar in this stretch." columns={[
              { key: "time", label: "Bar (IST)", render: (r) => barTime(r.bar) },
              { key: "what", label: "Rules", render: (r) => r.sides.map((side) => SIDE_NAMES[side]).join(", ") },
              { key: "close", label: "Close", numeric: true, render: (r) => price(r.bar.close ?? undefined) },
              { key: "show", label: "", render: (r) => <Button variant="ghost" aria-label={`Show the bar ${barTime(r.bar)}`} aria-pressed={found.shown === r.bar.time} onClick={() => setAt(r.bar.time)}>Show</Button> },
            ]} />
          </div>
        </section>
      )}
      {replay === undefined && <StrategyAlertPanel owner={owner} chosen={version === undefined || name === "" ? null : { versionId, name: `${name} v${version.version_int}` }} />}
    </>
  );
}
