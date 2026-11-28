import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { testTelegramParse, type ParseTest, type TelegramRules } from "../../api/telegram";
import { AI_PARSE_WARNING, TEST_NOTE, WORD_LISTS, outcomeBadge, rulesProblem, testSummary } from "../../lib/telegram";
import { Badge } from "../ui/Badge";
import { TextAreaField } from "../ui/TextAreaField";
import { WordListField } from "./WordListField";

const TEST_DELAY_MS = 400;

interface Props {
  rules: TelegramRules;
  onChange: (next: TelegramRules) => void;
  aiConfigured: boolean;
  disabled?: boolean;
}

/** Keyword lists and switches for one link, with a box that tests a sample message against them. */
export function RulesEditor({ rules, onChange, aiConfigured, disabled }: Props) {
  const [sample, setSample] = useState("");
  const [result, setResult] = useState<ParseTest | null>(null);
  const [testError, setTestError] = useState("");
  const problem = rulesProblem(rules);
  const set = <K extends keyof TelegramRules>(key: K, value: TelegramRules[K]) => onChange({ ...rules, [key]: value });

  // Each change re-runs the dry run after a short pause. The route creates nothing.
  useEffect(() => {
    const text = sample.trim();
    if (text === "" || problem !== null) {
      setResult(null);
      setTestError("");
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      testTelegramParse({ text, rules })
        .then((next) => { if (active) { setResult(next); setTestError(""); } })
        .catch((err: unknown) => { if (active) { setResult(null); setTestError(errorMessage(err)); } });
    }, TEST_DELAY_MS);
    return () => { active = false; window.clearTimeout(timer); };
  }, [sample, rules, problem]);

  return (
    <div className="tg-rules">
      {WORD_LISTS.map((list) => (
        <WordListField key={list.key} label={list.label} hint={list.hint} words={rules[list.key]} disabled={disabled}
          onChange={(next) => set(list.key, next)} />
      ))}
      <label className="rates-check">
        <input type="checkbox" checked={rules.count_edited} disabled={disabled} onChange={(e) => set("count_edited", e.target.checked)} /> Count edited messages
      </label>
      <label className="rates-check">
        <input type="checkbox" checked={rules.count_forwarded} disabled={disabled} onChange={(e) => set("count_forwarded", e.target.checked)} /> Count forwarded messages
      </label>
      <label className="rates-check">
        <input type="checkbox" checked={rules.ai_parse} disabled={disabled || (!aiConfigured && !rules.ai_parse)} onChange={(e) => set("ai_parse", e.target.checked)} /> Ask the AI when no keyword matches
      </label>
      <p className="ui-field-hint">{AI_PARSE_WARNING}{!aiConfigured ? " No AI provider is set up, so this is off." : ""}</p>
      {problem !== null && <p className="ui-field-error" role="alert">{problem}</p>}

      <section className="tg-test" aria-label="Message test">
        <TextAreaField label="Test a message" value={sample} onValueChange={setSample} hint={TEST_NOTE} maxLength={2000} />
        {sample.trim() !== "" && problem !== null && <p className="ui-field-hint">Add a keyword to test a message.</p>}
        {testError !== "" && <p className="ui-field-error" role="alert">{testError}</p>}
        {result !== null && (
          <p className="tg-test-result" role="status">
            <Badge variant={outcomeBadge(result.would_create_signal ? "matched" : result.outcome)}>{result.would_create_signal ? "Would create a signal" : "No signal"}</Badge>{" "}
            {testSummary(result)} {result.detail} <strong>{TEST_NOTE}</strong>
          </p>
        )}
      </section>
    </div>
  );
}
