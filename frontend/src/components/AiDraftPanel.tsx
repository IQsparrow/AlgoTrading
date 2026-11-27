import { useState } from "react";
import { draftStrategy, type StrategyDraft } from "../api/ai";
import { aiError, callUsageLine, paragraphs, type AiErrorInfo } from "../lib/ai";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { SelectField } from "./ui/SelectField";
import { TextAreaField } from "./ui/TextAreaField";

const MAX_IDEA = 4000;
const TIMEFRAMES = ["", "1m", "5m", "15m", "1h"];
const SEGMENTS = ["", "EQ", "IDX", "FUT", "OPT"] as const;

interface Props {
  /** Puts the draft in the editor, unsaved. */
  onLoad: (dsl: Record<string, unknown>) => void;
  onOpenAiSettings?: () => void;
}

/** "Draft with AI": an idea in, an unsaved DSL draft out. Nothing here saves. */
export function AiDraftPanel({ onLoad, onOpenAiSettings }: Props) {
  const [idea, setIdea] = useState("");
  const [timeframe, setTimeframe] = useState("");
  const [segment, setSegment] = useState<(typeof SEGMENTS)[number]>("");
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<StrategyDraft | null>(null);
  const [failure, setFailure] = useState<AiErrorInfo | null>(null);
  const [loaded, setLoaded] = useState(false);

  const trimmed = idea.trim();
  const tooLong = idea.length > MAX_IDEA;

  async function run() {
    setBusy(true);
    setFailure(null);
    setDraft(null);
    setLoaded(false);
    try {
      setDraft(await draftStrategy({ idea: trimmed, ...(timeframe ? { timeframe } : {}), ...(segment ? { segment } : {}) }));
    } catch (err) {
      setFailure(aiError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ai-panel" aria-label="Draft with AI">
      <TextAreaField label="Your idea" value={idea} onValueChange={setIdea} disabled={busy} maxLength={MAX_IDEA + 1}
        hint={`${idea.length} of ${MAX_IDEA} characters. Describe when to enter, when to exit and how much to risk.`}
        error={tooLong ? `Keep it under ${MAX_IDEA} characters.` : undefined} />
      <SelectField label="Timeframe" value={timeframe} onValueChange={setTimeframe} disabled={busy}
        options={TIMEFRAMES.map((t) => ({ value: t, label: t || "Any" }))} />
      <SelectField label="Segment" value={segment} onValueChange={(v) => setSegment(v as (typeof SEGMENTS)[number])} disabled={busy}
        options={SEGMENTS.map((s) => ({ value: s, label: s || "Any" }))} />
      <Button variant="ai" onClick={() => void run()} busy={busy} busyLabel="Drafting... this can take a minute" disabled={trimmed === "" || tooLong}>Draft with AI</Button>
      <p className="ui-field-hint">Calls your AI provider and uses tokens. The draft is never saved for you.</p>

      {failure && (
        <Banner tone={failure.tone} text={failure.text}
          action={failure.notConfigured && onOpenAiSettings ? { label: "Open Settings → AI", onClick: onOpenAiSettings } : failure.retryable ? { label: "Try again", onClick: () => void run() } : undefined} />
      )}

      {draft && (
        <section className="ai-text" aria-label="AI draft result">
          {draft.refused || draft.dsl_json === null ? (
            <Banner tone="info" text="The AI provider declined this request, so nothing was drafted." />
          ) : (
            <>
              <Badge variant="ai">AI draft — review before saving</Badge>
              {paragraphs(draft.notes).map((p) => <p key={p}>{p}</p>)}
              {!draft.valid && (
                <Banner tone="warn" text={`The draft has ${draft.errors.length} issue${draft.errors.length === 1 ? "" : "s"} after ${draft.attempts} attempt${draft.attempts === 1 ? "" : "s"}. Fix them in the form after loading.`} />
              )}
              {draft.errors.length > 0 && (
                <ul aria-label="Draft issues">{draft.errors.map((e) => <li key={`${e.path}:${e.message}`}><code>{e.path}</code> {e.message}</li>)}</ul>
              )}
              <Button onClick={() => { onLoad(draft.dsl_json as Record<string, unknown>); setLoaded(true); }} disabled={loaded}>
                {loaded ? "Loaded into the editor" : "Load into editor"}
              </Button>
            </>
          )}
          <p className="ui-field-hint">{callUsageLine(draft.usage)}</p>
        </section>
      )}
    </div>
  );
}
