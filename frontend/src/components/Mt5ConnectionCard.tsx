import type { Mt5Connection } from "../api/mt5";
import { accountRows, demoText, lastSeenText, quoteText, stateLabel, stateVariant } from "../lib/mt5";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";

interface Props {
  connection: Mt5Connection;
  busy: boolean;
  onNewToken: () => void;
  onDelete: () => void;
}

/** One MT5 connection. Every value the terminal reported is shown as plain text, never as markup or a link. */
export function Mt5ConnectionCard({ connection: c, busy, onNewToken, onDelete }: Props) {
  const demo = demoText(c);
  const quote = c.quote ? quoteText(c.quote) : null;
  return (
    <article className="ui-card mt5-card" aria-label={`MT5 connection ${c.label}`}>
      <div className="mt5-card-head">
        <h3>{c.label}</h3>
        <div className="mt5-badges">
          <Badge variant={stateVariant(c.state)}>{stateLabel(c.state)}</Badge>
          <Badge variant={demo.variant}>{demo.text}</Badge>
        </div>
      </div>

      {c.is_demo === false && <Banner tone="danger" text={c.orders_note} />}

      <dl className="mt5-facts">
        <div><dt>Last seen</dt><dd>{lastSeenText(c.last_seen_at)}</dd></div>
        <div><dt>Bridge version</dt><dd>{c.bridge_version === "" ? "--" : c.bridge_version}</dd></div>
        {c.account === null ? (
          <div><dt>Account</dt><dd>Not reported yet</dd></div>
        ) : (
          accountRows(c.account).map((row) => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)
        )}
        <div>
          <dt>Latest quote</dt>
          <dd>{quote ? <span className="mt5-quote"><strong>{quote.symbol}</strong> bid {quote.bid} · ask {quote.ask}</span> : "No quote yet"}</dd>
        </div>
      </dl>

      {c.is_demo !== false && <p className="ui-field-hint mt5-orders">{c.orders_note}</p>}

      <div className="connections-actions">
        <Button onClick={onNewToken} disabled={busy}>New token</Button>
        <Button variant="danger" onClick={onDelete} disabled={busy}>Delete</Button>
      </div>
    </article>
  );
}
