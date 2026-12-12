import { useState } from "react";
import { errorMessage } from "../../api/client";
import { createMt5HistoryRequest, getMt5TlbReport, MT5_TIMEFRAMES, type Mt5Connection, type Mt5Timeframe, type Mt5TlbReport, type Mt5TlbSet } from "../../api/mt5";
import { istUtcTextIso } from "../../lib/mt5Market";
import { checkTlb, DEFAULT_TLB } from "../../lib/mt5Tlb";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { SelectField } from "../ui/SelectField";
import { SymbolSearch } from "./Mt5SymbolSearch";

const DAY_MS = 86_400_000;
const isoDay = (ms: number): string => new Date(ms).toISOString().slice(0, 10);

const SET_TITLES: Record<"indicator" | "close" | "limit", { title: string; note: string }> = {
  indicator: {
    title: "a) Indicator-style",
    note: "Filled at the line price, no spread, no costs. This is what TradingView draws. It cannot be achieved in live trading.",
  },
  close: { title: "b) Entry at the retest bar's close", note: "Market order when the bar closes: buy at ask, sell at bid, with the stored spread." },
  limit: { title: "c) Limit at the line", note: "A pending order rests at the line; it fills only when price trades through it." },
};

const rowColumns: TableColumn<Mt5TlbSet["rows"][number]>[] = [
  { key: "t", label: "Entry (IST)", render: (r) => <span title={istUtcTextIso(r.entry_time).utc}>{istUtcTextIso(r.entry_time).ist}</span> },
  { key: "s", label: "Side", render: (r) => r.side },
  { key: "e", label: "Fill", numeric: true, render: (r) => r.entry },
  { key: "l", optional: true, label: "Line", numeric: true, render: (r) => r.line },
  { key: "d", optional: true, label: "Diff", numeric: true, render: (r) => r.difference },
  { key: "x", label: "Exit", numeric: true, render: (r) => r.exit ?? "" },
  { key: "r", optional: true, label: "Why", render: (r) => r.reason },
  { key: "p", label: "Points", numeric: true, render: (r) => r.points },
  { key: "m", label: "Result", numeric: true, render: (r) => r.money },
];

function SetColumn({ id, set, currency }: { id: keyof typeof SET_TITLES; set: Mt5TlbSet; currency: string }) {
  const info = SET_TITLES[id];
  return (
    <section className="ui-card mt5-tlb-set" aria-label={info.title}>
      <h3>{info.title}</h3>
      <p className={id === "indicator" ? "ui-field-error" : "ui-field-hint"}>{info.note}</p>
      <dl className="mt5-tlb-stats">
        <dt>Trades</dt><dd>{set.trades}{set.open_trades > 0 ? ` (+${set.open_trades} still open)` : ""}</dd>
        <dt>Win rate</dt><dd>{set.win_rate === null ? "-" : `${set.win_rate}%`}</dd>
        <dt>Total</dt><dd>{set.total_points} points · {set.total_money} {currency}</dd>
        <dt>Average</dt><dd>{set.average_points ?? "-"} points · {set.average_money ?? "-"} {currency}</dd>
        <dt>Largest loss</dt><dd>{set.largest_loss_points} points · {set.largest_loss_money} {currency}</dd>
        <dt>Longest losing run</dt><dd>{set.longest_losing_run}</dd>
        <dt>Result hash</dt><dd title={set.hash}>{set.hash.slice(0, 16)}</dd>
      </dl>
      <DataTable label={`${info.title} trades`} columns={rowColumns} rows={set.rows} rowKey={(r) => `${r.entry_time}-${r.side}`} dense
        emptyMessage="No trade in this range." />
      {set.rows_total > set.rows.length && <p className="ui-field-hint">Showing the last {set.rows.length} of {set.rows_total} trades.</p>}
    </section>
  );
}

/**
 * Trendline Breaker over stored broker bars, three ways side by side. The server runs the model and the
 * simulations; this screen sends the choices and shows the answer.
 */
