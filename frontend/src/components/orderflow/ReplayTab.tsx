import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, errorMessage } from "../../api/client";
import { changeReplay, closeReplay, getReplay, getReplayDays, openReplay, REPLAY_SPEEDS, type ReplayDay, type ReplaySpeed, type ReplayState } from "../../api/orderflowReplay";
import { istClock, istDay } from "../../lib/orderflow";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { Tabs } from "../ui/Tabs";
import { AnalystTab } from "./AnalystTab";
import { DeltaTab } from "./DeltaTab";
import { DomTab } from "./DomTab";
import { FootprintTab } from "./FootprintTab";
import { HeatmapTab } from "./HeatmapTab";
import { ProfileTab } from "./ProfileTab";
import { FEED_STATUS } from "./text";
import { StrategyTab, type FlowPick } from "./StrategyTab";
import { WallsTab } from "./WallsTab";

const POLL_MS = 1000;
const SETTLE_MS = 300; // after the last move of the slider
const MINUTE = 60_000;
const START_MINUTES = 10; // so that a chart has something to show at once
const VIEWS = [{ id: "heatmap", label: "Heatmap" }, { id: "footprint", label: "Footprint" }, { id: "dom", label: "DOM" }, { id: "delta", label: "Delta and CVD" }, { id: "profile", label: "Volume profile" }, { id: "walls", label: "Walls and gaps" }, { id: "strategy", label: "Strategy check" }, { id: "analyst", label: "AI analyst" }];

/** A recorded moment to open at once, for example a paper trade. */
export interface ReplayMoment { instrumentId: string; at: string }

const keyOf = (day: ReplayDay) => `${day.day} ${day.instrument_id}`;
const ms = (iso: string) => new Date(iso).getTime();
const iso = (at: number) => new Date(at).toISOString();
const clock = (at: string) => istClock(at, true);

/**
 * A recorded day on the same screens as the live feed (OF-702). A replay is its own object on the server with its own connections;
 * nothing here reads or changes the live feed.
 */
