import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getOrderFlowFeed, getOrderFlowInstruments, startOrderFlowFeed, stopOrderFlowFeed, type FeedSource, type FeedSourceId, type OrderFlowFeed } from "../../api/orderflowFeed";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { AnalystTab } from "./AnalystTab";
import { DataHealthTab } from "./DataHealthTab";
import { DeltaTab } from "./DeltaTab";
import { DomTab } from "./DomTab";
import { FootprintTab } from "./FootprintTab";
import { HeatmapTab } from "./HeatmapTab";
import { Overview } from "./Overview";
import { PaperTab } from "./PaperTab";
import { ProfileTab } from "./ProfileTab";
import { ReplayTab, type ReplayMoment } from "./ReplayTab";
import { StrategyTab, type FlowPick } from "./StrategyTab";
import { WallsTab } from "./WallsTab";
import { FEED_STATUS } from "./text";

const POLL_MS = 1000;
const LIST_RETRY_MS = 5000;

/** OrderFlow (docs/orderflow). A replay stands apart from the live feed: no state, control or connection is shared. */
export function OrderFlowPanel({ role, tab, pick = null, onPick = () => undefined, onOpenAiSettings, moment = null, onReplay, onMomentUsed }: {
  role: string | null; tab: string; pick?: FlowPick | null; onPick?: (next: FlowPick | null) => void; onOpenAiSettings?: () => void;
  /** A recorded moment another tab asked for, and how a tab asks for one. */
  moment?: ReplayMoment | null; onReplay?: (moment: ReplayMoment) => void; onMomentUsed?: () => void;
}) {
  if (tab !== "replay") return <LiveFeed role={role} tab={tab} pick={pick} onPick={onPick} onOpenAiSettings={onOpenAiSettings} onReplay={onReplay} />;
  return (
    <section className="flow" aria-label="OrderFlow replay">
      <header className="flow-head"><h2>OrderFlow replay</h2></header>
      <ReplayTab pick={pick} onPick={onPick} onOpenAiSettings={onOpenAiSettings} moment={moment} onMomentUsed={onMomentUsed} />
    </section>
  );
}

/**
 * The controls and state of the one live feed, above the open tab. Market data only: no order can be placed here. The simulated
 * source is always the owner's choice; a real feed that fails says so and never turns into simulated numbers.
 */
