import { useState } from "react";
import { explainBacktest, type BacktestExplanation } from "../api/ai";
import { aiError, callUsageLine, omittedLine, paragraphs, unverifiedWarning, type AiErrorInfo } from "../lib/ai";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { TextAreaField } from "./ui/TextAreaField";

interface Props {
  runId: string;
  onOpenAiSettings?: () => void;
}

/** "Explain" on a backtest result: AI commentary on the stored numbers, never a recommendation to trade. */
export function ExplainPanel({ runId, onOpenAiSettings }: Props) {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<BacktestExplanation | null>(null);
  const [failure, setFailure] = useState<AiErrorInfo | null>(null);

  async function run() {
    setBusy(true);
    setFailure(null);
    setResult(null);
    try {
      setResult(await explainBacktest(runId, question.trim()));
    } catch (err) {
      setFailure(aiError(err));
    } finally {
      setBusy(false);
    }
  }

  const warning = result ? unverifiedWarning(result.unverified_numbers) : null;
  const omitted = result ? omittedLine(result.trades_omitted) : null;

  return (
    <section className="bt-card-block ai-panel" aria-label="Explain this backtest">
      <h3>Explain (AI commentary)</h3>
      <TextAreaField label="Question (optional)" value={question} onValueChange={setQuestion} disabled={busy} maxLength={1000} hint="For example: why did drawdown get large in the second week?" />
      <div>
        <Button variant="ai" onClick={() => void run()} busy={busy} busyLabel="Explaining...">Explain</Button>
      </div>
      {failure && (
        <Banner tone={failure.tone} text={failure.text}
          action={failure.notConfigured && onOpenAiSettings ? { label: "Open Settings → AI", onClick: onOpenAiSettings } : failure.retryable ? { label: "Try again", onClick: () => void run() } : undefined} />
      )}
      {result && (
        <div className="ai-text">
          {result.refused ? <Banner tone="info" text="The AI provider declined this request, so there is no commentary." /> : (
            <>
              <Badge variant="ai">AI commentary</Badge>
              {paragraphs(result.text).map((p) => <p key={p}>{p}</p>)}
              {result.truncated && <p className="ui-field-hint">The commentary was cut short by the length limit.</p>}
            </>
          )}
          {warning && <Banner tone="warn" text={warning} />}
          {omitted && <p className="ui-field-hint">{omitted}</p>}
          <p className="ui-field-hint">{callUsageLine(result.usage)}</p>
        </div>
      )}
    </section>
  );
}