export function ReplayTab({ pick, onPick, onOpenAiSettings, moment = null, onMomentUsed }: {
  pick: FlowPick | null; onPick: (next: FlowPick | null) => void; onOpenAiSettings?: () => void; moment?: ReplayMoment | null; onMomentUsed?: () => void;
}) {
  const [days, setDays] = useState<ReplayDay[] | null>(null);
  const [picked, setPicked] = useState("");
  const [day, setDay] = useState<ReplayDay | null>(null);
  const [replay, setReplay] = useState<ReplayState | null>(null);
  const [view, setView] = useState("heatmap");
  const [draft, setDraft] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  // An answer asked for before a button was pressed must not overwrite the answer to the button.
  const turn = useRef(0);
  const settle = useRef(0);
  const id = replay?.id ?? null;

  const loadDays = useCallback((signal?: AbortSignal) => getReplayDays(signal).then((found) => {
    if (signal?.aborted) return;
    setDays(found);
    setError("");
  }).catch((err: unknown) => { if (!signal?.aborted) setError(`Could not read the recorded days: ${errorMessage(err)}`); }), []);

  useEffect(() => {
    const controller = new AbortController();
    void loadDays(controller.signal);
    return () => controller.abort();
  }, [loadDays]);

  const failed = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 404) {
      setReplay(null);
      setError("This replay is closed: nobody used it for 15 minutes, or it was opened again elsewhere. Open the day again.");
    } else setError(errorMessage(err));
  }, []);

  useEffect(() => {
    if (id === null) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible") return;
      const mine = turn.current;
      getReplay(id, controller.signal).then((next) => { if (mine === turn.current && !controller.signal.aborted) setReplay(next); })
        .catch((err: unknown) => { if (mine === turn.current && !controller.signal.aborted) failed(err); });
    }, POLL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      window.clearTimeout(settle.current);
      void closeReplay(id).catch(() => undefined); // it closes by itself when this does not arrive
    };
  }, [id, failed]);

  async function act(name: string, run: () => Promise<ReplayState>) {
    const mine = turn.current += 1;
    setBusy(name);
    try {
      const next = await run();
      if (mine === turn.current) { setReplay(next); setError(""); }
    } catch (err) {
      if (mine === turn.current) failed(err);
    } finally {
      if (mine === turn.current) { turn.current += 1; setBusy(""); setDraft(null); }
    }
  }

  const chosen = days?.find((d) => keyOf(d) === picked) ?? days?.[0] ?? null;
  function open(which: ReplayDay, at = ms(which.from) + START_MINUTES * MINUTE) {
    setDay(which);
    void act("open", () => openReplay(which, iso(Math.min(at, ms(which.to)))));
  }

  const listed = days !== null;
  useEffect(() => {
    if (moment === null || days === null) return;
    onMomentUsed?.(); // coming back to this tab later must not open it again
    const at = ms(moment.at);
    const holds = days.find((d) => d.instrument_id === moment.instrumentId && ms(d.from) <= at && at <= ms(d.to));
    if (holds === undefined) return setError("That moment is not among the finished recordings. The running hour can be replayed once it is over.");
    setPicked(keyOf(holds));
    open(holds, at);
    // Once for each moment, when the list of days is there.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moment, listed]);

  function jump(at: number, wait = 0) {
    if (replay === null) return;
    const to = Math.min(Math.max(at, ms(replay.from)), ms(replay.to));
    setDraft(to);
    window.clearTimeout(settle.current);
    settle.current = window.setTimeout(() => void act("jump", () => changeReplay(replay.id, { at: iso(to) })), wait);
  }

  if (days === null) return error !== "" ? <Banner tone="danger" text={error} action={{ label: "Try again", onClick: () => void loadDays() }} /> : <p className="ui-field-hint" role="status">Loading the recorded days…</p>;
  if (chosen === null) {
    return <EmptyState message="No recording is finished yet. Switch the recording on in Data health; each hour can be replayed once it is over." />;
  }

  const at = draft ?? (replay?.at == null ? null : ms(replay.at));
  const status = replay === null ? null : FEED_STATUS[replay.status];
  const loading = busy === "open" || busy === "jump" || replay?.loading === true;
  const Shown = view === "footprint" ? FootprintTab : view === "dom" ? DomTab : view === "delta" ? DeltaTab : view === "profile" ? ProfileTab : view === "walls" ? WallsTab : HeatmapTab;
  return (
    <>
      {error !== "" && <Banner tone="danger" text={error} onDismiss={() => setError("")} />}
      <section className="flow-panel" aria-label="Replay">
        <header className="flow-panel-head of-controls">
          <h3>Recorded day</h3>
          <SelectField label="Day (IST)" value={keyOf(chosen)} disabled={busy === "open"} onValueChange={setPicked}
            options={days.map((d) => ({ value: keyOf(d), label: `${istDay(d.from)}, ${d.symbol}${d.simulated ? " (simulated)" : ""}` }))} />
          <Button variant={replay === null ? "primary" : "secondary"} busy={busy === "open"} busyLabel="Loading" onClick={() => open(chosen)}>Open</Button>
          {replay !== null && <Button disabled={busy === "open"} onClick={() => { setReplay(null); void loadDays(); }}>Close</Button>}
        </header>
        {replay === null ? (
          <p className="ui-field-hint">{`Recorded from ${istClock(chosen.from)} to ${istClock(chosen.to)} IST${chosen.recorded.length > 1 ? `, in ${chosen.recorded.length} parts` : ""}. The running hour can be replayed once it is over.`}</p>
        ) : (
          <>
            <div className="flow-panel-head" aria-label="Replay state">
              <Badge variant="review">REPLAY</Badge>
              {replay.instrument.simulated && <Badge variant="synthetic">SYNTHETIC</Badge>}
              <strong>{replay.instrument.symbol}</strong>
              <span className="ui-number of-replay-time">{at === null ? "–" : `${istDay(iso(at))}, ${clock(iso(at))} IST`}</span>
              {loading ? <StatusPill tone="amber">Loading</StatusPill>
                : status !== null && <StatusPill tone={status.tone}>{replay.status === "DISCONNECTED" ? "No data at this time" : status.text}</StatusPill>}
            </div>
            <div className="of-replay-line">
              <div className="of-replay-track" aria-hidden="true">
                {day?.recorded.map(([from, to]) => {
                  const whole = Math.max(1, ms(replay.to) - ms(replay.from));
                  return <span key={from} style={{ left: `${((ms(from) - ms(replay.from)) / whole) * 100}%`, width: `${((ms(to) - ms(from)) / whole) * 100}%` }} />;
                })}
              </div>
              <input type="range" aria-label="Moment of the day" min={ms(replay.from)} max={ms(replay.to)} step={1000} value={at ?? ms(replay.from)}
                aria-valuetext={at === null ? undefined : `${clock(iso(at))} IST`} onChange={(event) => jump(Number(event.target.value), SETTLE_MS)} />
              <div className="of-replay-ends ui-number"><span>{istClock(replay.from)}</span><span>{istClock(replay.to)}</span></div>
            </div>
            <div className="of-replay-buttons">
              <Button variant="primary" disabled={replay.ended || busy === "open"} onClick={() => void act("play", () => changeReplay(replay.id, { playing: !replay.playing }))}>{replay.playing ? "Pause replay" : "Play"}</Button>
              <Button disabled={at === null} aria-label="Back one minute" onClick={() => at !== null && jump(at - MINUTE)}>−1 min</Button>
              <Button disabled={at === null || replay.ended} aria-label="Forward one minute" onClick={() => at !== null && jump(at + MINUTE)}>+1 min</Button>
              <SelectField label="Speed" value={String(replay.speed)} onValueChange={(value) => void act("speed", () => changeReplay(replay.id, { speed: Number(value) as ReplaySpeed }))}
                options={REPLAY_SPEEDS.map((s) => ({ value: String(s), label: s === 1 ? "1× (as it was)" : `${s}×` }))} />
            </div>
            {replay.error !== "" && <InlineNote tone="danger" text={replay.error} />}
            {replay.ended && <InlineNote text="This is the end of the recorded time." />}
            {replay.reason !== "" && <InlineNote tone="warn" text={replay.reason} />}
            {replay.skipped !== null && !replay.ended && <InlineNote text={`Jumped from ${clock(replay.skipped[0])} to ${clock(replay.skipped[1])} IST: nothing was recorded in between.`} />}
          </>
        )}
      </section>
      {replay !== null && replay.at !== null && (
        <>
          <Tabs label="Replay view" items={VIEWS} value={view} onChange={setView} />
          {view === "strategy"
            ? <StrategyTab key={replay.id} instrument={replay.instrument} replay={replay.id} pick={pick} onPick={onPick} />
            : view === "analyst" ? <AnalystTab key={replay.id} instrument={replay.instrument} replay={replay.id} pick={pick} onPick={onPick} onOpenAiSettings={onOpenAiSettings} />
            : <Shown key={`${replay.id} ${view}`} instrument={replay.instrument} replay={replay.id} />}
        </>
      )}
    </>
  );
}