function LiveFeed({ role, tab, pick, onPick, onOpenAiSettings, onReplay }: {
  role: string | null; tab: string; pick: FlowPick | null; onPick: (next: FlowPick | null) => void; onOpenAiSettings?: () => void; onReplay?: (moment: ReplayMoment) => void;
}) {
  const owner = role === "owner";
  const [feed, setFeed] = useState<OrderFlowFeed | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [picked, setPicked] = useState<FeedSourceId>("binance");
  const [symbol, setSymbol] = useState<string | null>(null);
  const [offered, setOffered] = useState<FeedSource[] | null>(null);
  const [busy, setBusy] = useState(false);
  // A poll that was sent before Start or Stop must not overwrite the answer to it.
  const turn = useRef(0);

  const load = useCallback((signal?: AbortSignal) => {
    const mine = turn.current;
    return getOrderFlowFeed(signal).then((next) => {
      if (mine !== turn.current) return;
      setFeed(next);
      setError("");
    }).catch((err: unknown) => {
      if (signal?.aborted || mine !== turn.current) return;
      setFeed(null); // never leave old prices on screen as if they were current
      setError(errorMessage(err));
    });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(controller.signal); }, POLL_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  useEffect(() => {
    if (!owner) return;
    const controller = new AbortController();
    let retry = 0;
    // Without this list the source's first choice can still be started, so a failure only means: ask again.
    const read = () => void getOrderFlowInstruments(controller.signal).then(setOffered).catch(() => {
      if (!controller.signal.aborted) retry = window.setTimeout(read, LIST_RETRY_MS);
    });
    read();
    return () => { controller.abort(); window.clearTimeout(retry); };
  }, [owner]);

  async function act(run: () => Promise<OrderFlowFeed>) {
    setBusy(true);
    turn.current += 1;
    try {
      setFeed(await run());
      setActionError("");
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      turn.current += 1;
      setBusy(false);
    }
  }

  const status = feed === null ? null : FEED_STATUS[feed.status];
  const { instrument, flow } = feed ?? { instrument: null, flow: null };
  const source = feed?.running && feed.source ? feed.source : picked;
  const choices = offered?.find((s) => s.id === source);
  const contracts = choices?.instruments ?? [];
  const chosen = feed?.running ? instrument?.symbol ?? "" : symbol ?? contracts[0]?.symbol ?? "";

  return (
    <section className="flow" aria-label="OrderFlow">
      <header className="flow-head">
        <h2>OrderFlow</h2>
        {owner && feed !== null && (
          <>
            <SelectField label="Source" value={source} disabled={feed.running || busy}
              onValueChange={(value) => { setPicked(value as FeedSourceId); setSymbol(null); }} options={feed.sources.map((s) => ({ value: s.id, label: s.label }))} />
            {contracts.length > 0 && (
              <SelectField label="Contract" value={chosen} disabled={feed.running || busy} onValueChange={setSymbol}
                options={contracts.map((c) => ({ value: c.symbol, label: `${c.symbol} (${c.base_asset})` }))} />
            )}
            {feed.running
              ? <Button busy={busy} busyLabel="Stopping" onClick={() => void act(stopOrderFlowFeed)}>Stop</Button>
              : <Button variant="primary" busy={busy} busyLabel="Starting" disabled={!feed.enabled} onClick={() => void act(() => startOrderFlowFeed(picked, chosen || null))}>Start</Button>}
          </>
        )}
      </header>

      {error !== "" && <Banner tone="danger" text={`Could not read the feed: ${error}`} />}
      {actionError !== "" && <Banner tone="danger" text={actionError} onDismiss={() => setActionError("")} />}
      {feed === null && error === "" && <p className="ui-field-hint" role="status">Loading the feed…</p>}
      {feed !== null && !feed.enabled && <InlineNote tone="warn" text="OrderFlow is turned off on this server (ORDERFLOW_ENABLED)." />}
      {owner && feed !== null && !feed.running && choices !== undefined && choices.error !== "" && (
        <InlineNote tone="warn" text={`The contract list could not be read: ${choices.error}`} />
      )}
      {feed !== null && !feed.running && tab !== "health" && tab !== "paper" && (
        <EmptyState message={owner ? "The feed is stopped. Choose a source and press Start." : "The feed is stopped. The owner starts it here."} />
      )}

      {feed !== null && status !== null && feed.running && (
        <>
          <div className="flow-panel-head" aria-label="Feed state">
            <StatusPill tone={status.tone}>{status.text}</StatusPill>
            {instrument !== null && (
              <>
                <Badge variant={instrument.simulated ? "synthetic" : "real"}>{instrument.simulated ? "SYNTHETIC" : "REAL"}</Badge>
                <strong>{instrument.symbol}</strong>
                <span className="ui-field-hint">{`${instrument.base_asset} perpetual in ${instrument.quote_asset} on ${instrument.venue}. Not spot XAUUSD.`}</span>
              </>
            )}
          </div>
          {feed.reason !== "" && <InlineNote tone="warn" text={feed.reason} />}
          {flow !== null && !flow.complete && (
            <InlineNote tone="warn" text={`${flow.missing_trades === 0 ? "The trade stream is down, so newer trades are unknown." : `${flow.missing_trades.toLocaleString("en-IN")} trades never arrived since the start.`} Delta and CVD over that time are incomplete.`} />
          )}

          {tab === "health" || tab === "paper" ? null : tab === "overview" ? <Overview feed={feed} />
            : instrument === null ? <p className="ui-field-hint" role="status">Waiting for the contract…</p>
              : tab === "heatmap" ? <HeatmapTab key={instrument.instrument_id} instrument={instrument} />
                : tab === "footprint" ? <FootprintTab key={instrument.instrument_id} instrument={instrument} />
                  : tab === "dom" ? <DomTab key={instrument.instrument_id} instrument={instrument} />
                    : tab === "profile" ? <ProfileTab key={instrument.instrument_id} instrument={instrument} />
                      : tab === "walls" ? <WallsTab key={instrument.instrument_id} instrument={instrument} owner={owner} />
                      : tab === "strategy" ? <StrategyTab key={instrument.instrument_id} instrument={instrument} owner={owner} pick={pick} onPick={onPick} />
                      : tab === "analyst" ? <AnalystTab key={instrument.instrument_id} instrument={instrument} pick={pick} onPick={onPick} onOpenAiSettings={onOpenAiSettings} />
                      : <DeltaTab key={instrument.instrument_id} instrument={instrument} />}
        </>
      )}
      {tab === "health" && <DataHealthTab owner={owner} />}
      {tab === "paper" && feed !== null && (
        <PaperTab instrument={feed.running ? instrument : null} pick={pick} onPick={onPick} onOpenAiSettings={onOpenAiSettings}
          onReplay={onReplay === undefined ? undefined : (instrumentId, at) => onReplay({ instrumentId, at })} />
      )}
    </section>
  );
}
