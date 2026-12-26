import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import type { HomeSummary } from "../api/home";
import { listStrategies } from "../api/strategies";
import { homeStartKey, startSteps } from "../lib/homeStart";
import type { HomeTarget } from "./HomeScreen";
import { Button } from "./ui/Button";

/** Shown on Home until something is running: what to do first, each step one click away. */
export function HomeStart({ summary, userId, onGo }: { summary: HomeSummary; userId: string | null; onGo: (target: HomeTarget) => void }) {
  const key = userId === null ? null : homeStartKey(userId, summary.market);
  const [hidden, setHidden] = useState(false);
  const [strategies, setStrategies] = useState<number | null>(null);
  const wanted = summary.automation.length === 0;

  useEffect(() => { setHidden(key !== null && window.localStorage.getItem(key) === "hidden"); }, [key]);
  useEffect(() => {
    if (!wanted) return;
    let live = true;
    listStrategies().then((list) => live && setStrategies(list.length)).catch(() => undefined); // the steps still show, without the tick
    return () => { live = false; };
  }, [wanted]);

  if (!wanted || hidden) return null;
  const steps = startSteps(summary, strategies);
  const next = steps.findIndex((step) => !step.done);
  return (
    <section className="ui-card home-start" aria-label="Get started">
      <div className="home-card-head">
        <h3>Get started</h3>
        <Button variant="ghost" onClick={() => { setHidden(true); if (key !== null) window.localStorage.setItem(key, "hidden"); }}>Hide</Button>
      </div>
      <ol className="home-steps">
        {steps.map((step, index) => (
          <li key={step.title} className={step.done ? "is-done" : index === next ? "is-next" : undefined}>
            <span className="home-step-mark" aria-hidden="true">{step.done ? <Check size={14} /> : index + 1}</span>
            <strong>{step.title}{step.done && <span className="sr-only"> (done)</span>}</strong>
            <span className="ui-field-hint">{step.detail}</span>
            <Button variant={index === next ? "primary" : "secondary"} onClick={() => onGo(step.target)}>{step.action}</Button>
          </li>
        ))}
      </ol>
    </section>
  );
}
