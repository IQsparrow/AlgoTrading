import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getIndiaFeed, getIndiaProviders, startIndiaFeed, stopIndiaFeed, type FlowState, type IndiaFeed, type IndiaFeedState, type IndiaHealth, type IndiaProvider, type IndiaSourceId } from "../../api/indiaOrderflow";
import { formatMoney } from "../../lib/format";
import { QUALITY, contractName } from "../../lib/indiaOrderflow";
import { istClock } from "../../lib/orderflow";
import type { PillTone } from "../../lib/shell";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { IndiaDomTab } from "./IndiaDomTab";
import { IndiaHeatmapTab } from "./IndiaHeatmapTab";
import { IndiaWatchTab } from "./IndiaWatchTab";

const POLL_MS = 1000;
const STATE: Record<IndiaFeedState, { text: string; tone: PillTone }> = {
  STOPPED: { text: "Stopped", tone: "grey" },
  CONNECTING: { text: "Connecting", tone: "amber" },
  LIVE: { text: "Connected", tone: "green" },
  RECONNECTING: { text: "Reconnecting", tone: "amber" },
  TOKEN_ENDED: { text: "Token ended", tone: "red" },
  PLAN_ENDED: { text: "Plan ended", tone: "red" },
};
const FLOW: Record<FlowState, string> = {
  VERIFIED_SUPPORTED: "Yes, from real trades",
  PARTIALLY_SUPPORTED: "In part",
  ESTIMATED_ONLY: "Only as an estimate",
  NOT_SUPPORTED: "No",
  NOT_YET_TESTED: "Not known yet",
};
const FAULT_STATE = { open: { text: "Open", tone: "amber" }, repaired: { text: "Repaired", tone: "green" }, lost: { text: "Lost", tone: "red" } } as const;
const count = (value: number | null) => (value === null ? "–" : value.toLocaleString("en-IN"));
const clock = (ms: number | null) => (ms === null ? "–" : istClock(new Date(ms).toISOString(), true));
const millis = (value: number | null) => (value === null ? "–" : `${count(value)} ms`);

/** Order flow for Indian futures and options (docs/indian-orderflow): its own feed, apart from the gold OrderFlow of Forex. Owners only, because the
 * broker's data may be shown to the account holder alone. Market data only: nothing here can place an order. */
export function IndiaFlowPanel({ role, tab, onOpenConnections }: { role: string | null; tab: string | null; onOpenConnections: () => void }) {
  if (role !== "owner") {
    return (
      <section className="flow" aria-label="Indian order flow">
        <header className="flow-head"><h2>Indian order flow</h2></header>
        <EmptyState message="This screen is for the server owner only. The broker's data terms do not allow showing it to other users." />
      </section>
    );
  }
  return <OwnerPanel tab={tab} onOpenConnections={onOpenConnections} />;
}

