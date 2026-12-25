import { useEffect, useState, type FormEvent } from "react";
import { estimateFxCosts, listFxPairs, sizeFxPosition, type FxCostResult, type FxPair, type FxSizeRequest, type FxSizeResult } from "../../api/fx";
import { errorText } from "../../lib/connections";
import { formatMoney } from "../../lib/format";
import { EMPTY_COSTS, costFields, costProblems, isSynthetic, money, sizeProblems, type CostForm, type Problems, type SizeForm } from "../../lib/fx";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { FxCostInputs } from "./FxCostInputs";
import { FxBrokerTools } from "./FxBrokerTools";
import { SourceSwitch } from "./FxBrokerSource";
import { useBrokerConnections, useFxSource } from "./useBrokerSource";
import { FxHeader, PairSelect } from "./FxHeader";

const DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;

/** Forex calculators: broker symbols when a connection exists, the built-in pairs as an offline sample. */
export function FxToolsScreen({ userId = null }: { userId?: string | null }) {
  const { connections } = useBrokerConnections();
  const { source, setSource, connectionId, setConnectionId } = useFxSource(connections, userId);
  if (connections === null) return <p className="ui-field-hint" role="status">Loading...</p>;
  if (connections.length === 0) return <SampleTools />;
  const connection = connections.find((c) => c.id === connectionId) ?? connections[0];
  return (
    <div className="fx-page">
      <FxHeader title="Forex calculators" text="Work out a position size and what a trade would cost." />
      <SourceSwitch connections={connections} source={source} onSource={setSource} connectionId={connectionId} onConnection={setConnectionId} />
      {source === "broker" ? <FxBrokerTools key={connection.id} connection={connection} /> : <SampleTools headless />}
    </div>
  );
}

/** Forex calculators (B-24): position size from risk and stop, and the cost of one round trip. */
function SampleTools({ headless = false }: { headless?: boolean }) {
  const [pairs, setPairs] = useState<FxPair[] | null>(null);
  const [pairId, setPairId] = useState("");
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    listFxPairs()
      .then((body) => {
        setPairs(body.items);
        setPairId(body.items[0]?.instrument_id ?? "");
      })
      .catch((err) => setLoadError(errorText(err)));
  }, []);

  return (
    <div className={headless ? "fx-sample" : "fx-page"}>
      {!headless && <FxHeader title="Forex calculators" text="Work out a position size and what a trade would cost." />}
      {loadError !== "" && <Banner tone="danger" text={loadError} />}
      {pairs === null && loadError === "" && <p className="ui-field-hint" role="status">Loading pairs...</p>}
      {pairs !== null && pairs.length === 0 && <Banner tone="info" text="No Forex pairs exist yet. Create them from Forex → Pairs and chart." />}
      {pairs !== null && pairs.length > 0 && (
        <>
          <div className="fx-form"><PairSelect pairs={pairs} value={pairId} onChange={setPairId} /></div>
          <SizeCalculator pairId={pairId} />
          <CostCalculator pairId={pairId} />
        </>
      )}
    </div>
  );
}

