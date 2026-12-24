import type { Mt5Symbol } from "../../api/mt5";
import { hoursTodayIst, istUtcTextIso, plainNumber } from "../../lib/mt5Market";

const TRADE_MODES: Record<number, string> = { 0: "Disabled", 1: "Long only", 2: "Short only", 3: "Close only", 4: "Full access" };
const CALC_MODES: Record<number, string> = {
  0: "Forex", 1: "Futures", 2: "CFD", 3: "CFD index", 4: "CFD leverage", 5: "Forex no leverage", 32: "Exchange stocks",
};
const SWAP_MODES: Record<number, string> = {
  0: "Disabled", 1: "In points", 2: "In base currency", 3: "In margin currency", 4: "In deposit currency", 5: "As interest of current price", 6: "As interest of open price",
};
const DAY_LABEL: [keyof Mt5Symbol["sessions"], string][] = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];

const modeText = (map: Record<number, string>, value: number) => (map[value] ? `${map[value]} (${value})` : String(value));

/** Every stored setting of one symbol, as plain text. The broker's words are never rendered as markup. */
export function Mt5SymbolDetails({ symbol: s }: { symbol: Mt5Symbol }) {
  const rows: [string, string][] = [
    ["Name", s.name],
    ["Base name", s.base_name],
    ["Path", s.path],
    ["Description", s.description === "" ? "--" : s.description],
    ["Digits", String(s.digits)],
    ["Point", plainNumber(s.point)],
    ["Contract size", plainNumber(s.contract_size)],
    ["Tick size", plainNumber(s.tick_size)],
    ["Tick value", plainNumber(s.tick_value)],
    ["Lot minimum", plainNumber(s.volume_min)],
    ["Lot step", plainNumber(s.volume_step)],
    ["Lot maximum", plainNumber(s.volume_max)],
    ["Base currency", s.currency_base || "--"],
    ["Profit currency", s.currency_profit || "--"],
    ["Margin currency", s.currency_margin || "--"],
    ["Trade mode", modeText(TRADE_MODES, s.trade_mode)],
    ["Calculation mode", modeText(CALC_MODES, s.calc_mode)],
    ["Swap mode", modeText(SWAP_MODES, s.swap_mode)],
    ["Swap long", plainNumber(s.swap_long)],
    ["Swap short", plainNumber(s.swap_short)],
    ["Stops level (points)", String(s.stops_level)],
    ["Active", s.active ? "Yes" : "No, the broker no longer lists it"],
  ];
  const updated = istUtcTextIso(s.updated_at);
  return (
    <div className="mt5-symbol-details">
      <dl className="mt5-facts">
        {rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        <div><dt>Updated</dt><dd><time dateTime={updated.iso} title={updated.utc}>{updated.ist}</time></dd></div>
        <div><dt>Hours today (IST)</dt><dd>{hoursTodayIst(s.sessions)}</dd></div>
      </dl>
      <h3>Trading sessions (UTC)</h3>
      <dl className="mt5-facts" aria-label="Trading sessions">
        {DAY_LABEL.map(([key, label]) => (
          <div key={key}><dt>{label}</dt><dd>{s.sessions[key].length === 0 ? "Closed" : s.sessions[key].map(([a, b]) => `${a}-${b}`).join(", ")}</dd></div>
        ))}
      </dl>
    </div>
  );
}
