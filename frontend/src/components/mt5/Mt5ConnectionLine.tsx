import type { Mt5Connection } from "../../api/mt5";
import { demoText, lastSeenText, stateLabel, stateVariant } from "../../lib/mt5";
import { Badge } from "../ui/Badge";

/** Connection state, the account line and the DEMO badge, shown on the markets screen and the chart. */
export function Mt5ConnectionLine({ connection: c }: { connection: Mt5Connection }) {
  const demo = demoText(c);
  // Before the bridge ever checks in there is nothing to report: one quiet line, not four empty facts.
  if (c.account == null && c.last_seen_at == null) {
    return (
      <div className="mt5-line" aria-label="Connection status">
        <Badge variant={stateVariant(c.state)}>{stateLabel(c.state)}</Badge>
        <span className="ui-field-hint">Waiting for the bridge to check in. The account appears here when it does.</span>
      </div>
    );
  }
  return (
    <div className="mt5-line" aria-label="Connection status">
      <Badge variant={stateVariant(c.state)}>{stateLabel(c.state)}</Badge>
      <Badge variant={demo.variant}>{c.is_demo === true ? "DEMO" : demo.text}</Badge>
      {c.account ? (
        <span className="ui-field-hint">{c.account.login} · {c.account.server} · {c.account.currency} · 1:{c.account.leverage}</span>
      ) : (
        <span className="ui-field-hint">Account not reported yet</span>
      )}
      <span className="ui-field-hint">Last seen {lastSeenText(c.last_seen_at)}</span>
    </div>
  );
}
