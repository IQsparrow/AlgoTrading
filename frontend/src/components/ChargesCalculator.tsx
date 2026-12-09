import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { getRatesFull, type RatesFull } from "../api/rates";
import { SEGMENT_LABELS, roundTripCharges, type ChargeSegment, type ChargesResult } from "../lib/charges";
import { formatIstDate } from "../lib/format";
import { inForceBanner } from "../lib/rates";
import { Banner } from "./ui/Banner";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";
import { HelpTip } from "./ui/HelpTip";
import { InlineNote } from "./ui/InlineNote";

const rupees = (value: number) => value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const POSITIVE = /^\d+(\.\d+)?$/;

/** Estimates the charges of a round trip from the rates in force (Settings > Charges and margin). */
export function ChargesCalculator({ onOpenRates }: { onOpenRates?: () => void }) {
  const [rates, setRates] = useState<RatesFull | null>(null);
  const [loadError, setLoadError] = useState("");
  const [segment, setSegment] = useState<ChargeSegment>("equity");
  const [buyPrice, setBuyPrice] = useState("");
  const [sellPrice, setSellPrice] = useState("");
  const [quantity, setQuantity] = useState("");
  const [shown, setShown] = useState(false);

  const load = useCallback(() => {
    setLoadError("");
    getRatesFull().then(setRates).catch((err: unknown) => setLoadError(`Could not load the rates: ${errorMessage(err)}`));
  }, []);
  useEffect(load, [load]);

  const problem = (text: string) => (POSITIVE.test(text.trim()) && Number(text) > 0 ? "" : "Enter a number above 0.");
  const invalid = problem(buyPrice) !== "" || problem(sellPrice) !== "" || problem(quantity) !== "";
  let result: ChargesResult | null = null;
  let calcError = "";
  if (shown && !invalid && rates !== null) {
    try {
      const qty = Number(quantity);
      result = roundTripCharges(rates.values, segment, Number(buyPrice) * qty, Number(sellPrice) * qty);
    } catch (err) {
      calcError = err instanceof Error ? err.message : "The charges could not be worked out.";
    }
  }
  const source = rates === null ? null : inForceBanner(rates);

  return (
    <section className="charges" aria-label="Charges calculator">
      <h2>Charges calculator</h2>
      {loadError !== "" && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: load }} />}
      {source !== null && rates !== null && (
        <InlineNote tone={source.tone} text={`Source: ${source.title}${rates.rate_set ? `, as of ${formatIstDate(rates.rates_as_of)}` : ""}.`}
          help={<HelpTip label="Rates">{source.text}</HelpTip>}
          action={onOpenRates ? { label: "Open rates", onClick: onOpenRates } : undefined} />
      )}
      <form className="charges-form" onSubmit={(event) => { event.preventDefault(); setShown(true); }}>
        <SelectField label="Segment" value={segment} onValueChange={(value) => { setSegment(value as ChargeSegment); setShown(false); }}
          options={(Object.keys(SEGMENT_LABELS) as ChargeSegment[]).map((id) => ({ value: id, label: SEGMENT_LABELS[id] }))} />
        <FormField label={segment === "opt" ? "Buy premium" : "Buy price"} inputMode="decimal" value={buyPrice} onValueChange={setBuyPrice} error={shown ? problem(buyPrice) : ""} />
        <FormField label={segment === "opt" ? "Sell premium" : "Sell price"} inputMode="decimal" value={sellPrice} onValueChange={setSellPrice} error={shown ? problem(sellPrice) : ""} />
        <FormField label="Quantity (units, not lots)" inputMode="numeric" value={quantity} onValueChange={setQuantity} error={shown ? problem(quantity) : ""} />
        <button type="submit" className="ui-button ui-button-primary" disabled={rates === null}>Calculate charges</button>
      </form>
      {calcError !== "" && <Banner tone="danger" text={calcError} />}
      {result !== null && (
        <table className="ui-table charges-result" aria-label="Charges">
          <thead><tr><th scope="col">Charge</th><th scope="col" className="ui-number">Buy leg</th><th scope="col" className="ui-number">Sell leg</th></tr></thead>
          <tbody>
            {([["Turnover", "turnover"], ["Brokerage", "brokerage"], ["STT", "stt"], ["Exchange charge", "exchange"], ["SEBI fee", "sebi"], ["Stamp duty", "stamp"], ["GST", "gst"], ["Total", "total"]] as const).map(([label, key]) => (
              <tr key={key}><th scope="row">{label}</th><td className="ui-number">{rupees(result.buy[key])}</td><td className="ui-number">{rupees(result.sell[key])}</td></tr>
            ))}
            <tr><th scope="row">Round-trip total</th><td className="ui-number" colSpan={2}>{rupees(result.roundTrip)}</td></tr>
          </tbody>
        </table>
      )}
      <p className="ui-field-hint">An estimate from the rates above, not a contract note. Exercise STT is not included.</p>
    </section>
  );
}