import type { BacktestReport, BreakoutDay } from "../api/types";
import { epochSeconds } from "../lib/backtest";
import { formatIst } from "../lib/candles";
import { breakoutSummary } from "../lib/premiumBreakout";
import { DataTable } from "./ui/DataTable";
import { Money } from "./ui/Money";

const premiumOf = (day: BreakoutDay, right: "CE" | "PE") => day.references.find((r) => r.right === right)?.premium ?? null;
const price = (value: string | null) => (value === null ? "--" : <Money value={value} />);
const when = (ts: string | null) => (ts === null ? "--" : formatIst(epochSeconds(ts), true));

/** What a premium breakout run saw on each day: the strike, both reference premiums and the side it bought. */
export function BreakoutDaysTable({ block }: { block: NonNullable<BacktestReport["premium_breakout"]> }) {
  return (
    <section className="bt-card-block" aria-label="Premium breakout by day">
      <h3>Premium breakout by day</h3>
      <p className="ui-field-hint">{breakoutSummary(block.rule)}. {block.note}</p>
      <DataTable label="Premium breakout by day" rows={block.days} rowKey={(d) => d.date} dense emptyMessage="No day in this range reached the reference time." columns={[
        { key: "reference", label: "Reference IST", render: (d) => when(d.reference_ts) },
        { key: "strike", label: "Strike", numeric: true, render: (d) => price(d.references[0]?.strike ?? null) },
        { key: "call", label: "Call then", numeric: true, render: (d) => price(premiumOf(d, "CE")) },
        { key: "put", label: "Put then", numeric: true, render: (d) => price(premiumOf(d, "PE")) },
        { key: "side", label: "Bought", render: (d) => (d.side === "CE" ? "Call" : d.side === "PE" ? "Put" : d.note || "No breakout") },
        { key: "breakout", label: "Breakout IST", render: (d) => when(d.breakout_ts) },
        { key: "premium", optional: true, label: "Premium at breakout", numeric: true, render: (d) => price(d.premium) },
      ]} />
    </section>
  );
}
