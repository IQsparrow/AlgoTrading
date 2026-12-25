import { useEffect, useState } from "react";
import { getAiUsage } from "../../api/ai";
import { reviewRun, type RunReview } from "../../api/orderflowPaper";
import { aiError, callUsageLine, type AiErrorInfo } from "../../lib/ai";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { AiAnswer } from "./AiAnswer";

/** The AI reads the report and the last twelve trades of one run, and nothing else. */
export function RunReviewPanel({ id, onOpenAiSettings }: { id: string; onOpenAiSettings?: () => void }) {
  const [configured, setConfigured] = useState(true); // until the server says otherwise
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<RunReview | null>(null);
  const [failure, setFailure] = useState<AiErrorInfo | null>(null);

  useEffect(() => {
    let gone = false;
    getAiUsage().then((usage) => { if (!gone) setConfigured(usage.configured); }).catch(() => undefined);
    return () => { gone = true; };
  }, []);

  async function ask() {
    setBusy(true);
    setFailure(null);
    setReview(null);
    try {
      setReview(await reviewRun(id, ""));
    } catch (err) {
      const info = aiError(err);
      if (info.notConfigured) setConfigured(false);
      else setFailure(info);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="flow-panel" aria-label="AI review">
      <header className="flow-panel-head"><h3>AI review</h3>{review !== null && <Badge variant="ai">AI commentary</Badge>}</header>
      {!configured && <Banner tone="info" text="No AI provider is set up yet. Everything above works without one." action={onOpenAiSettings ? { label: "Open Settings → AI", onClick: onOpenAiSettings } : undefined} />}
      {failure !== null && <Banner tone={failure.tone} text={failure.text} action={failure.retryable ? { label: "Try again", onClick: () => void ask() } : undefined} />}
      {review !== null && <><AiAnswer result={review} /><p className="ui-field-hint">{callUsageLine(review.usage)}</p></>}
      <div><Button variant="ai" busy={busy} busyLabel="Reading the trades..." disabled={!configured} onClick={() => void ask()}>Review these trades</Button></div>
      <p className="ui-field-hint">The AI gets this report and the last 12 trades. It looks back; it does not forecast, and it gives no advice to trade. Each review uses tokens of your own AI account.</p>
    </section>
  );
}