function SizeCalculator({ pairId }: { pairId: string }) {
  const [form, setForm] = useState<SizeForm>({ equity: "", riskPercent: "1", stopPips: "", currency: "USD", leverage: "30", maxLots: "" });
  const [problems, setProblems] = useState<Problems>({});
  const [result, setResult] = useState<FxSizeResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (key: keyof SizeForm) => (value: string) => setForm((f) => ({ ...f, [key]: key === "currency" ? value.toUpperCase() : value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = sizeProblems(form);
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    const body: FxSizeRequest = {
      instrument_id: pairId, equity: form.equity.trim(), risk_percent: form.riskPercent.trim(), stop_pips: form.stopPips.trim(), account_currency: form.currency.trim(),
    };
    if (form.leverage.trim() !== "") body.leverage = form.leverage.trim();
    if (form.maxLots.trim() !== "") body.max_lots = form.maxLots.trim();
    setBusy(true);
    setError("");
    try {
      setResult(await sizeFxPosition(body));
    } catch (err) {
      setResult(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="fx-card" aria-label="Position size">
      <h3>Position size</h3>
      <p className="ui-field-hint">The size is rounded down to 0.01 lots, so the loss at the stop is never more than you asked for.</p>
      <form className="fx-form" onSubmit={(e) => void submit(e)} noValidate>
        <FormField label="Account equity" value={form.equity} onValueChange={set("equity")} inputMode="decimal" error={problems.equity} />
        <FormField label="Account currency" value={form.currency} onValueChange={set("currency")} maxLength={3} error={problems.currency} />
        <FormField label="Risk percent" value={form.riskPercent} onValueChange={set("riskPercent")} inputMode="decimal" hint="Share of equity lost if the stop is hit" error={problems.riskPercent} />
        <FormField label="Stop distance (pips)" value={form.stopPips} onValueChange={set("stopPips")} inputMode="decimal" error={problems.stopPips} />
        <FormField label="Leverage" value={form.leverage} onValueChange={set("leverage")} inputMode="decimal" hint="Used for the margin figure only" error={problems.leverage} />
        <FormField label="Largest size (lots)" value={form.maxLots} onValueChange={set("maxLots")} inputMode="decimal" hint="Optional cap" error={problems.maxLots} />
        <div className="fx-actions"><Button type="submit" variant="primary" busy={busy} busyLabel="Working...">Calculate size</Button></div>
      </form>
      {error !== "" && <Banner tone="danger" text={error} />}
      {result && (
        <div className="fx-result" role="region" aria-label="Size result">
          {isSynthetic(result.data_source) && <Banner tone="warn" text="Conversion uses SYNTHETIC prices, not real market rates." />}
          {result.too_small && <Banner tone="warn" text="The account is too small for this stop: the size comes out below 0.01 lots." />}
          <div className="ui-kpi-grid">
            <KpiCard label="Size" value={`${formatMoney(result.lots)} lots`} context={`${Number(result.units).toLocaleString("en-US")} units of ${result.symbol.slice(0, 3)}`} />
            <KpiCard label="Loss at the stop" value={money(result.risk_amount, result.account_currency)} context={`You asked for ${money(result.risk_asked, result.account_currency)}`} />
            <KpiCard label="One pip, one lot" value={money(result.pip_value_per_lot, result.account_currency)} context={`Stop ${result.stop_pips} pips`} />
            <KpiCard label="Margin" value={result.margin === null ? "--" : money(result.margin, result.account_currency)} context={`Position value ${money(result.notional, result.account_currency)}`} />
          </div>
          <p className="ui-field-hint">Rates used: {Object.entries(result.rates_used).map(([pair, rate]) => `${pair} ${rate}`).join(" · ")}</p>
        </div>
      )}
    </section>
  );
}

function CostCalculator({ pairId }: { pairId: string }) {
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [lots, setLots] = useState("1");
  const [entry, setEntry] = useState("");
  const [exit, setExit] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [costs, setCosts] = useState<CostForm>(EMPTY_COSTS);
  const [problems, setProblems] = useState<Problems>({});
  const [result, setResult] = useState<FxCostResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found: Problems = costProblems(costs);
    if (!/^\d+(\.\d+)?$/.test(lots.trim()) || /^0+(\.0+)?$/.test(lots.trim())) found.lots = "Lots must be more than 0.";
    if (!DATETIME_RE.test(entry)) found.entry = "Choose the entry time.";
    if (!DATETIME_RE.test(exit)) found.exit = "Choose the exit time.";
    if (!found.entry && !found.exit && exit < entry) found.exit = "The exit must not be before the entry.";
    if (!/^[A-Z]{3}$/.test(currency.trim())) found.currency = "Use a 3-letter currency code, for example USD or INR.";
    setProblems(found);
    if (Object.keys(found).length > 0) return;
    setBusy(true);
    setError("");
    try {
      setResult(await estimateFxCosts({
        instrument_id: pairId, side, lots: lots.trim(), entry_ts: `${entry}:00Z`, exit_ts: `${exit}:00Z`, account_currency: currency.trim(), model: costFields(costs),
      }));
    } catch (err) {
      setResult(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const rows = result ? [
    { key: "spread", label: "Spread", value: result.costs.spread, note: `${result.spread_pips_used} pips, inside the fill prices` },
    { key: "slippage", label: "Slippage", value: result.costs.slippage, note: "inside the fill prices" },
    { key: "commission", label: "Commission", value: result.costs.commission, note: "both sides" },
    { key: "swap", label: "Swap", value: result.costs.swap, note: `${result.costs.nights} night${result.costs.nights === 1 ? "" : "s"}; negative is a credit` },
    { key: "total", label: "Total", value: result.costs.total, note: "everything above" },
  ] : [];

  return (
    <section className="fx-card" aria-label="Trade cost">
      <h3>Trade cost</h3>
      <p className="ui-field-hint">Cost of one round trip at the pair's typical spread. Times are UTC. Wednesday's rollover counts three nights.</p>
      <form className="fx-form" onSubmit={(e) => void submit(e)} noValidate>
        <SelectField label="Side" value={side} onValueChange={(v) => setSide(v as "BUY" | "SELL")} options={[{ value: "BUY", label: "Buy (long)" }, { value: "SELL", label: "Sell (short)" }]} />
        <FormField label="Lots" value={lots} onValueChange={setLots} inputMode="decimal" error={problems.lots} />
        <FormField label="Entry time (UTC)" type="datetime-local" value={entry} onValueChange={setEntry} error={problems.entry} />
        <FormField label="Exit time (UTC)" type="datetime-local" value={exit} onValueChange={setExit} error={problems.exit} />
        <FormField label="Show costs in" value={currency} onValueChange={(v) => setCurrency(v.toUpperCase())} maxLength={3} error={problems.currency} />
        <FxCostInputs value={costs} onChange={setCosts} problems={problems} />
        <div className="fx-actions"><Button type="submit" variant="primary" busy={busy} busyLabel="Working...">Estimate cost</Button></div>
      </form>
      {error !== "" && <Banner tone="danger" text={error} />}
      {result && (
        <DataTable label="Cost estimate" dense rows={rows} rowKey={(r) => r.key} columns={[
          { key: "label", label: "Cost", render: (r) => r.label },
          { key: "value", label: result.account_currency, numeric: true, render: (r) => money(r.value, result.account_currency) },
          { key: "note", label: "Note", render: (r) => r.note },
        ]} />
      )}
    </section>
  );
}