function OwnerPanel({ tab, onOpenConnections }: { tab: string | null; onOpenConnections: () => void }) {
  const [feed, setFeed] = useState<IndiaFeed | null>(null);
  const [providers, setProviders] = useState<IndiaProvider[]>([]);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [picked, setPicked] = useState<IndiaSourceId>("upstox");
  const [busy, setBusy] = useState(false);
  const [contractId, setContractId] = useState<string | null>(null);
  // A poll that was sent before Start or Stop must not overwrite the answer to it.
  const turn = useRef(0);

  const load = useCallback((signal?: AbortSignal) => {
    const mine = turn.current;
    return getIndiaFeed(signal).then((next) => {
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

  const reachable = feed !== null;
  useEffect(() => {
    if (!reachable) return; // read again when the server is back
    const controller = new AbortController();
    getIndiaProviders(controller.signal).then(setProviders).catch((err: unknown) => { if (!controller.signal.aborted) setActionError(errorMessage(err)); });
    return () => controller.abort();
  }, [reachable]);

  async function act(run: () => Promise<IndiaFeed>) {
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

  const running = feed?.running === true;
  const source = feed?.source ?? picked;
  const chosen = providers.find((p) => p.id === (running ? source : picked));
  const missing = running ? "" : chosen?.missing ?? "";
  const health = feed?.health ?? null;
  const contracts = (health?.instruments ?? []).filter((c) => c.kind !== "INDEX"); // an index has no order book
  const market = tab === "dom" || tab === "heatmap"; // the tabs of one contract
  const contract = contracts.find((c) => c.id === contractId) ?? contracts[0];

  return (
    <section className="flow" aria-label="Indian order flow">
      <header className="flow-head">
        <h2>Indian order flow</h2>
        {feed !== null && (
          <>
            {market && contract !== undefined && <SelectField label="Contract" value={contract.id} onValueChange={setContractId} options={contracts.map((c) => ({ value: c.id, label: contractName(c) }))} />}
            <SelectField label="Source" value={running ? source : picked} disabled={running || busy || providers.length === 0} onValueChange={(value) => setPicked(value as IndiaSourceId)}
              options={providers.length === 0 ? [{ value: picked, label: "Loading…" }] : providers.map((p) => ({ value: p.id, label: p.label }))} />
            {running
              ? <Button busy={busy} busyLabel="Stopping" onClick={() => void act(stopIndiaFeed)}>Stop</Button>
              : <Button variant="primary" busy={busy} busyLabel="Starting" disabled={!feed.enabled || chosen === undefined || missing !== ""} onClick={() => void act(() => startIndiaFeed(picked))}>Start</Button>}
          </>
        )}
      </header>

      {error !== "" && <Banner tone="danger" text={`Could not read the feed: ${error}`} />}
      {actionError !== "" && <Banner tone="danger" text={actionError} onDismiss={() => setActionError("")} />}
      {feed === null && error === "" && <p className="ui-field-hint" role="status">Loading the feed…</p>}
      {feed !== null && !feed.enabled && <InlineNote tone="warn" text="Indian order flow is turned off on this server (INDIAN_ORDERFLOW_ENABLED)." />}
      {feed !== null && !feed.mine && <InlineNote text="Another owner's feed is running. Its data is shown to that owner only." />}
      {feed !== null && feed.problem !== "" && <InlineNote tone="warn" text={feed.problem} />}
      {feed !== null && missing !== "" && <InlineNote tone="warn" text={missing} action={{ label: "Open Connections", onClick: onOpenConnections }} />}
      {feed !== null && feed.mine && health === null && feed.problem === "" && (running
        ? <p className="ui-field-hint" role="status">Reading the contract list…</p>
        : tab !== "watch" && <EmptyState message="The feed is stopped. Choose a source and press Start. The simulated market works at any hour and needs no token." />)}
      {health !== null && <FeedState health={health} />}
      {health !== null && feed !== null && feed.not_listed.length > 0 && <InlineNote tone="warn" text={`Not in today's contract file, so not followed: ${feed.not_listed.join(", ")}.`} />}
      {reachable && tab === "watch" && <IndiaWatchTab running={running && feed.mine} onSaved={() => { turn.current += 1; void load(); }} />}
      {health !== null && tab === "health" && <Health health={health} />}
      {health !== null && market && (contract === undefined
        ? <p className="ui-field-hint" role="status">Waiting for the first contract…</p>
        : tab === "heatmap" ? <IndiaHeatmapTab key={contract.id} contract={contract} simulated={health.provider.simulated} /> : <IndiaDomTab key={contract.id} contract={contract} />)}
    </section>
  );
}

/** Above every tab: what the numbers are, and whether they arrive. */
function FeedState({ health }: { health: IndiaHealth }) {
  const state = STATE[health.state];
  const can = health.provider;
  return (
    <>
      <div className="flow-panel-head" aria-label="Feed state">
        <StatusPill tone={state.tone}>{state.text}</StatusPill>
        <Badge variant={can.simulated ? "synthetic" : "real"}>{can.simulated ? "SYNTHETIC" : "REAL"}</Badge>
        <span className="ui-field-hint">{`${can.label}. ${can.depth_levels} bids and ${can.depth_levels} asks for each contract; what rests further out is not known.`}</span>
      </div>
      {health.reason !== "" && <InlineNote tone={state.tone === "red" ? "danger" : "warn"} text={health.reason} />}
      {health.left_out.length > 0 && <InlineNote tone="warn" text={`${health.left_out.length} contracts did not fit in the limit and are not streamed.`} />}
    </>
  );
}

function Health({ health }: { health: IndiaHealth }) {
  const can = health.provider;
  return (
    <>
      <section className="flow-panel" aria-label="Feed health">
        <header className="flow-panel-head"><h3>Feed health</h3></header>
        <dl className="flow-summary is-three">
          <div><dt>Last message (IST)</dt><dd className="ui-number">{clock(health.last_message_ms)}</dd></div>
          <div><dt>Messages</dt><dd className="ui-number">{count(health.messages)}</dd></div>
          <div><dt>Longest delay</dt><dd className="ui-number">{millis(health.max_delay_ms)}</dd></div>
          <div><dt>Reconnects</dt><dd className="ui-number">{count(health.reconnects)}</dd></div>
          <div><dt>Refused as invalid</dt><dd className="ui-number">{count(health.invalid + health.instruments.reduce((sum, line) => sum + line.invalid, 0))}</dd></div>
          <div><dt>Footprint, delta and CVD</dt><dd>{FLOW[can.flow_state]}</dd></div>
        </dl>
        <p className="ui-field-hint">{can.trades === "NONE"
          ? "This feed sends no single trades and never says who bought or sold, so footprint, delta and CVD can be estimates at best. That is decided after a full market session is measured."
          : "This feed sends single trades."}</p>
      </section>

      <section className="flow-panel" aria-label="Contracts on the feed">
        <header className="flow-panel-head"><h3>Contracts</h3></header>
        <DataTable label="Contracts on the feed" dense rows={health.instruments} rowKey={(line) => line.id} emptyMessage="Waiting for the first contract." columns={[
          { key: "contract", label: "Contract", render: (line) => contractName(line) },
          { key: "state", label: "State", render: (line) => <StatusPill tone={QUALITY[line.quality].tone}>{QUALITY[line.quality].text}</StatusPill> },
          { key: "price", label: "Last price", numeric: true, render: (line) => (line.last_price === null ? "–" : formatMoney(line.last_price)) },
          { key: "levels", label: "Bids / asks", numeric: true, render: (line) => (line.kind === "INDEX" ? "–" : `${line.bid_levels} / ${line.ask_levels}`) },
          { key: "rate", label: "Updates a minute", numeric: true, render: (line) => count(line.updates_last_minute) },
          { key: "delay", label: "Delay", numeric: true, render: (line) => millis(line.delay_ms) },
          { key: "why", label: "Why", pinned: true, render: (line) => line.reason || "–" },
          { key: "last", label: "Last message (IST)", numeric: true, optional: true, render: (line) => clock(line.last_message_ms) },
          { key: "volume", label: "Volume today", numeric: true, optional: true, render: (line) => count(line.day_volume) },
          { key: "oi", label: "Open interest", numeric: true, optional: true, render: (line) => count(line.open_interest) },
          { key: "lot", label: "Lot size", numeric: true, optional: true, render: (line) => count(line.lot_size) },
          { key: "trades", label: "Every trade seen", optional: true, render: (line) => (line.kind === "INDEX" ? "–" : FLOW[line.check.every_trade]) },
        ]} />
      </section>

      <section className="flow-panel" aria-label="Faults">
        <header className="flow-panel-head"><h3>Faults</h3></header>
        <DataTable label="Faults of the Indian feed" dense rows={health.faults} rowKey={(fault) => `${fault.started_ms}:${fault.kind}`} emptyMessage="No fault since the start." columns={[
          { key: "time", label: "Time (IST)", render: (fault) => clock(fault.started_ms) },
          { key: "kind", label: "Fault", render: (fault) => (fault.kind === "disconnect" ? "Disconnected" : "Book refused") },
          { key: "state", label: "State", render: (fault) => <StatusPill tone={FAULT_STATE[fault.state].tone}>{FAULT_STATE[fault.state].text}</StatusPill> },
          { key: "end", label: "Over at (IST)", render: (fault) => clock(fault.ended_ms) },
          { key: "detail", label: "What happened", render: (fault) => (fault.repeats > 0 ? `${fault.detail} (${fault.repeats + 1} times)` : fault.detail) },
        ]} />
      </section>
    </>
  );
}
