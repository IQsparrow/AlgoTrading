import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { getRuns, startRun, type RunList, type RunSettings } from "../../api/orderflowPaper";
import { getReplayDays, type ReplayDay } from "../../api/orderflowReplay";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategySummary, StrategyVersion } from "../../api/types";
import { istClock, istDay } from "../../lib/orderflow";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { RunView } from "./RunView";
import type { FlowPick } from "./StrategyTab";
import { RUN_STATUS, amount, periodOf, toneOf } from "./text";
import { forSide } from "../../lib/strategyMarket";

const POLL_MS = 5000;
const LIVE = "live";
const ALL = "all ";
const keyOf = (day: ReplayDay) => `${day.day} ${day.instrument_id}`;

/** The fields of the form as typed. An empty limit means none. */
type Draft = Record<keyof RunSettings, string>;
const draftOf = (s: RunSettings) => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, v === null ? "" : String(v)])) as Draft;
const settingsOf = (d: Draft): RunSettings => ({
  ...d, slippage_ticks: Number(d.slippage_ticks), latency_ms: Number(d.latency_ms), leverage: Number(d.leverage),
  max_trade_loss: d.max_trade_loss.trim() || null, max_daily_loss: d.max_daily_loss.trim() || null,
});

/** Trades of a saved strategy on paper: on the live feed from now on, or over recorded time (phase 12). Nothing is ever sent to a venue. */
export function PaperTab({ instrument, pick, onPick, onOpenAiSettings, onReplay }: {
  instrument: FeedInstrument | null; pick: FlowPick | null; onPick: (next: FlowPick | null) => void;
  onOpenAiSettings?: () => void; onReplay?: (instrumentId: string, at: string) => void;
}) {
  const [strategies, setStrategies] = useState<StrategySummary[] | null>(null);
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [days, setDays] = useState<ReplayDay[]>([]);
  const [list, setList] = useState<RunList | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [where, setWhere] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [startError, setStartError] = useState("");
  const strategyId = pick?.strategyId ?? "";
  const versionId = pick?.versionId ?? "";

  const load = useCallback((signal?: AbortSignal) => getRuns(signal).then((next) => {
    if (signal?.aborted) return;
    setList(next);
    setDraft((d) => d ?? draftOf(next.defaults));
    setOpen((id) => id ?? next.runs[0]?.id ?? null);
    setError("");
  }).catch((err: unknown) => { if (!signal?.aborted) setError(`Could not read the runs: ${errorMessage(err)}`); }), []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const failed = (err: unknown) => { if (!signal.aborted) setStartError(errorMessage(err)); };
    listStrategies().then((found) => { if (!signal.aborted) setStrategies(forSide(found, "forex")); }).catch(failed);
    getReplayDays(signal).then((found) => { if (!signal.aborted) setDays(found); }).catch(failed);
    void load(signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(signal); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  useEffect(() => {
    setVersions([]);
    if (strategyId === "") return;
    let gone = false;
    listVersions(strategyId).then((found) => {
      if (gone) return;
      setVersions(found);
      if (found.length === 0) setStartError("This strategy has no saved version yet.");
      else if (!found.some((v) => v.id === versionId)) onPick({ strategyId, versionId: found[found.length - 1].id });
    }).catch((err: unknown) => { if (!gone) setStartError(errorMessage(err)); });
    return () => { gone = true; };
    // Only another strategy asks for the versions again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [strategyId]);

  const contracts = [...new Set(days.map((d) => d.instrument_id))].map((id) => days.filter((d) => d.instrument_id === id));
  const label = (d: ReplayDay) => `${d.symbol}${d.simulated ? " (simulated)" : ""}`;
  const places = [
    ...(instrument === null ? [] : [{ value: LIVE, label: `Live feed from now on, ${instrument.symbol}` }]),
    ...contracts.filter((c) => c.length > 1).map((c) => ({ value: ALL + c[0].instrument_id, label: `Backtest: all ${c.length} recorded days, ${label(c[0])}` })),
    ...days.map((d) => ({ value: keyOf(d), label: `Backtest: ${istDay(d.from)}, ${istClock(d.from)} to ${istClock(d.to)}, ${label(d)}` })),
  ];
  const place = places.some((p) => p.value === where) ? where : places[0]?.value ?? "";
  const live = place === LIVE;

  async function start() {
    if (draft === null || versionId === "") return;
    const common = { version_id: versionId, settings: settingsOf(draft) };
    const chosen = days.filter((d) => keyOf(d) === place || ALL + d.instrument_id === place);
    setBusy(true);
    setStartError("");
    try {
      const run = await startRun(live && instrument !== null
        ? { ...common, kind: "paper", instrument_id: instrument.instrument_id }
        : { ...common, kind: "backtest", instrument_id: chosen[0].instrument_id, from: chosen[chosen.length - 1].from, to: chosen[0].to }); // newest first
      setOpen(run.id);
      await load();
    } catch (err) {
      setStartError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const field = (key: keyof Draft, text: string, hint?: string) => draft !== null && (
    <FormField label={text} hint={hint} value={draft[key]} inputMode="decimal" disabled={busy} onValueChange={(v) => setDraft({ ...draft, [key]: v })} />
  );
  const unit = instrument?.quote_asset ?? "USDT";
  const shown = list?.runs.find((r) => r.id === open) ?? null;

  return (
    <>
      <section className="flow-panel" aria-label="New paper run">
        <header className="flow-panel-head"><h3>Try a strategy on paper</h3></header>
        <div className="of-form">
          <SelectField label="Strategy" value={strategyId} disabled={busy || strategies === null} onValueChange={(v) => { setStartError(""); onPick(v === "" ? null : { strategyId: v, versionId: "" }); }}
            options={[...(strategyId === "" ? [{ value: "", label: "Choose..." }] : []), ...(strategies ?? []).map((s) => ({ value: s.id, label: s.name }))]} />
          {versions.length > 1 && (
            <SelectField label="Version" value={versionId} disabled={busy} onValueChange={(v) => onPick({ strategyId, versionId: v })} options={[...versions].reverse().map((v) => ({ value: v.id, label: `v${v.version_int}` }))} />
          )}
          <SelectField label="Trade on" value={place} disabled={busy || places.length === 0} onValueChange={setWhere} options={places.length === 0 ? [{ value: "", label: "Nothing recorded yet" }] : places} />
          {field("capital", `Capital (${unit})`)}
        </div>
        <details className="of-more">
          <summary>Costs and limits</summary>
          <div className="of-form">
            {field("fee_percent", "Fee a side (%)", "Check your own rate at the exchange")}
            {field("slippage_ticks", "Slippage (ticks)", "On top of the order book")}
            {field("latency_ms", "Delay to the market (ms)")}
            {field("funding_percent", "Funding (%)", `Assumed cost every ${list?.funding_hours ?? 4} hours`)}
            {field("leverage", "Leverage (1 to 10)")}
            {field("max_qty", "Largest size (oz)")}
            {field("max_trade_loss", `Most one trade may lose (${unit})`, "Empty: no limit")}
            {field("max_daily_loss", `Stop for the day at a loss of (${unit})`, "Empty: no limit")}
          </div>
        </details>
        {startError !== "" && <Banner tone="danger" text={startError} onDismiss={() => setStartError("")} />}
        {instrument === null && <InlineNote text="The live feed is stopped, so only a backtest can start now." />}
        <div><Button variant="primary" busy={busy} busyLabel="Starting" disabled={draft === null || versionId === "" || place === ""} onClick={() => void start()}>{live ? "Start paper trading" : "Run the backtest"}</Button></div>
        <p className="ui-field-hint">
          Everything is simulated, and no order can leave the app. Signals and prices are those of the perpetual&apos;s own order book, not of spot XAUUSD. Money is in {unit} and stays apart from your INR paper accounts. Size, stop and target come from the strategy.
        </p>
      </section>

      <section className="flow-panel" aria-label="Paper runs">
        <header className="flow-panel-head"><h3>Runs</h3></header>
        {error !== "" && <Banner tone="danger" text={error} />}
        {list !== null && (
          <div className="of-scroll">
            <DataTable label="Paper runs" dense rows={list.runs} rowKey={(r) => r.id} emptyMessage="No run yet." columns={[
              { key: "show", label: "", pinned: true, render: (r) => <Button variant="ghost" aria-label={`Show the run of ${r.strategy.name}, ${periodOf(r)}`} aria-pressed={r.id === open} onClick={() => setOpen(r.id)}>Show</Button> },
              { key: "strategy", label: "Strategy", render: (r) => `${r.strategy.name} v${r.strategy.version}` },
              { key: "kind", label: "Kind", render: (r) => (r.kind === "paper" ? "Live paper" : "Backtest") },
              { key: "period", label: "Time (IST)", render: periodOf },
              { key: "status", label: "State", render: (r) => <StatusPill tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].text}</StatusPill> },
              { key: "trades", label: "Trades", numeric: true, render: (r) => r.trades },
              { key: "net", label: "Net result", numeric: true, render: (r) => <span className={toneOf(r.net)}>{`${amount(r.net)} ${r.instrument.quote_asset}`}</span> },
            ]} />
          </div>
        )}
      </section>

      {shown !== null && <RunView key={shown.id} id={shown.id} onChanged={() => void load()} onDeleted={() => { setOpen(null); void load(); }} onOpenAiSettings={onOpenAiSettings} onReplay={onReplay} />}
    </>
  );
}
