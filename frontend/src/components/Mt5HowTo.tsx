import { BRIDGE_FILE, HOW_TO_STEPS } from "../lib/mt5";

/** The owner steps of docs/29 section 8. */
export function Mt5HowTo() {
  return (
    <section className="ui-card mt5-howto" aria-label="How to connect">
      <h3>How to connect</h3>
      <ol>
        {HOW_TO_STEPS.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <p className="ui-field-hint">The bridge program is <code>{BRIDGE_FILE}</code>. The MT5 login and password stay in MT5; the app never sees them.</p>
    </section>
  );
}
