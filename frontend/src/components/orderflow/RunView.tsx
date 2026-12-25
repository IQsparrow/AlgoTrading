import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, errorMessage } from "../../api/client";
import type { FlowFact } from "../../api/orderflowAnalysis";
import { deleteRun, getRun, getRunTrade, stopRun, type OpenPosition, type PaperTrade, type RunDetail, type TradeDetail } from "../../api/orderflowPaper";
import { istClock, istDay } from "../../lib/orderflow";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { DataTable } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";
import { KpiCard } from "../ui/KpiCard";
import { StatusPill } from "../ui/StatusPill";
import { RunReviewPanel } from "./RunReviewPanel";
import { RUN_STATUS, amount, lasted, percent, price, toneOf } from "./text";

const POLL_MS = 2000;
const time = (iso: string) => `${istDay(iso)}, ${istClock(iso, true)}`;
const side = (s: "LONG" | "SHORT") => <span className={s === "LONG" ? "up" : "down"}>{s === "LONG" ? "Long" : "Short"}</span>;
const net = (value: string) => <span className={toneOf(value)}>{amount(value)}</span>;

/** One run: what is open, the report, each trade, and what was refused. */
export function RunView({ id, onChanged, onDeleted, onOpenAiSettings, onReplay }: {
  id: string; onChanged: () => void; onDeleted: () => void; onOpenAiSettings?: () => void; onReplay?: (instrumentId: string, at: string) => void;
}) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState("");
  const [asked, setAsked] = useState<"stop" | "delete" | null>(null);
  const [busy, setBusy] = useState(false);
  const [trade, setTrade] = useState<TradeDetail | null>(null);
  const [tradeError, setTradeError] = useState("");
  const turn = useRef(0); // an answer asked for before a button was pressed must not overwrite the answer to the button
  const going = run === null || run.status === "running" || run.status === "closing";

  const load = useCallback((signal?: AbortSignal) => {
    const mine = turn.current;
    return getRun(id, signal).then((next) => { if (mine === turn.current && !signal?.aborted) { setRun(next); setError(""); } })
      .catch((err: unknown) => { if (mine === turn.current && !signal?.aborted) setError(err instanceof ApiError && err.status === 404 ? "This run was deleted." : errorMessage(err)); });
  }, [id]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    if (!going) return () => controller.abort();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(controller.signal); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load, going]);

  async function act() {
    turn.current += 1;
    setBusy(true);
    try {
      if (asked === "delete") {
        await deleteRun(id);
        onDeleted();
        return;
      }
      setRun(await stopRun(id));
      setError("");
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      turn.current += 1;
      setBusy(false);
      setAsked(null);
    }
  }

  function show(seq: number) {
    setTradeError("");
    getRunTrade(id, seq).then(setTrade).catch((err: unknown) => setTradeError(errorMessage(err)));
  }

  if (run === null) return error !== "" ? <Banner tone="danger" text={error} /> : <p className="ui-field-hint" role="status">Loading the run...</p>;
  const { report, live, result, instrument } = run;
  const unit = instrument.quote_asset;
  const paper = run.kind === "paper";
  const covered = run.to === null || run.done === null ? 0 : (new Date(run.done).getTime() - new Date(run.from).getTime()) / Math.max(1, new Date(run.to).getTime() - new Date(run.from).getTime());
  return (
    <>
      <section className="flow-panel" aria-label="Run">
        <header className="flow-panel-head">
          <h3>{`${run.strategy.name} v${run.strategy.version}`}</h3>
          <Badge variant={paper ? "paper" : "review"}>{paper ? "PAPER" : "BACKTEST"}</Badge>
          <Badge variant={instrument.simulated ? "synthetic" : "real"}>{instrument.simulated ? "SYNTHETIC" : "REAL DATA"}</Badge>
          <StatusPill tone={RUN_STATUS[run.status].tone}>{RUN_STATUS[run.status].text}</StatusPill>
          {run.status === "running" && <Button onClick={() => (paper ? setAsked("stop") : void act())} busy={busy && asked === null}>Stop</Button>}
          <Button variant="ghost" onClick={() => setAsked("delete")}>Delete</Button>
        </header>
        <ConfirmDialog open={asked !== null} busy={busy} destructive={asked === "delete"} onClose={() => setAsked(null)} onConfirm={() => void act()}
          title={asked === "delete" ? "Delete this run?" : "Stop this paper run?"} confirmLabel={asked === "delete" ? "Delete" : "Stop"}
          consequence={asked === "delete" ? "Its trades and its report are deleted for good. Your strategy and the recordings stay." : "It takes no new trades. An open position is closed at the next proven price."} />
        {error !== "" && <Banner tone="danger" text={error} />}
        {run.message !== "" && <Banner tone="warn" text={run.message} />}
        {live !== null && live.problem !== "" && <Banner tone="warn" text={live.problem} />}
        {live !== null && !live.feed && <InlineNote tone="warn" text="The live feed of this contract gives no proven prices now. The run waits and goes on by itself when it is back." />}
        {!paper && run.status === "running" && (
          <div className="of-progress">
            <progress aria-label="Backtest progress" max={1} value={covered} />
            <span className="ui-field-hint">{run.done === null ? "Reading the recording..." : `Worked through up to ${time(run.done)} IST`}</span>
          </div>
        )}
        {live !== null && (live.position === null
          ? <p>{`No open position. ${live.checked === null ? "The first bar has not ended yet." : `The last bar checked ended at ${istClock(live.checked)} IST.`}`}</p>
          : <Open position={live.position} unit={unit} />)}
        {result !== null && result.unrecorded_seconds > 0 && (
          <InlineNote tone="warn" text={`${lasted(result.unrecorded_seconds)} of this time were not recorded: ${result.gaps.slice(0, 5).map(([a, b]) => `${istClock(a, true)} to ${istClock(b, true)}`).join(", ")}${result.gaps.length + result.gaps_more > 5 ? " and more" : ""}. Nothing was opened then; a position that was open waited.`} />
        )}
        {(run.status !== "running" || paper) && (
          <>
            <div className="ui-kpi-grid">
              <KpiCard label="Net result" value={net(report.net_pnl)} context={`${unit}, ${percent(report.net_return)} of the capital`} />
              <KpiCard label="Trades" value={run.trades} context={run.trades === 0 ? "none finished" : `${report.won} with a gain (${percent(report.win_rate)})`} />
              <KpiCard label="Costs taken off" value={amount(`${-(Number(report.fees) + Number(report.funding))}`)} context={`${unit}: fees ${price(report.fees)}, funding ${price(report.funding)}`} />
              <KpiCard label="Largest fall" value={percent(report.max_drawdown)} context="of the account, between finished trades" />
            </div>
            {run.trades > 0 && (
              <p>
                {`Average trade ${amount(report.expectancy)} ${unit}; average gain ${amount(report.avg_win)}, average loss ${amount(report.avg_loss)}. Gains were ${report.profit_factor === null ? "not comparable with losses, as there were none" : `${Number(report.profit_factor).toFixed(2)} times the losses`}. `
                  + `Spread (${price(report.spread_cost)}) and slippage (${price(report.slippage_cost)}) are already in the prices.`}
              </p>
            )}
          </>
        )}
        {run.trades > 0 && run.trades < 30 && <p className="ui-field-hint">So few trades say little about a strategy, whichever way they ended.</p>}
      </section>

      {run.trades > 0 && (
        <section className="flow-panel" aria-label="Trades of the run">
          <header className="flow-panel-head"><h3>Trades</h3></header>
          <div className="of-scroll">
            <DataTable label="Paper trades" dense rows={run.trade_list} rowKey={(t) => String(t.seq)} columns={[
              { key: "show", label: "", pinned: true, render: (t) => <Button variant="ghost" aria-label={`Show trade ${t.seq}`} aria-pressed={trade?.seq === t.seq} onClick={() => show(t.seq)}>Show</Button> },
              { key: "seq", label: "No.", render: (t) => t.seq },
              { key: "side", label: "Side", render: (t) => side(t.side) },
              { key: "qty", label: `Size (${instrument.base_asset === "XAU" ? "oz" : instrument.base_asset})`, numeric: true, optional: true, render: (t) => t.qty },
              { key: "entry", label: "In (IST)", render: (t) => `${time(t.entry_at)} at ${price(t.entry_price)}` },
              { key: "exit", label: "Out (IST)", render: (t) => `${istClock(t.exit_at, true)} at ${price(t.exit_price)}` },
              { key: "why", label: "Ended because", render: (t) => t.exit_reason },
              { key: "net", label: `Net (${unit})`, numeric: true, render: (t) => net(t.net) },
            ]} />
          </div>
          {tradeError !== "" && <Banner tone="danger" text={tradeError} />}
          {trade !== null && <Trade trade={trade} unit={unit} onClose={() => setTrade(null)} onReplay={onReplay === undefined ? undefined : () => onReplay(instrument.instrument_id, trade.entry_at)} />}
          <div className="of-pair">
            <Parts label="By side" rows={report.by_side.map((r) => ({ ...r, name: r.side === "LONG" ? "Long" : "Short" }))} unit={unit} />
            <Parts label="By reason for the end" rows={report.by_exit.map((r) => ({ ...r, name: r.reason }))} unit={unit} />
          </div>
        </section>
      )}

      {run.notes.length > 0 && (
        <section className="flow-panel" aria-label="Refused and noted">
          <header className="flow-panel-head"><h3>Refused and noted</h3><span className="ui-field-hint">A reason that lasts is told once</span></header>
          <div className="of-scroll">
            <DataTable label="Refused entries" dense rows={run.notes} rowKey={(n) => `${n.at} ${n.detail}`} columns={[
              { key: "at", label: "Time (IST)", render: (n) => time(n.at) },
              { key: "what", label: "What", render: (n) => n.detail },
            ]} />
          </div>
        </section>
      )}
      {run.trades > 0 && <RunReviewPanel id={run.id} onOpenAiSettings={onOpenAiSettings} />}
    </>
  );
}

