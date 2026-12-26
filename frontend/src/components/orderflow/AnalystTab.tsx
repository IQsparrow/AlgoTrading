import { useEffect, useState } from "react";
import { getAiUsage } from "../../api/ai";
import { errorMessage } from "../../api/client";
import { ANALYSIS_BARS, askAnalyst, getFlowFigures, type AnalysisBar, type FlowAnalysis, type FlowFact, type FlowFigures } from "../../api/orderflowAnalysis";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategySummary } from "../../api/types";
import { aiError, callUsageLine, type AiErrorInfo } from "../../lib/ai";
import { istClock, istDay } from "../../lib/orderflow";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";
import { AiAnswer } from "./AiAnswer";
import type { FlowPick } from "./StrategyTab";
import { forSide } from "../../lib/strategyMarket";

const POLL_MS = 5000;
const MAX_QUESTION = 500;
const BAR_NAMES: Record<AnalysisBar, string> = { "1m": "1 minute", "5m": "5 minutes", "15m": "15 minutes", "60m": "1 hour" };
const upTo = (seen: FlowFigures) => `${istDay(seen.as_of)}, ${istClock(seen.as_of)} IST`;

/**
 * AI commentary on a small table of counted figures (OF-1102). The table is always on screen, so every sentence can be compared
 * with it. The server refuses stale data and answers with numbers of their own; nothing here places an order.
 */
export function AnalystTab({ instrument, replay, pick, onPick, onOpenAiSettings }: {
  instrument: FeedInstrument; replay?: string; pick: FlowPick | null; onPick: (next: FlowPick | null) => void; onOpenAiSettings?: () => void;
}) {
  const id = instrument.instrument_id;
  const [timeframe, setTimeframe] = useState<AnalysisBar>("5m");
  const [question, setQuestion] = useState("");
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [configured, setConfigured] = useState(true); // until the server says otherwise
  const [seen, setSeen] = useState<FlowFigures | null>(null);
  const [problem, setProblem] = useState("");
  const [pickProblem, setPickProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<FlowAnalysis | null>(null);
  const [failure, setFailure] = useState<AiErrorInfo | null>(null);
  const versionId = pick === null || pick.versionId === "" ? null : pick.versionId;

  useEffect(() => {
    let gone = false;
    // Neither is needed to read the figures, so a failure here only leaves the choice out.
    listStrategies().then((list) => { if (!gone) setStrategies(forSide(list, "forex")); }).catch(() => undefined);
    getAiUsage().then((usage) => { if (!gone) setConfigured(usage.configured); }).catch(() => undefined);
    return () => { gone = true; };
  }, []);

  useEffect(() => {
    setSeen(null);
    setProblem("");
    const controller = new AbortController();
    let asking = false;
    const load = () => {
      if (asking) return;
      asking = true;
      getFlowFigures(id, { timeframe, versionId }, controller.signal, replay).then((next) => {
        if (controller.signal.aborted) return;
        setSeen(next);
        setProblem("");
      }).catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setSeen(null); // never leave old figures on screen as if they were current
        setProblem(errorMessage(err));
      }).finally(() => { asking = false; });
    };
    load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [id, replay, timeframe, versionId]);

  async function choose(strategyId: string) {
    setPickProblem("");
    if (strategyId === "") return onPick(null);
    try {
      const versions = await listVersions(strategyId);
      if (versions.length === 0) return setPickProblem("This strategy has no saved version yet.");
      onPick({ strategyId, versionId: versions[versions.length - 1].id });
    } catch (err) {
      setPickProblem(errorMessage(err));
    }
  }

  async function ask() {
    setBusy(true);
    setFailure(null);
    setResult(null);
    try {
      setResult(await askAnalyst(id, { timeframe, versionId }, question.trim(), replay));
    } catch (err) {
      const info = aiError(err);
      if (info.notConfigured) setConfigured(false);
      else setFailure(info);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="flow-panel" aria-label="AI analyst">
        <header className="flow-panel-head of-controls">
          <h3>AI analyst</h3>
          <SelectField label="Bars" value={timeframe} disabled={busy} onValueChange={(v) => setTimeframe(v as AnalysisBar)} options={ANALYSIS_BARS.map((b) => ({ value: b, label: BAR_NAMES[b] }))} />
          {strategies.length > 0 && (
            <SelectField label="Explain my strategy" value={pick?.strategyId ?? ""} disabled={busy} onValueChange={(v) => void choose(v)}
              options={[{ value: "", label: "No strategy" }, ...strategies.map((s) => ({ value: s.id, label: s.name }))]} />
          )}
        </header>
        <TextAreaField label="Question (optional)" value={question} onValueChange={setQuestion} disabled={busy} maxLength={MAX_QUESTION} rows={2} hint="For example: why did the price rise while more was sold?" />
        {pickProblem !== "" && <Banner tone="warn" text={pickProblem} onDismiss={() => setPickProblem("")} />}
        {!configured && <Banner tone="info" text="No AI provider is set up yet. The figures below work without one." action={onOpenAiSettings ? { label: "Open Settings → AI", onClick: onOpenAiSettings } : undefined} />}
        <div>
          <Button variant="ai" busy={busy} busyLabel="Reading the figures..." disabled={!configured || seen === null} onClick={() => void ask()}>Explain the order flow</Button>
        </div>
        {problem !== "" && <Banner tone="warn" text={problem} />}
        {failure !== null && <Banner tone={failure.tone} text={failure.text} action={failure.retryable ? { label: "Try again", onClick: () => void ask() } : undefined} />}
        <p className="ui-field-hint">
          The AI gets only the figures listed below and your question. It explains the last 12 bars; it does not forecast, and it gives no advice to trade. Each question uses tokens of your own AI account.
        </p>
      </section>

      {result !== null && <Answer result={result} />}

      <section className="flow-panel" aria-label="Figures the AI reads">
        <header className="flow-panel-head">
          <h3>Figures the AI reads</h3>
          {seen !== null && <span className="ui-field-hint">{`Counted by the app up to ${upTo(seen)}`}</span>}
        </header>
        {seen === null ? <p className="ui-field-hint" role="status">{problem === "" ? "Counting..." : "No figures: the reason stands above."}</p> : (
          <div className="of-scroll">
            <DataTable label="Figures the AI reads" dense rows={seen.facts} rowKey={(f) => f.id} emptyMessage="No figures." columns={[
              { key: "group", label: "About", render: (f) => f.group },
              { key: "label", label: "Figure", render: (f) => f.label },
              { key: "value", label: "Reading", render: reading },
            ]} />
          </div>
        )}
      </section>
    </>
  );
}

const reading = (fact: FlowFact) => fact.value ?? <span className="ui-field-hint">{`Not known: ${fact.why}`}</span>;

function Answer({ result }: { result: FlowAnalysis }) {
  return (
    <section className="flow-panel" aria-label="AI answer">
      <header className="flow-panel-head">
        <Badge variant="ai">AI commentary</Badge>
        {result.mode === "REPLAY" && <Badge variant="review">REPLAY</Badge>}
        {result.simulated && <Badge variant="synthetic">SYNTHETIC</Badge>}
        <span className="ui-field-hint">{`Bars of ${BAR_NAMES[result.timeframe]}, up to ${upTo(result)}${result.strategy === null ? "" : `, with ${result.strategy.name} v${result.strategy.version}`}`}</span>
      </header>
      <AiAnswer result={result}><ul className="of-evidence">{result.data_quality.map((line) => <li key={line}>{line}</li>)}</ul></AiAnswer>
      <p className="ui-field-hint">{callUsageLine(result.usage)}</p>
    </section>
  );
}
