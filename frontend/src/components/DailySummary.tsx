import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { getDailySummary } from "../api/paper";
import type { DailySummary as DailySummaryData, DailySummaryAccount } from "../api/types";
import { todayIst } from "../lib/chain";
import { sumDecimalStrings } from "../lib/format";
import {
  SUMMARY_MODES,
  emptyMessage,
  isFutureDay,
  riskEventsText,
  shiftDay,
  tradesText,
  unrealizedCell,
  unrealizedHint,
} from "../lib/summary";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { KpiCard } from "./ui/KpiCard";
import { Delta, Money } from "./ui/Money";
import { SelectField } from "./ui/SelectField";
import { HelpTip } from "./ui/HelpTip";

/** Per-account summary of one trading day (docs/20). Read only. */
export function DailySummary() {
  const [day, setDay] = useState(todayIst());
  const [mode, setMode] = useState<string>("paper-live");
  const [data, setData] = useState<DailySummaryData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const today = todayIst();

  const load = useCallback(() => {
    let cancelled = false;
    setLoading(true);
    getDailySummary(day, mode)
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setError(null);
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) {
          setData(null);
          setError(e instanceof ApiError || e instanceof Error ? e.message : "request failed");
        }
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [day, mode]);

  useEffect(() => load(), [load]);

  const accounts = data?.accounts ?? [];
  const trades = accounts.reduce((sum, a) => sum + a.trades, 0);
  const modeLabel = SUMMARY_MODES.find((m) => m.value === mode)?.label ?? mode;

  return (
    <div className="summary-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Daily summary</h2><HelpTip label="Daily summary">Closed trades and risk events for one IST trading day. Read only.</HelpTip></div>
        </div>
        <Badge variant="status">{modeLabel}</Badge>
      </div>
      <div className="summary-filters">
        <FormField label="Day (IST)" type="date" value={day} max={today} onValueChange={(v) => v !== "" && setDay(v)} />
        <Button onClick={() => setDay(shiftDay(day, -1))}>Previous day</Button>
        <Button onClick={() => setDay(shiftDay(day, 1))} disabled={isFutureDay(shiftDay(day, 1), today)}>Next day</Button>
        <SelectField label="Show" value={mode} onValueChange={setMode} options={SUMMARY_MODES.map((m) => ({ value: m.value, label: m.label }))} />
        <Button onClick={() => load()} busy={loading} busyLabel="Loading...">Refresh</Button>
      </div>

      {error !== null && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => load() }} />}
      {error === null && data === null && <p className="ui-field-hint" role="status">Loading summary...</p>}
      {data !== null && accounts.length === 0 && <EmptyState message={emptyMessage(mode)} />}

      {data !== null && accounts.length > 0 && (
        <>
          <div className="ui-kpi-grid">
            <KpiCard label="Realized P&L" value={<Delta value={sumDecimalStrings(accounts.map((a) => a.realized_pnl)) ?? "0"} />} context="closed trades, net of costs" />
            <KpiCard label="Gross P&L" value={<Delta value={sumDecimalStrings(accounts.map((a) => a.gross_pnl)) ?? "0"} />} context="before costs" />
            <KpiCard label="Costs" value={<Money value={sumDecimalStrings(accounts.map((a) => a.costs)) ?? "0"} />} context="both legs" />
            <KpiCard label="Trades" value={<span className="ui-number">{trades}</span>} context={`${accounts.length} account${accounts.length === 1 ? "" : "s"}`} />
          </div>
          <DataTable label="Daily summary" rows={accounts} rowKey={(a: DailySummaryAccount) => a.account_id} stickyFirst columns={[
            { key: "account", label: "Account", render: (a) => a.account_name },
            { key: "trades", label: "Trades", numeric: true, render: (a) => tradesText(a) },
            { key: "gross", optional: true, label: "Gross", numeric: true, render: (a) => <Delta value={a.gross_pnl} /> },
            { key: "costs", optional: true, label: "Costs", numeric: true, render: (a) => <Money value={a.costs} /> },
            { key: "realized", label: "Realized", numeric: true, render: (a) => <Delta value={a.realized_pnl} /> },
            { key: "unrealized", label: "Unrealized", numeric: true,
              render: (a) => (a.unrealized_pnl === null ? <span title={unrealizedHint(a)}>{unrealizedCell(a)}</span> : <Delta value={a.unrealized_pnl} />) },
            { key: "dd", optional: true, label: "Max drawdown", numeric: true, render: (a) => <Money value={a.max_drawdown} /> },
            { key: "risk", label: "Risk events", render: (a) => riskEventsText(a.risk_events) },
            { key: "gaps", label: "Data gaps", numeric: true, render: (a) => a.data_gaps.length },
          ]} />
          {accounts.map(
            (a) =>
              a.data_gaps.length > 0 && (
                <section className="ui-card" key={a.account_id} aria-label={`Data gaps ${a.account_name}`}>
                  <h3>Data gaps: {a.account_name}</h3>
                  <ul className="ui-field-hint">
                    {a.data_gaps.map((g) => (
                      <li key={g.ts}>{g.reason}</li>
                    ))}
                  </ul>
                </section>
              ),
          )}
          <p className="ui-field-hint">
            Max drawdown is measured on the day&apos;s closed trades, in exit order, from zero. Costs are both legs of each trade closed that day.
          </p>
        </>
      )}
    </div>
  );
}
