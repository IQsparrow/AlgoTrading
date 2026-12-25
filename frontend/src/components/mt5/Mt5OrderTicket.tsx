import { useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import { createMt5Order, type Mt5Connection, type Mt5OrderRecord, type Mt5Risk, type Mt5Symbol } from "../../api/mt5";
import { formatMoney } from "../../lib/format";
import { EMPTY_TICKET, pointsBetween, ticketNumbers, ticketProblems, ticketRequest, trim, type OrderKind, type Side, type StopMode, type TicketInput } from "../../lib/mt5Orders";
import { Badge } from "../ui/Badge";
import { accountKind } from "../../lib/mt5";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { OrderStatusLine } from "./Mt5OrdersLog";
import type { OrdersLog } from "./useMt5Orders";

interface Props {
  connection: Mt5Connection;
  symbol: Mt5Symbol | null;
  bid: string | null;
  ask: string | null;
  watched: boolean;
  risk: Mt5Risk | null;
  log: OrdersLog;
  onWatch?: () => void;
  /** Called after the app has stored the order (queued or rejected). */
  onPlaced?: (order: Mt5OrderRecord) => void;
}

const KINDS: { value: OrderKind; label: string }[] = [
  { value: "market", label: "Market" },
  { value: "limit", label: "Limit" },
  { value: "stop", label: "Stop" },
];

function StopField({ label, mode, value, onValue, error }: { label: string; mode: StopMode; value: string; onValue: (v: string) => void; error?: string }) {
  return <FormField label={`${label} ${mode === "price" ? "(price)" : "(points away)"}`} value={value} onValueChange={onValue} inputMode="decimal" error={error} />;
}

function ModeSwitch({ label, mode, onMode }: { label: string; mode: StopMode; onMode: (m: StopMode) => void }) {
  return (
    <div className="mt5-stop">
      <span className="ui-field-hint">{label} entered</span>
      <div className="chip-row" role="group" aria-label={`${label} entered as`}>
        {(["price", "points"] as const).map((m) => (
          <Button key={m} className={`chip${mode === m ? " active" : ""}`} aria-pressed={mode === m} onClick={() => onMode(m)}>{m === "price" ? "By price" : "By distance"}</Button>
        ))}
      </div>
    </div>
  );
}

/**
 * The order ticket (docs/29 section 12): a buy or sell, market, limit or stop, lots, stop loss and take profit
 * by price or by distance, then a confirm step with what the order is worth. DEMO accounts only: when the app
 * will not queue an order the submit button is disabled and says why. The server checks everything again.
 */
export function Mt5OrderTicket({ connection, symbol, bid, ask, watched, risk, log, onWatch, onPlaced }: Props) {
  const [input, setInput] = useState<TicketInput>(EMPTY_TICKET);
  const [step, setStep] = useState<"form" | "confirm">("form");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [placed, setPlaced] = useState<Mt5OrderRecord | null>(null);
  const set = (patch: Partial<TicketInput>) => setInput((prev) => ({ ...prev, ...patch }));
  // Take profit and the price-or-distance choice are extras: collapsed until wanted, open while one of them is set.
  const [moreOpen, setMoreOpen] = useState(false);
  const extrasSet = input.tp.trim() !== "" || input.slMode === "points" || input.tpMode === "points";

  const ctx = useMemo(() => (symbol ? { symbol, bid, ask, risk, connection } : null), [symbol, bid, ask, risk, connection]);
  const problems = useMemo(() => (ctx ? ticketProblems(input, ctx) : ["Choose a symbol first."]), [input, ctx]);
  const numbers = useMemo(() => (ctx ? ticketNumbers(input, ctx) : null), [input, ctx]);
  const currency = connection.account?.currency ?? "";
  const reason = problems[0] ?? "";

  async function send() {
    if (!ctx || problems.length > 0) return;
    setSending(true);
    setError("");
    try {
      const stored = await createMt5Order(connection.id, ticketRequest(input, ctx));
      setPlaced(stored);
      setStep("form");
      onPlaced?.(stored);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSending(false);
    }
  }

  const live = placed ? log.items?.find((o) => o.id === placed.id) ?? placed : null;
  const slPoints = numbers?.entry && numbers.slPrice && symbol ? pointsBetween(numbers.entry, numbers.slPrice, symbol) : null;
  const tpPoints = numbers?.entry && numbers.tpPrice && symbol ? pointsBetween(numbers.entry, numbers.tpPrice, symbol) : null;

  return (
    <section className="ui-card mt5-ticket" aria-label="Order ticket">
      <h3>
        Order ticket {symbol && <span className="ui-field-hint">{symbol.name}</span>}{" "}
        <Badge variant={accountKind(connection.is_demo).variant}>{accountKind(connection.is_demo).text}</Badge>
      </h3>
      {!connection.orders_allowed && <InlineNote tone="warn" text={connection.orders_note || "Orders are not allowed on this connection."} />}

      {symbol === null ? (
        <p className="ui-field-hint">Choose a symbol to place an order.</p>
      ) : step === "form" ? (
        <form className="mt5-ticket-form" onSubmit={(e) => { e.preventDefault(); if (problems.length === 0) setStep("confirm"); }} noValidate>
          <div className="mt5-quote-line" aria-label="Live price">
            <span>Bid {bid ?? "--"}</span><span>Ask {ask ?? "--"}</span>
            {!watched && onWatch && <Button variant="ghost" onClick={onWatch}>Watch for a live price</Button>}
          </div>
          <div className="chip-row" role="group" aria-label="Side">
            {(["buy", "sell"] as Side[]).map((s) => (
              <Button key={s} className={`chip mt5-side-${s}${input.side === s ? " active" : ""}`} aria-pressed={input.side === s} onClick={() => set({ side: s })}>{s === "buy" ? "Buy" : "Sell"}</Button>
            ))}
          </div>
          <SelectField label="Order type" value={input.kind} onValueChange={(v) => set({ kind: v as OrderKind })} options={KINDS} />
          <FormField label="Lots" value={input.lots} onValueChange={(v) => set({ lots: v })} inputMode="decimal"
            hint={`Min ${trim(symbol.volume_min)}, step ${trim(symbol.volume_step)}, max ${trim(symbol.volume_max)}${risk ? `; your limit ${trim(risk.max_lots_per_order)}` : ""}`} />
          {input.kind !== "market" && <FormField label="Price" value={input.price} onValueChange={(v) => set({ price: v })} inputMode="decimal" hint={`${symbol.digits} decimals`} />}
          <StopField label="Stop loss" mode={input.slMode} value={input.sl} onValue={(v) => set({ sl: v })} />
          <details className="ui-more" open={moreOpen || extrasSet} onToggle={(e) => setMoreOpen(e.currentTarget.open)}>
            <summary>{input.tp.trim() !== "" ? `Take profit ${input.tp}` : "Take profit and stop entry"}</summary>
            <div className="ui-more-body">
              <StopField label="Take profit" mode={input.tpMode} value={input.tp} onValue={(v) => set({ tp: v })} />
              <ModeSwitch label="Stop loss" mode={input.slMode} onMode={(m) => set({ slMode: m, sl: "" })} />
              <ModeSwitch label="Take profit" mode={input.tpMode} onMode={(m) => set({ tpMode: m, tp: "" })} />
            </div>
          </details>

          {numbers && (
            <dl className="mt5-ticket-numbers" aria-label="What this order is worth">
              <div><dt>Value per point</dt><dd>{numbers.valuePerPoint === null ? "--" : `${numbers.valuePerPoint} ${currency}`}</dd></div>
              {numbers.lossAtStop !== null && <div><dt>Loss at the stop</dt><dd className="ui-value-down">{formatMoney(numbers.lossAtStop, 2)} {currency}</dd></div>}
              {numbers.profitAtTarget !== null && <div><dt>Profit at the target</dt><dd className="ui-value-up">{formatMoney(numbers.profitAtTarget, 2)} {currency}</dd></div>}
            </dl>
          )}
          {reason !== "" && <p className="ui-field-hint mt5-ticket-reason" role="status">Cannot send yet: {reason}</p>}
          <Button type="submit" variant="primary" disabled={problems.length > 0} title={reason !== "" ? reason : undefined}>Review order</Button>
        </form>
      ) : (
        ctx && numbers && (
          <div className="mt5-confirm" role="group" aria-label="Confirm the order">
            <p className="mt5-confirm-head">
              <strong>{input.side.toUpperCase()} {trim(input.lots)} lots {symbol.name}</strong>{" "}
              {input.kind === "market" ? `at market (about ${numbers.entry})` : `${input.kind} at ${numbers.entry}`}
            </p>
            <dl className="mt5-ticket-numbers">
              <div><dt>Lots</dt><dd>{trim(input.lots)}</dd></div>
              <div><dt>Value per point</dt><dd>{numbers.valuePerPoint ?? "--"} {currency}</dd></div>
              <div><dt>Stop loss</dt><dd>{numbers.slPrice ?? "none"}{slPoints !== null ? ` (${slPoints} points)` : ""}</dd></div>
              <div><dt>Loss at the stop</dt><dd className="ui-value-down">{numbers.lossAtStop === null ? "--" : `${formatMoney(numbers.lossAtStop, 2)} ${currency}`}</dd></div>
              <div><dt>Take profit</dt><dd>{numbers.tpPrice ?? "none"}{tpPoints !== null ? ` (${tpPoints} points)` : ""}</dd></div>
              <div><dt>Profit at the target</dt><dd className="ui-value-up">{numbers.profitAtTarget === null ? "--" : `${formatMoney(numbers.profitAtTarget, 2)} ${currency}`}</dd></div>
              <div><dt>Margin needed</dt><dd>{numbers.margin.amount === null ? "--" : `${formatMoney(numbers.margin.amount, 2)} ${currency}`}</dd></div>
            </dl>
            <p className="ui-field-hint">{numbers.margin.note}</p>
            <p className="ui-field-hint">This is a <strong>demo</strong> account. The app checks the order again, then the bridge sends it. It is dropped if it cannot be sent within 5 seconds.</p>
            {error !== "" && <Banner tone="danger" text={error} />}
            <div className="mt5-confirm-actions">
              <Button onClick={() => setStep("form")} disabled={sending}>Back</Button>
              <Button variant="primary" busy={sending} busyLabel="Sending..." onClick={() => void send()}>Send order (demo)</Button>
            </div>
          </div>
        )
      )}
      {error !== "" && step === "form" && <Banner tone="danger" text={error} />}
      {live && <OrderStatusLine order={live} />}
    </section>
  );
}
