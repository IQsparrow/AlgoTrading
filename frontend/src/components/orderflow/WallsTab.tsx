import { useCallback, useEffect, useMemo, useState } from "react";
import { errorMessage } from "../../api/client";
import { PROFILE_INTERVALS, type FeedInstrument, type ProfileInterval } from "../../api/orderflowFeed";
import { getStructure, getWalls, type FlowStructure, type FlowWall, type FlowWalls, type WallEvent, type WallSide } from "../../api/orderflowWalls";
import { END_NAMES, EVENT_NAMES, flowMarks, lasting, nearestWall, structureRows, type Layers } from "../../lib/flowMarks";
import { formatMoney } from "../../lib/format";
import { istClock, istDay } from "../../lib/orderflow";
import { Banner } from "../ui/Banner";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { BAR_MS, INTERVAL_NAMES, price } from "./text";
import { WallAlertsPanel } from "./WallAlertsPanel";
import { WallsChart } from "./WallsChart";

const WALLS_POLL_MS = 1000;
const BARS_POLL_MS = 2000;
const GAPS = [1, 5, 10, 20, 50, 100];
const SWINGS = [2, 3, 5, 10];
const LAYERS: { id: keyof Layers; label: string }[] = [
  { id: "walls", label: "Walls" }, { id: "gaps", label: "Price gaps" }, { id: "structure", label: "Swings and breaks" }, { id: "candidates", label: "Candidates" },
];
const side = (s: WallSide) => <span className={s === "BID" ? "up" : "down"}>{s === "BID" ? "Buy" : "Sell"}</span>;
const whole = (text: string) => Number(text).toLocaleString("en-US", { maximumFractionDigits: 3 });
const amount = (text: string) => (Number(text) === 0 ? "–" : whole(text));

/** What happened to the quantity, in words. */
function detail(e: WallEvent): string {
  if (e.kind === "WALL_EXPIRED") return e.end === null ? "" : END_NAMES[e.end];
  if (e.kind === "WALL_MIGRATED") return `One like it was withdrawn at ${price(e.from_price)}`;
  if (e.kind === "WALL_CREATED") return "";
  const parts: [string, string][] = [[e.traded, "traded"], [e.withdrawn, "withdrawn"], [e.unexplained, "not explained, data missing"], [e.replenished, "came back after trades"], [e.added, "new"]];
  return parts.filter(([qty]) => Number(qty) !== 0).map(([qty, what]) => `${amount(qty)} ${what}`).join(", ");
}