function Open({ position: p, unit }: { position: OpenPosition; unit: string }) {
  return (
    <div aria-label="Open position" role="group">
      <div className="ui-kpi-grid">
        <KpiCard label="Open position" value={<>{side(p.side)} {p.qty}</>} context={`in at ${price(p.entry_price)}, ${time(p.entry_at)} IST`} />
        <KpiCard label="Result so far" value={p.result === null ? "–" : net(p.result)} context={`${unit}, before fees${p.price === null ? "" : `, at ${price(p.price)}`}`} />
        <KpiCard label={p.trailed ? "Trailing stop" : "Stop"} value={price(p.stop)} context="closes the position there or worse" />
        <KpiCard label="Target" value={price(p.target)} context={p.target === null ? "the strategy has none" : "closes the position there"} />
      </div>
    </div>
  );
}

function Parts({ label, rows, unit }: { label: string; rows: { name: string; trades: number; won: number; net: string }[]; unit: string }) {
  return (
    <div>
      <h4>{label}</h4>
      <DataTable label={label} dense rows={rows} rowKey={(r) => r.name} columns={[
        { key: "name", label: label === "By side" ? "Side" : "Ended because", render: (r) => r.name },
        { key: "trades", label: "Trades", numeric: true, render: (r) => r.trades },
        { key: "won", label: "With a gain", numeric: true, render: (r) => r.won },
        { key: "net", label: `Net (${unit})`, numeric: true, render: (r) => net(r.net) },
      ]} />
    </div>
  );
}

