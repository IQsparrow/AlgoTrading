import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import {
  closeAllMt5, createMt5Order, getMt5Symbol,
  type Mt5Connection, type Mt5Order, type Mt5OrderRecord, type Mt5OrderRequest, type Mt5Position, type Mt5Symbol,
} from "../../api/mt5";
import { closeProblem, trim } from "../../lib/mt5Orders";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { FormField } from "../ui/FormField";

/** What the account panel can do to the account, one at a time. Each ends in an order the app checks first. */
export type Action =
  | { kind: "stops"; position: Mt5Position }
  | { kind: "close"; position: Mt5Position }
  | { kind: "edit"; order: Mt5Order }
  | { kind: "cancel"; order: Mt5Order }
  | { kind: "close-all" };

const isPrice = (text: string) => /^\d+(\.\d+)?$/.test(text.trim());

interface Props {
  connection: Mt5Connection;
  action: Action;
  onDone: (order: Mt5OrderRecord) => void;
  onClose: () => void;
}

/** The small form (or confirm) for one action. Prices stay as typed text and go to the server as strings. */
export function Mt5ActionForm({ connection, action, onDone, onClose }: Props) {
  const [symbol, setSymbol] = useState<Mt5Symbol | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const name = action.kind === "close-all" ? "" : action.kind === "edit" || action.kind === "cancel" ? action.order.symbol : action.position.symbol;
  const key = action.kind === "close-all" ? "all" : action.kind === "edit" || action.kind === "cancel" ? `o${action.order.ticket}` : `p${action.position.ticket}`;

  useEffect(() => {
    setError("");
    if (name === "") return;
    let active = true;
    getMt5Symbol(connection.id, name).then((s) => active && setSymbol(s)).catch((err) => active && setError(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [connection.id, name, key]);

  async function send(body: Mt5OrderRequest) {
    setBusy(true);
    setError("");
    try {
      onDone(await createMt5Order(connection.id, body));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function sendAll() {
    setBusy(true);
    setError("");
    try {
      const done = await closeAllMt5(connection.id);
      if (done.items.length === 0) setError("There are no open positions to close and no resting orders to cancel.");
      else onDone(done.items[done.items.length - 1]);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (action.kind === "close-all") {
    return (
      <ConfirmDialog open title="Close all positions?" confirmLabel="Close all" busy={busy} onConfirm={() => void sendAll()} onClose={onClose}
        consequence="One close order is made for every open position, and one cancel for every resting order this app placed. The app checks each first. Orders you placed in the terminal are left alone. This is a demo account.">
        {error !== "" && <Banner tone="danger" text={error} />}
      </ConfirmDialog>
    );
  }
  if (action.kind === "cancel") {
    return (
      <ConfirmDialog open title={`Cancel pending order ${action.order.ticket}?`} confirmLabel="Cancel the order" busy={busy}
        onConfirm={() => void send({ action: "cancel_order", order_ticket: action.order.ticket })} onClose={onClose}
        consequence={`The ${action.order.type.replace(/_/g, " ")} ${action.order.symbol} for ${trim(action.order.volume)} lots at ${action.order.price} is removed.`}>
        {error !== "" && <Banner tone="danger" text={error} />}
      </ConfirmDialog>
    );
  }
  if (action.kind === "close") return <CloseForm key={key} position={action.position} symbol={symbol} busy={busy} error={error} onSend={send} onClose={onClose} />;
  if (action.kind === "stops") return <StopsForm key={key} item={action.position} kind="position" busy={busy} error={error} onSend={send} onClose={onClose} />;
  return <StopsForm key={key} item={action.order} kind="order" busy={busy} error={error} onSend={send} onClose={onClose} />;
}

function CloseForm({ position, symbol, busy, error, onSend, onClose }: {
  position: Mt5Position; symbol: Mt5Symbol | null; busy: boolean; error: string; onSend: (b: Mt5OrderRequest) => Promise<void>; onClose: () => void;
}) {
  const [lots, setLots] = useState(trim(position.volume));
  const [confirm, setConfirm] = useState(false);
  const problem = symbol ? closeProblem(symbol, position.volume, lots) : "Reading the symbol's settings...";
  const partial = trim(lots) !== trim(position.volume);
  return (
    <div className="mt5-action" role="group" aria-label={`Close position ${position.ticket}`}>
      <h4>Close position {position.ticket} <span className="ui-field-hint">{position.side.toUpperCase()} {trim(position.volume)} {position.symbol}</span></h4>
      <FormField label="Lots to close" value={lots} onValueChange={setLots} inputMode="decimal" error={problem === "" ? undefined : problem}
        hint={partial ? "A part close: the rest stays open." : "The whole position."} />
      {error !== "" && <Banner tone="danger" text={error} />}
      <div className="mt5-confirm-actions">
        <Button onClick={onClose} disabled={busy}>Back</Button>
        <Button variant="danger" disabled={problem !== ""} onClick={() => setConfirm(true)}>{partial ? "Part close" : "Close position"}</Button>
      </div>
      <ConfirmDialog open={confirm} title={partial ? "Close part of the position?" : "Close the position?"} confirmLabel="Close" busy={busy}
        consequence={`${partial ? `${trim(lots)} of ${trim(position.volume)} lots` : `All ${trim(position.volume)} lots`} of ${position.symbol} (profit now ${position.profit}) will be closed at the market price. This is a demo account.`}
        onConfirm={() => void onSend({ action: "close_position", position_ticket: position.ticket, volume: trim(lots) })} onClose={() => setConfirm(false)} />
    </div>
  );
}

/** Change the stops of a position, or the price and stops of a pending order. A stop of 0 removes it. */
function StopsForm({ item, kind, busy, error, onSend, onClose }: {
  item: Mt5Position | Mt5Order; kind: "position" | "order"; busy: boolean; error: string; onSend: (b: Mt5OrderRequest) => Promise<void>; onClose: () => void;
}) {
  const [price, setPrice] = useState(kind === "order" ? (item as Mt5Order).price : "");
  const [sl, setSl] = useState(Number(item.sl) === 0 ? "" : item.sl);
  const [tp, setTp] = useState(Number(item.tp) === 0 ? "" : item.tp);
  const current = (value: string) => (Number(value) === 0 ? "" : value.trim());
  const entered = (text: string) => (text.trim() === "" ? "0" : text.trim());
  const problems: string[] = [];
  if (kind === "order" && !isPrice(price)) problems.push("Enter the order price.");
  for (const [label, text] of [["stop loss", sl], ["take profit", tp]] as const) {
    if (text.trim() !== "" && !isPrice(text)) problems.push(`The ${label} is not a number.`);
  }
  const changed = (kind === "order" && price.trim() !== (item as Mt5Order).price) || current(sl) !== current(item.sl) || current(tp) !== current(item.tp);
  if (!changed) problems.push("Nothing has changed.");
  const label = kind === "position" ? `position ${item.ticket}` : `pending order ${item.ticket}`;

  function submit() {
    const body: Mt5OrderRequest = kind === "position"
      ? { action: "modify_position", position_ticket: item.ticket }
      : { action: "modify_order", order_ticket: item.ticket };
    if (kind === "order" && price.trim() !== (item as Mt5Order).price) body.price = price.trim();
    if (current(sl) !== current(item.sl)) body.sl = entered(sl);
    if (current(tp) !== current(item.tp)) body.tp = entered(tp);
    void onSend(body);
  }

  return (
    <div className="mt5-action" role="group" aria-label={`Change ${label}`}>
      <h4>Change {label} <span className="ui-field-hint">{item.symbol}</span></h4>
      {kind === "order" && <FormField label="Order price" value={price} onValueChange={setPrice} inputMode="decimal" />}
      <FormField label="Stop loss (price)" value={sl} onValueChange={setSl} inputMode="decimal" hint="Blank removes it" />
      <FormField label="Take profit (price)" value={tp} onValueChange={setTp} inputMode="decimal" hint="Blank removes it" />
      {error !== "" && <Banner tone="danger" text={error} />}
      {problems.length > 0 && <p className="ui-field-hint" role="status">{problems[0]}</p>}
      <div className="mt5-confirm-actions">
        <Button onClick={onClose} disabled={busy}>Back</Button>
        <Button variant="primary" busy={busy} busyLabel="Sending..." disabled={problems.length > 0} onClick={submit}>Apply</Button>
      </div>
    </div>
  );
}
