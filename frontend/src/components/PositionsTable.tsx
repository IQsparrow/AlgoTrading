import { useState } from "react";
import type { BacktestTrade, ReportPosition } from "../api/types";
import { formatIst } from "../lib/candles";
import { groupPositions, positionReason, structureLabel, tradeLegs } from "../lib/positions";
import { epochSeconds } from "../lib/backtest";
import { Badge } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Delta, Money } from "./ui/Money";

interface Props {
  positions: ReportPosition[];
  trades: BacktestTrade[];
  intraday: boolean;
}

/** One expandable line per position; its trade rows (partial exits) and legs (multi-leg options) sit under it. */
export function PositionsTable({ positions, trades, intraday }: Props) {
  const [open, setOpen] = useState<Set<number>>(new Set());
  const groups = groupPositions(positions, trades);
  const at = (iso: string) => formatIst(epochSeconds(iso), intraday);
  const toggle = (n: number) => setOpen((cur) => {
    const next = new Set(cur);
    if (!next.delete(n)) next.add(n);
    return next;
  });
  if (groups.length === 0) return <p className="ui-field-hint">No positions in this range.</p>;
  return (
    <div className="ui-table-box" role="region" aria-label="Positions" tabIndex={0}>
      <table className="ui-table">
        <caption className="sr-only">Positions</caption>
        <thead>
          <tr>
            <th scope="col">Position</th><th scope="col" className="ui-number">Qty</th><th scope="col">Entry IST</th><th scope="col">Exit IST</th>
            <th scope="col">Last exit reason</th><th scope="col" className="ui-number">Gross</th><th scope="col" className="ui-number">Costs</th><th scope="col" className="ui-number">Net P&amp;L</th>
          </tr>
        </thead>
        {groups.map(({ position: p, trades: rows }) => {
          const expanded = open.has(p.position);
          const panel = `position-${p.position}-rows`;
          return (
            <tbody key={p.position}>
              <tr className="position-line">
                <td>
                  <Button variant="ghost" aria-expanded={expanded} aria-controls={panel} aria-label={`Position ${p.position}, ${rows.length} trade rows`} onClick={() => toggle(p.position)}>
                    {expanded ? "▾" : "▸"} #{p.position}
                  </Button>
                </td>
                <td className="ui-number">{p.qty}</td><td>{at(p.entry_ts)}</td><td>{at(p.exit_ts)}</td><td>{positionReason(p.exit_reason)}</td>
                <td className="ui-number"><Delta value={p.gross_pnl} /></td><td className="ui-number"><Money value={p.costs} /></td><td className="ui-number"><Delta value={p.net_pnl} /></td>
              </tr>
              {expanded && (
                <tr id={panel} className="position-rows">
                  <td colSpan={8}>
                    {rows.map((t) => {
                      const legs = tradeLegs(t);
                      const structure = structureLabel(t);
                      return (
                        <div className="position-row" key={t.seq}>
                          <p>
                            <strong>Row {t.seq}</strong> · {t.side} {t.qty} · {positionReason(t.exit_reason)} · entry <Money value={t.entry_price} /> · exit <Money value={t.exit_price} /> · net <Delta value={t.pnl} />
                            {structure && <> <Badge variant="status">{structure}</Badge></>}
                          </p>
                          {legs.length > 0 && (
                            <table className="ui-table ui-table-dense" aria-label={`Legs of row ${t.seq}`}>
                              <thead>
                                <tr>
                                  <th scope="col">Leg</th><th scope="col">Action</th><th scope="col">Contract</th><th scope="col" className="ui-number">Ratio</th><th scope="col" className="ui-number">Qty</th>
                                  <th scope="col" className="ui-number">Entry</th><th scope="col" className="ui-number">Exit</th><th scope="col" className="ui-number">Gross</th><th scope="col" className="ui-number">Costs</th><th scope="col" className="ui-number">Net</th>
                                </tr>
                              </thead>
                              <tbody>
                                {legs.map((l) => (
                                  <tr key={l.leg}>
                                    <td>{l.leg}</td><td>{l.action}</td><td>{l.symbol}</td><td className="ui-number">{l.ratio}</td><td className="ui-number">{l.qty}</td>
                                    <td className="ui-number"><Money value={l.entry_price} /></td><td className="ui-number"><Money value={l.exit_price} /></td>
                                    <td className="ui-number"><Delta value={l.gross_pnl} /></td><td className="ui-number"><Money value={l.costs} /></td><td className="ui-number"><Delta value={l.net_pnl} /></td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      );
                    })}
                  </td>
                </tr>
              )}
            </tbody>
          );
        })}
      </table>
    </div>
  );
}
