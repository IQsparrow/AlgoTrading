import type { CandidateRow, SideSearch, TradeHistorySummary } from "../api/strategyImport";
import {
  CHANCE_WARNING, TIER, barRows, descriptionRows, exitReasonsText, hourLabel, riskRows, type BarRow, type Fact,
} from "../lib/botAnalysis";
import { formatAsOf } from "../lib/market";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { DataTable } from "./ui/DataTable";

const factColumns = [
  { key: "label", label: "Item", render: (r: Fact) => r.label },
  { key: "value", label: "Value", render: (r: Fact) => r.value },
];

function Bars({ title, rows }: { title: string; rows: BarRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="import-bars" role="group" aria-label={title}>
      <h4>{title}</h4>
      {rows.map((r) => (
        <div key={r.key} className="import-bar-row">
          <span className="import-bar-key">{r.key}</span>
          <span className="import-bar-track" aria-hidden="true"><span className="import-bar-fill" style={{ width: `${r.width}%` }} /></span>
          <span className="import-bar-count">{r.count}</span>
        </div>
      ))}
    </div>
  );
}

function Candidates({ side, name, tried }: { side: SideSearch; name: string; tried: number }) {
  const rows = side.candidates ?? [];
  return (
    <div className="import-candidates">
      <h4>{name} entries ({side.trades} trades, {side.compared} compared)</h4>
      {rows.length === 0 ? (
        <p className="ui-field-hint">{side.reason ?? "No rule was tested for this side."}</p>
      ) : (
        <>
          <DataTable label={`Entry rules tested, ${name.toLowerCase()}`} dense rows={rows} rowKey={(r: CandidateRow) => r.key} columns={[
            { key: "rank", label: "Rank", numeric: true, render: (r) => r.rank },
            { key: "rule", label: "Rule", render: (r) => <>{r.label}{r.rank === 1 && side.proposed && <> <Badge variant="status">Used in the draft</Badge></>}</> },
            { key: "matched", label: "Entries explained", numeric: true, render: (r) => `${r.matched} of ${r.entries}` },
            { key: "chance", label: "By chance", numeric: true, render: (r) => r.expected_by_chance },
            { key: "unmatched", optional: true, label: "Signals with no bot entry", numeric: true, render: (r) => r.unmatched_signals },
            { key: "score", label: "Score", numeric: true, render: (r) => r.score },
            { key: "tier", label: "Fit", render: (r) => <Badge variant={TIER[r.tier].variant}>{TIER[r.tier].label}</Badge> },
          ]} />
          {!side.proposed && <p className="ui-field-hint">No rule proposed for this side{side.reason ? `: ${side.reason}` : "."}</p>}
          <p className="ui-field-hint">{tried} rules were tried. {CHANCE_WARNING}</p>
        </>
      )}
    </div>
  );
}

/** What the `trade_history` analyser found in the trades: facts, risk evidence, coverage and the ranked entry rules. */
export function TradeAnalysis({ summary }: { summary: TradeHistorySummary }) {
  const { description: d, risk_evidence: risk, coverage, entry_search: search } = summary;
  const reasons = exitReasonsText(risk?.exit_reasons);
  return (
    <section className="import-analysis" aria-label="What the trades show">
      <h3>What the trades show</h3>
      <p className="ui-field-hint">{summary.instrument.symbol} · {summary.timeframe} bars · {summary.trades} trades read from {summary.rows} rows{summary.skipped_rows > 0 ? ` (${summary.skipped_rows} skipped)` : ""}</p>
      <DataTable label="Trade facts" dense rows={descriptionRows(d)} rowKey={(r) => r.label} columns={factColumns} />
      <Bars title="Entries by hour (IST)" rows={barRows(d.entries_by_hour_ist, hourLabel, true)} />
      <Bars title="Entries by weekday" rows={barRows(d.entries_by_weekday)} />

      {coverage && coverage.bars > 0 && (
        <>
          <p className="ui-field-hint">Bars stored: {coverage.bars} from {formatAsOf(coverage.first_bar)} to {formatAsOf(coverage.last_bar)}. {coverage.trades_covered} of {coverage.trades_covered + coverage.trades_not_covered} trades are covered.</p>
          {coverage.trades_not_covered > 0 && <Banner tone="warn" text={`${coverage.trades_not_covered} trades fall outside the stored bars and were not compared.`} />}
        </>
      )}

      {risk && (
        <>
          <h3>Risk settings the trades hint at</h3>
          <DataTable label="Risk evidence" dense rows={riskRows(risk)} rowKey={(r) => r.label} columns={factColumns} />
          {reasons && <p className="ui-field-hint">How trades ended: {reasons}</p>}
        </>
      )}

      {search && (
        <>
          <h3>Entry rules tested</h3>
          {search.sides.long && <Candidates side={search.sides.long} name="Long" tried={search.candidates_tried} />}
          {search.sides.short && <Candidates side={search.sides.short} name="Short" tried={search.candidates_tried} />}
          <p className="ui-field-hint">Overall fit: {search.confidence_reason}</p>
        </>
      )}
    </section>
  );
}
