import { useEffect, useMemo, useState } from "react";
import { getMt5Quotes, getMt5Symbol, type Mt5Connection, type Mt5QuoteRow, type Mt5Symbol } from "../../api/mt5";
import { errorText } from "../../lib/connections";
import { spreadPoints } from "../../lib/mt5Market";
import { brokerPositionSize, costOfPoints, sizeFormProblems, swapDescription, type SizeInput } from "../../lib/mt5Size";
import { SymbolSearch } from "../mt5/Mt5ChartWorkspace";
import { Banner } from "../ui/Banner";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { KpiCard } from "../ui/KpiCard";

/**
 * Calculators for a broker symbol, built only from the symbol's own settings (docs/29 section 11):
 * position size from risk and a stop in points, the cost of the current spread and the swap rule.
 * Everything is exact decimal arithmetic. Margin is not shown: it depends on the broker's calculation
 * mode, which this screen does not model.
 */
export function FxBrokerTools({ connection }: { connection: Mt5Connection }) {
  const [name, setName] = useState("");
  const [symbol, setSymbol] = useState<Mt5Symbol | null>(null);
  const [error, setError] = useState("");
  const [quote, setQuote] = useState<Mt5QuoteRow | null>(null);
  const [form, setForm] = useState<SizeInput>({ equity: connection.account?.equity ?? "", riskPercent: "1", stopPoints: "" });
  const [shown, setShown] = useState(false);
  const set = (key: keyof SizeInput) => (value: string) => setForm((f) => ({ ...f, [key]: value }));

  useEffect(() => {
    if (name === "") return;
    let active = true;
    setSymbol(null);
    setError("");
    getMt5Symbol(connection.id, name)
      .then((row) => active && setSymbol(row))
      .catch((err) => active && setError(errorText(err)));
    getMt5Quotes(connection.id)
      .then((body) => active && setQuote(body.items.find((q) => q.symbol === name) ?? null))
      .catch(() => active && setQuote(null));
    return () => {
      active = false;
    };
  }, [connection.id, name]);

  const problems = shown ? sizeFormProblems(form) : {};
  const result = useMemo(() => (symbol && Object.keys(sizeFormProblems(form)).length === 0 ? brokerPositionSize(symbol, form) : null), [symbol, form]);
  const points = symbol && quote ? spreadPoints(quote.bid, quote.ask, symbol.point) : null;
  const spreadCost = symbol && points !== null ? costOfPoints(symbol, points) : null;
  const currency = connection.account?.currency ?? "";

  return (
    <div className="fx-broker-tools">
      <SymbolSearch connectionId={connection.id} current={name} onPick={setName} />
      {error !== "" && <Banner tone="danger" text={error} />}
      {name === "" && <p className="ui-field-hint">Search a broker symbol to size a position with its own contract settings.</p>}
      {symbol && (
        <>
          <section className="fx-card" aria-label="Broker position size">
            <h3>Position size · {symbol.name}</h3>
            <p className="ui-field-hint">
              Lots are rounded down to the volume step ({symbol.volume_step}), between {symbol.volume_min} and {symbol.volume_max}, so the loss at the stop is never more than the risk asked for.
              One tick ({symbol.tick_size}) is worth {symbol.tick_value} {currency} per lot.
            </p>
            <form className="fx-form" onSubmit={(e) => { e.preventDefault(); setShown(true); }} noValidate>
              <FormField label={`Account equity (${currency})`} value={form.equity} onValueChange={(v) => { set("equity")(v); setShown(true); }} inputMode="decimal" error={problems.equity} />
              <FormField label="Risk percent" value={form.riskPercent} onValueChange={(v) => { set("riskPercent")(v); setShown(true); }} inputMode="decimal" error={problems.riskPercent} />
              <FormField label={`Stop distance (points of ${symbol.point})`} value={form.stopPoints} onValueChange={(v) => { set("stopPoints")(v); setShown(true); }} inputMode="decimal" error={problems.stopPoints} />
            </form>
            {result && (
              <div className="fx-result" role="region" aria-label="Broker size result">
                {result.tooSmall && <Banner tone="warn" text={`The account is too small for this stop: the size is below the broker's minimum of ${symbol.volume_min} lots.`} />}
                {result.cappedAtMax && <Banner tone="info" text={`The size was limited to the broker's maximum of ${symbol.volume_max} lots.`} />}
                <div className="ui-kpi-grid">
                  <KpiCard label="Size" value={`${result.lots} lots`} context={`Contract size ${symbol.contract_size}`} />
                  <KpiCard label="Loss at the stop" value={`${result.lossAtStop} ${currency}`} context={`${form.riskPercent}% of ${form.equity} was the target`} />
                  <KpiCard label="One lot at this stop" value={`${result.lossPerLot} ${currency}`} context={`${form.stopPoints} points`} />
                </div>
              </div>
            )}
          </section>
          <section className="fx-card" aria-label="Broker costs">
            <h3>Costs · {symbol.name}</h3>
            <DataTable label="Broker cost lines" dense rows={[
              { key: "spread", label: "Spread now", value: points === null ? "Watch this symbol to see its spread." : `${points} points${spreadCost ? ` · ${spreadCost} ${currency} per lot` : ""}` },
              { key: "swap", label: "Swap", value: swapDescription(symbol) },
            ]} rowKey={(r) => r.key} columns={[
              { key: "label", label: "Cost", render: (r) => r.label },
              { key: "value", label: "Detail", render: (r) => r.value },
            ]} />
            <p className="ui-field-hint">Commission is not part of the symbol's settings, so it is not included here.</p>
          </section>
        </>
      )}
    </div>
  );
}