/** Large resting orders and what became of them, price gaps, structure and candidates (OF-901 to OF-903). */
export function WallsTab({ instrument, replay, owner = false }: { instrument: FeedInstrument; replay?: string; owner?: boolean }) {
  const id = instrument.instrument_id;
  const tick = Number(instrument.tick_size);
  const digits = instrument.tick_size.split(".")[1]?.length ?? 0;
  const [interval, setInterval] = useState<ProfileInterval>("1m");
  const [minScore, setMinScore] = useState(0);
  const [minGap, setMinGap] = useState(5);
  const [swing, setSwing] = useState(3);
  const [layers, setLayers] = useState<Layers>({ walls: true, gaps: true, structure: true, candidates: true });
  const [found, setFound] = useState<FlowWalls | null>(null);
  const [structure, setStructure] = useState<FlowStructure | null>(null);
  const [errors, setErrors] = useState({ walls: "", bars: "" });

  const poll = useCallback((load: (signal: AbortSignal) => void, every: number) => {
    const controller = new AbortController();
    load(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(controller.signal); }, every);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);

  useEffect(() => poll((signal) => {
    getWalls(id, minScore, signal, replay).then((next) => {
      if (signal.aborted) return;
      setFound(next);
      setErrors((e) => ({ ...e, walls: "" }));
    }).catch((err: unknown) => {
      if (signal.aborted) return;
      setFound(null); // never leave old figures on screen as if they were current
      setErrors((e) => ({ ...e, walls: errorMessage(err) }));
    });
  }, WALLS_POLL_MS), [poll, id, replay, minScore]);

  useEffect(() => poll((signal) => {
    getStructure(id, { interval, swing, minGap }, signal, replay).then((next) => {
      if (signal.aborted) return;
      setStructure(next);
      setErrors((e) => ({ ...e, bars: "" }));
    }).catch((err: unknown) => {
      if (signal.aborted) return;
      setStructure(null);
      setErrors((e) => ({ ...e, bars: errorMessage(err) }));
    });
  }, BARS_POLL_MS), [poll, id, replay, interval, swing, minGap]);

  const marks = useMemo(() => flowMarks(found?.walls ?? [], structure, layers), [found, structure, layers]);
  const bars = useMemo(() => structure?.bars ?? [], [structure]);
  const rows = useMemo(() => (structure === null ? [] : structureRows(structure)), [structure]);
  const standing = found?.walls.filter((w) => w.ended === null) ?? [];
  const ended = found?.walls.filter((w) => w.ended !== null) ?? [];
  const base = instrument.base_asset;
  const card = (of: WallSide, name: string) => {
    const wall = nearestWall(standing, of);
    return <KpiCard label={name} value={price(wall?.price)} context={wall === null ? "none in reach" : `${amount(wall.qty)} ${base}, ${wall.distance} from the mid`} />;
  };
  const share = (of: WallSide, name: string) => {
    const around = found?.around[of];
    return <KpiCard label={name} value={around?.concentration == null ? "–" : `${around.concentration}%`} context={around?.threshold == null ? "no proven book" : `a wall is above ${amount(around.threshold)} ${base} now`} />;
  };
  const history: TableColumn<FlowWall>[] = [
    { key: "traded", label: "Traded", numeric: true, render: (w) => amount(w.traded) },
    { key: "withdrawn", label: "Withdrawn", numeric: true, render: (w) => amount(w.withdrawn) },
    { key: "replenished", label: "Came back", numeric: true, optional: true, render: (w) => amount(w.replenished) },
    { key: "added", label: "New", numeric: true, optional: true, render: (w) => amount(w.added) },
    { key: "unexplained", label: "Not explained", numeric: true, optional: true, render: (w) => amount(w.unexplained) },
  ];
  const since = (w: FlowWall) => `${w.since_known ? "" : "at least "}${lasting(w.seconds)}`;
  return (
    <>
      <section className="flow-panel" aria-label="Walls and gaps">
        <header className="flow-panel-head of-controls">
          <h3>Walls, price gaps and structure</h3>
          <SelectField label="Bar" value={interval} onValueChange={(v) => setInterval(v as ProfileInterval)} options={PROFILE_INTERVALS.map((i) => ({ value: i, label: INTERVAL_NAMES[i] }))} />
          <SelectField label="Wall score from" value={String(minScore)} onValueChange={(v) => setMinScore(Number(v))} options={[0, 40, 60, 80].map((s) => ({ value: String(s), label: s === 0 ? "Any" : String(s) }))} />
          <SelectField label="Smallest price gap" value={String(minGap)} onValueChange={(v) => setMinGap(Number(v))} options={GAPS.map((g) => ({ value: String(g), label: (g * tick).toFixed(digits) }))} />
          <SelectField label="Bars around a swing" value={String(swing)} onValueChange={(v) => setSwing(Number(v))} options={SWINGS.map((s) => ({ value: String(s) }))} />
        </header>
        {errors.walls !== "" && <Banner tone="danger" text={`Could not read the walls: ${errors.walls}`} />}
        {errors.bars !== "" && <Banner tone="danger" text={`Could not read the bars: ${errors.bars}`} />}
        <div className="ui-kpi-grid">
          {card("BID", "Nearest buy wall")}
          {card("ASK", "Nearest sell wall")}
          {share("BID", "Largest price's share of bids")}
          {share("ASK", "Largest price's share of asks")}
        </div>
        {found !== null && !found.usable && (
          <InlineNote tone="warn" text={`The order book is not proven right now. ${found.as_of === null ? "No walls are known yet." : `The walls are as of ${istClock(found.as_of, true)} IST.`}`} />
        )}
        <fieldset className="of-layers">
          <legend>Show on the chart</legend>
          {LAYERS.map((layer) => (
            <label key={layer.id}><input type="checkbox" checked={layers[layer.id]} onChange={(e) => setLayers((l) => ({ ...l, [layer.id]: e.target.checked }))} /> {layer.label}</label>
          ))}
        </fieldset>
        <WallsChart label={`${instrument.symbol}, ${INTERVAL_NAMES[interval]} bars with walls, price gaps and structure. The same figures are in the tables below.`}
          bars={bars} stepMs={BAR_MS[structure?.interval ?? interval]} marks={marks} digits={digits} tick={tick} />
        <div className="of-heat-key of-profile-key">
          <span><i className="of-line-key is-buy" />Buy wall</span>
          <span><i className="of-line-key is-sell" />Sell wall (pale: ended)</span>
          <span><i className="of-row-key is-gap" />Open price gap</span>
          <span><i className="of-line-key is-poc" />BOS, CHoCH</span>
          <span><i className="of-line-key is-dashed" />Divergence candidate</span>
          <span><i className="of-line-key is-partial" />Partial bar</span>
        </div>
        <p className="ui-field-hint">
          A wall is a resting quantity above {found?.percent ?? 99}% of the levels within {found?.reach ?? "reach"} of the price, for 5 seconds or more. This is the public order book, added up for each price: it does not show who placed an order, why it went or what is hidden. A price gap (fair value gap) is a space that a bar jumped over. Structure and candidates use finished bars only, and are patterns to look at, not forecasts.
        </p>
      </section>

      <div className="of-pair">
        <section className="flow-panel" aria-label="Standing walls">
          <header className="flow-panel-head"><h3>Standing now</h3></header>
          <div className="of-scroll">
            <DataTable label="Walls that stand now" dense rows={standing} rowKey={(w) => String(w.number)} emptyMessage="No wall stands near the price." columns={[
              { key: "price", label: "Price", numeric: true, render: (w) => <span className={w.side === "BID" ? "up" : "down"}>{price(w.price)}</span> },
              { key: "side", label: "Side", render: (w) => side(w.side) },
              { key: "qty", label: `Now (${base})`, numeric: true, render: (w) => amount(w.qty) },
              { key: "time", label: "Stands", numeric: true, render: since },
              { key: "score", label: "Score", numeric: true, render: (w) => <span title={`Size ${w.score_size} of 40, time ${w.score_time} of 30, nearness ${w.score_distance} of 30`}>{w.score}</span> },
              { key: "distance", label: "Distance", numeric: true, optional: true, render: (w) => w.distance ?? "–" },
              ...history,
            ]} />
          </div>
          <p className="ui-field-hint">The score adds size (up to 40), time (30) and nearness (30). It says how much a wall stands out, nothing about what comes next.</p>
        </section>
        <section className="flow-panel" aria-label="Ended walls">
          <header className="flow-panel-head"><h3>Ended</h3></header>
          <div className="of-scroll">
            <DataTable label="Walls that ended" dense rows={ended} rowKey={(w) => String(w.number)} emptyMessage="No wall has ended yet." columns={[
              { key: "price", label: "Price", numeric: true, render: (w) => <span className={w.side === "BID" ? "up" : "down"}>{price(w.price)}</span> },
              { key: "ended", label: "Ended (IST)", numeric: true, render: (w) => istClock(w.ended ?? "", true) },
              { key: "end", label: "How", render: (w) => (w.moved_to === null ? w.end !== null && END_NAMES[w.end] : `Withdrawn, then ${formatMoney(w.moved_to)}`) },
              { key: "peak", label: `Largest (${base})`, numeric: true, optional: true, render: (w) => amount(w.peak) },
              { key: "time", label: "Stood", numeric: true, optional: true, render: since },
              ...history,
            ]} />
          </div>
        </section>
      </div>

      <div className="of-pair">
        <section className="flow-panel" aria-label="What happened to the walls">
          <header className="flow-panel-head"><h3>What happened</h3></header>
          <div className="of-scroll">
            <DataTable label="Latest changes of walls" dense rows={found?.events ?? []} rowKey={(e) => String(e.number)} emptyMessage="Nothing yet." columns={[
              { key: "at", label: "Time (IST)", numeric: true, render: (e) => istClock(e.at, true) },
              { key: "kind", label: "What", render: (e) => EVENT_NAMES[e.kind] },
              { key: "price", label: "Price", numeric: true, render: (e) => <span className={e.side === "BID" ? "up" : "down"}>{price(e.price)}</span> },
              { key: "qty", label: `Quantity (${base})`, numeric: true, render: (e) => (e.kind === "WALL_CREATED" || e.kind === "WALL_MIGRATED" || e.before === e.qty ? whole(e.qty) : `${whole(e.before)} → ${whole(e.qty)}`) },
              { key: "detail", label: "Why", render: detail },
            ]} />
          </div>
        </section>
        <section className="flow-panel" aria-label="Gaps, structure and candidates">
          <header className="flow-panel-head"><h3>Gaps, structure and candidates</h3></header>
          <div className="of-scroll">
            <DataTable label="Price gaps, breaks and candidates" dense rows={rows} rowKey={(r) => r.key} emptyMessage="None in these bars." columns={[
              { key: "known", label: "Known at (IST)", numeric: true, render: (r) => `${istDay(r.known)}, ${istClock(r.known)}` },
              { key: "what", label: "What", render: (r) => r.what },
              { key: "price", label: "Price", numeric: true, render: (r) => r.price },
              { key: "state", label: "State", render: (r) => r.state },
            ]} />
          </div>
          <p className="ui-field-hint">BOS: a close beyond the last swing, with the trend. CHoCH: the first close against it. The time is when it could be known, which is later than when it happened.</p>
        </section>
      </div>
      {replay === undefined && <WallAlertsPanel instrument={instrument} owner={owner} />}
    </>
  );
}