export function Mt5TlbReportView({ connection, initialSymbol = "", onBack }: { connection: Mt5Connection; initialSymbol?: string; onBack?: () => void }) {
  const [symbol, setSymbol] = useState(initialSymbol);
  const [timeframe, setTimeframe] = useState<Mt5Timeframe>("M1");
  const [from, setFrom] = useState(() => isoDay(Date.now() - 30 * DAY_MS));
  const [to, setTo] = useState(() => isoDay(Date.now() + DAY_MS));
  const [text, setText] = useState<Record<string, string>>({});
  const [direction, setDirection] = useState<string>(DEFAULT_TLB.direction);
  const [basis, setBasis] = useState("fill");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [report, setReport] = useState<Mt5TlbReport | null>(null);

  const value = (key: string, fallback: string): string => text[key] ?? fallback;

  function settings() {
    return {
      swing_length: Number(value("swing", "5")), retest_bars: Number(value("retest", "20")), direction: direction as "both" | "long" | "short",
      stop_buffer_ticks: Number(value("buffer", "0")), risk_reward: value("rr", "2").trim(), max_bars_in_trade: Number(value("maxbars", "0")),
    };
  }

  async function run() {
    const params = settings();
    const refused = checkTlb(params);
    if (symbol === "") return setError("Choose a symbol first.");
    if (refused !== null) return setError(refused);
    setBusy(true);
    setError("");
    setNote("");
    try {
      const answer = await getMt5TlbReport(connection.id, {
        symbol, timeframe, ...params, from: `${from}T00:00:00Z`, to: `${to}T00:00:00Z`,
        lots: value("lots", "0.01").trim(), commission_per_lot: value("fee", "0").trim(), target_basis: basis,
        ...(value("chase", "").trim() === "" ? {} : { max_chase: value("chase", "").trim() }),
      });
      setReport(answer);
    } catch (err) {
      setReport(null);
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function load() {
    if (symbol === "") return setError("Choose a symbol first.");
    setBusy(true);
    setError("");
    try {
      await createMt5HistoryRequest(connection.id, { symbol, timeframe, from: `${from}T00:00:00Z`, to: `${to}T00:00:00Z` });
      setNote("History requested. The bridge loads it in the background; run the report again when it is done.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt5-tlb-report" aria-label="Trendline Breaker report">
      {onBack && (
        <div className="mt5-bot-head">
          <Button onClick={onBack}>Back to bots</Button>
          <h3>Trendline Breaker report</h3>
        </div>
      )}
      <p className="ui-field-hint">
        Runs the model over bars already stored from the broker (bid prices) and shows the trades three ways. Nothing is sent to the broker.
      </p>
      <form className="mt5-tlb-form" onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <div className="ui-field mt5-tlb-symbol">
          <SymbolSearch connectionId={connection.id} current={symbol} onPick={setSymbol} />
          <span className="ui-field-hint">Symbol: <strong>{symbol || "none chosen"}</strong></span>
        </div>
        <SelectField label="Timeframe" value={timeframe} onValueChange={(v) => setTimeframe(v as Mt5Timeframe)} options={MT5_TIMEFRAMES.map((t) => ({ value: t, label: t }))} />
        <label>From (UTC date)<input type="date" aria-label="From" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>To (UTC date)<input type="date" aria-label="To" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <label>Swing length<input inputMode="numeric" aria-label="Swing length" value={value("swing", "5")} onChange={(e) => setText({ ...text, swing: e.target.value })} /></label>
        <label>Retest bars<input inputMode="numeric" aria-label="Retest bars" value={value("retest", "20")} onChange={(e) => setText({ ...text, retest: e.target.value })} /></label>
        <SelectField label="Direction" value={direction} onValueChange={setDirection} options={[{ value: "both", label: "Both" }, { value: "long", label: "Long only" }, { value: "short", label: "Short only" }]} />
        <label>Stop buffer (ticks)<input inputMode="numeric" aria-label="Stop buffer" value={value("buffer", "0")} onChange={(e) => setText({ ...text, buffer: e.target.value })} /></label>
        <label>Risk : reward<input inputMode="decimal" aria-label="Risk reward" value={value("rr", "2")} onChange={(e) => setText({ ...text, rr: e.target.value })} /></label>
        <label>Max bars in trade<input inputMode="numeric" aria-label="Max bars" value={value("maxbars", "0")} onChange={(e) => setText({ ...text, maxbars: e.target.value })} /></label>
        <SelectField label="Target measured from" value={basis} onValueChange={setBasis} options={[{ value: "fill", label: "The fill price" }, { value: "line", label: "The indicator's target price" }]} />
        <label title="Times the stop distance; leave blank for no limit">Max chase (× stop)<input inputMode="decimal" aria-label="Max chase" value={value("chase", "")} onChange={(e) => setText({ ...text, chase: e.target.value })} /></label>
        <label>Lots<input inputMode="decimal" aria-label="Lots" value={value("lots", "0.01")} onChange={(e) => setText({ ...text, lots: e.target.value })} /></label>
        <label>Commission per lot<input inputMode="decimal" aria-label="Commission per lot" value={value("fee", "0")} onChange={(e) => setText({ ...text, fee: e.target.value })} /></label>
        <div className="mt5-tlb-buttons">
          <Button type="submit" variant="primary" busy={busy}>Run report</Button>
          <Button onClick={() => void load()} disabled={busy}>Load history for this range</Button>
        </div>
      </form>
      {error !== "" && <Banner tone="danger" text={error} />}
      {note !== "" && <Banner tone="info" text={note} />}
      {report !== null && (
        <>
          <Banner tone="warn" text="Result (a) is what the indicator draws: a fill exactly at the line price, with no spread and no delay. A live order cannot be filled there: the retest bar has to close before the signal exists, so a market order fills at the next price after the close, and a limit order fills only if price trades through the line. Compare (b) and (c) with real results." />
          <p className="ui-field-hint">
            {report.bars.toLocaleString("en-US")} bars from {report.first_bar ? istUtcTextIso(report.first_bar).ist : "-"} to {report.last_bar ? istUtcTextIso(report.last_bar).ist : "-"} ·{" "}
            {report.lots} lots, tick value {report.tick_value} {report.currency}, commission {report.commission_per_lot} per lot ·{" "}
            <span title={report.hash}>result hash {report.hash?.slice(0, 16) ?? "-"}</span>
            {report.spread_missing && " · some bars have no stored spread; they count as zero spread"}
          </p>
          {report.sets === null
            ? <Banner tone="warn" text={report.note ?? "No stored bars in this range."} />
            : (
              <div className="mt5-tlb-sets">
                <SetColumn id="indicator" set={report.sets.indicator} currency={report.currency} />
                <SetColumn id="close" set={report.sets.close} currency={report.currency} />
                <SetColumn id="limit" set={report.sets.limit} currency={report.currency} />
              </div>
            )}
        </>
      )}
    </section>
  );
}
