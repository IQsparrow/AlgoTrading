import type { ReactNode } from "react";
import type { Evidence, FlowAnalysis } from "../../api/orderflowAnalysis";
import { Banner } from "../ui/Banner";

/** A checked answer of the AI with the figures behind each sentence, or why it is not shown. `children`: what the app adds about the data. */
export function AiAnswer({ result, children }: { result: Pick<FlowAnalysis, "outcome" | "answer" | "problems" | "facts" | "data_source">; children?: ReactNode }) {
  const { answer } = result;
  const facts = new Map(result.facts.map((f) => [f.id, f]));
  const evidence = (list: Evidence[]) => (
    <ul className="of-evidence">
      {list.map((item) => (
        <li key={item.text}>
          {item.text}
          <ul aria-label="Figures behind it">
            {item.facts.map((id) => facts.get(id)).filter((f) => f !== undefined).map((f) => <li key={f.id}>{`${f.label}: ${f.value ?? f.why}`}</li>)}
          </ul>
        </li>
      ))}
    </ul>
  );
  if (result.outcome === "refused") return <Banner tone="info" text="The AI provider declined this request, so there is no commentary." />;
  if (answer === null) {
    return (
      <>
        <Banner tone="warn" text="The AI's answer did not pass the app's check, so it is not shown. You can ask again." />
        <ul className="of-evidence">{result.problems.map((p) => <li key={p}>{p}</li>)}</ul>
      </>
    );
  }
  return (
    <div className="of-answer">
      <h4>Observation</h4>
      <p>{answer.observation}</p>
      <h4>What supports it</h4>
      {evidence(answer.supporting_evidence)}
      <h4>What speaks against it</h4>
      {answer.conflicting_evidence.length === 0 ? <p>The AI named no conflicting figure.</p> : evidence(answer.conflicting_evidence)}
      <h4>Uncertainty</h4>
      <p>{answer.uncertainty}</p>
      <h4>One possible reading, to examine</h4>
      <p>{answer.possible_interpretation}</p>
      {answer.research_ideas.length > 0 && (
        <>
          <h4>Ideas to test on recorded data</h4>
          <ul className="of-evidence">{answer.research_ideas.map((idea) => <li key={idea}>{idea}</li>)}</ul>
        </>
      )}
      <h4>Data (from the app, not from the AI)</h4>
      <p>{result.data_source}</p>
      {children}
      <p className="ui-field-hint">Every number and time above was compared with the figures. The wording was not, and it can be wrong.</p>
    </div>
  );
}
