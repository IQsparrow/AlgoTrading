import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { getDailySummary } from "../api/paper";
import type { DailySummary as DailySummaryData } from "../api/types";
import { todayIst } from "../lib/chain";
import { pnlTone } from "../lib/paper";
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

  return (
    <div className="paper">
      <section className="paper-section">
        <h2>Daily summary</h2>
        <div className="bt-form">
          <label>
            Day (IST)
            <input
              aria-label="Summary day"
              type="date"
              value={day}
              max={today}
              onChange={(e) => e.target.value !== "" && setDay(e.target.value)}
            />
          </label>
          <button type="button" onClick={() => setDay(shiftDay(day, -1))}>
            Previous day
          </button>
          <button
            type="button"
            onClick={() => setDay(shiftDay(day, 1))}
            disabled={isFutureDay(shiftDay(day, 1), today)}
          >
            Next day
          </button>
          <label>
            Show
            <select aria-label="Summary mode" value={mode} onChange={(e) => setMode(e.target.value)}>
              {SUMMARY_MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </label>
          <button type="button" onClick={() => load()} disabled={loading}>
            Refresh
          </button>
        </div>
        {error !== null && (
          <p role="alert" className="paper-tone-down">
            {error}
          </p>
        )}
        {data !== null && data.accounts.length === 0 && <p className="muted">{emptyMessage(mode)}</p>}
        {data !== null && data.accounts.length > 0 && (
          <table className="bt-table" aria-label="Daily summary">
            <thead>
              <tr>
                <th>Account</th>
                <th className="num">Trades</th>
                <th className="num">Gross</th>
                <th className="num">Costs</th>
                <th className="num">Realized</th>
                <th className="num">Unrealized</th>
                <th className="num">Max drawdown</th>
                <th>Risk events</th>
                <th className="num">Data gaps</th>
              </tr>
            </thead>
            <tbody>
              {data.accounts.map((a) => (
                <tr key={a.account_id}>
                  <td>{a.account_name}</td>
                  <td className="num">{tradesText(a)}</td>
                  <td className="num">{a.gross_pnl}</td>
                  <td className="num">{a.costs}</td>
                  <td className={`num paper-tone-${pnlTone(a.realized_pnl)}`}>{a.realized_pnl}</td>
                  <td className="num" title={unrealizedHint(a)}>
                    {unrealizedCell(a)}
                  </td>
                  <td className="num">{a.max_drawdown}</td>
                  <td>{riskEventsText(a.risk_events)}</td>
                  <td className="num">{a.data_gaps.length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data !== null &&
          data.accounts.map(
            (a) =>
              a.data_gaps.length > 0 && (
                <div key={a.account_id}>
                  <h4>Data gaps: {a.account_name}</h4>
                  <ul className="small">
                    {a.data_gaps.map((g) => (
                      <li key={g.ts}>{g.reason}</li>
                    ))}
                  </ul>
                </div>
              ),
          )}
        <p className="muted small">
          Max drawdown is measured on the day&apos;s closed trades, in exit order, from zero. Costs
          are both legs of each trade closed that day.
        </p>
      </section>
    </div>
  );
}