const read = (fact: FlowFact | undefined) => (fact === undefined ? "–" : fact.value ?? <span className="ui-field-hint">{`Not known: ${fact.why}`}</span>);

/** What the app knew when it went in, beside what it knew at the last bar before the end. */
function Trade({ trade, unit, onClose, onReplay }: { trade: TradeDetail; unit: string; onClose: () => void; onReplay?: () => void }) {
  const out = new Map(trade.exit_features.map((f) => [f.id, f]));
  const t: PaperTrade = trade;
  return (
    <div className="of-trade" role="group" aria-label={`Trade ${t.seq}`}>
      <div className="flow-panel-head">
        <h3>{`Trade ${t.seq}`}</h3>
        {onReplay !== undefined && <Button onClick={onReplay}>Open in replay</Button>}
        <Button variant="ghost" onClick={onClose}>Close</Button>
      </div>
      <p>
        {side(t.side)}{` ${t.qty}, decided on the bar that ended at ${istClock(t.signal_at)} IST. Stop ${price(t.stop)}${t.target === null ? "" : `, target ${price(t.target)}`}. `}
        {`Before costs ${amount(t.gross)}, fees ${price(t.fees)}, funding ${price(t.funding)}, net ${amount(t.net)} ${unit}. Best on the way ${amount(t.best)}, worst ${amount(t.worst)}.`}
        {t.unseen_seconds > 0 && ` For ${lasted(t.unseen_seconds)} of it the order book was not seen.`}
      </p>
      <DataTable label={`Figures of trade ${t.seq}`} dense rows={trade.entry_features} rowKey={(f) => f.id} emptyMessage="No figures were kept." columns={[
        { key: "what", label: "Figure", render: (f) => f.label },
        { key: "in", label: "When it went in", render: (f) => read(f) },
        { key: "out", label: "At the last bar before the end", render: (f) => read(out.get(f.id)) },
      ]} />
    </div>
  );
}
