import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { getIndicators, getVolumeProfile, PROFILE_INTERVALS, type FeedInstrument, type FlowIndicators, type FlowProfile, type ProfileInterval } from "../../api/orderflowFeed";
import { away, timesOnScreen, toIstField, type Range } from "../../lib/flowProfile";
import { formatMoney } from "../../lib/format";
import { istInputToIso } from "../../lib/mt5Tlb";
import { istClock, istDay } from "../../lib/orderflow";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";
import { KpiCard } from "../ui/KpiCard";
import { SelectField } from "../ui/SelectField";
import { ProfileChart } from "./ProfileChart";
import { BAR_MS, INTERVAL_NAMES, price, signed, toneOf } from "./text";

const POLL_MS = 2000;
const REPLAY_POLL_MS = 1000;
const SETTLE_MS = 80; // after the last move of the chart
const HOUR = 3_600_000;
const ROWS = [1, 2, 5, 10, 20, 50, 100];
type Kind = "session" | "visible" | "fixed";
const KINDS: { value: Kind; label: string }[] = [
  { value: "session", label: "Today (from 05:30 IST)" },
  { value: "visible", label: "What is on screen" },
  { value: "fixed", label: "From and to" },
];
interface Span { from: string | null; to: string | null }

/** Volume at each price, value area, VWAP, anchored VWAP and developing POC, all counted from trades (OF-803). */
export function ProfileTab({ instrument, replay }: { instrument: FeedInstrument; replay?: string }) {
  const id = instrument.instrument_id;
  const tick = Number(instrument.tick_size);
  const digits = instrument.tick_size.split(".")[1]?.length ?? 0;
  const [interval, setInterval] = useState<ProfileInterval>("1m");
  const [row, setRow] = useState(10);
  const [kind, setKind] = useState<Kind>("session");
  const [fixed, setFixed] = useState({ from: "", to: "" });
  const [anchor, setAnchor] = useState("");
  const [onScreen, setOnScreen] = useState<Span | null>(null);
  const [series, setSeries] = useState<FlowIndicators | null>(null);
  const [profile, setProfile] = useState<FlowProfile | null>(null);
  const [errors, setErrors] = useState({ series: "", profile: "" });
  const [hover, setHover] = useState<number | null>(null);
  const settle = useRef(0);
  const every = replay === undefined ? POLL_MS : REPLAY_POLL_MS;
  const anchorIso = istInputToIso(anchor);

  const poll = useCallback((load: (signal: AbortSignal) => void) => {
    const controller = new AbortController();
    load(controller.signal);
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") load(controller.signal); }, every);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [every]);

  useEffect(() => poll((signal) => {
    getIndicators(id, { interval, row, anchor: anchorIso }, signal, replay).then((next) => {
      if (signal.aborted) return;
      setSeries(next);
      setErrors((e) => ({ ...e, series: "" }));
    }).catch((err: unknown) => {
      if (signal.aborted) return;
      setSeries(null); // never leave old figures on screen as if they were current
      setErrors((e) => ({ ...e, series: errorMessage(err) }));
    });
  }), [poll, id, replay, interval, row, anchorIso]);

  const span: Span | null = kind === "session" ? { from: null, to: null } : kind === "visible" ? onScreen : { from: istInputToIso(fixed.from), to: istInputToIso(fixed.to) };
  const [from, to] = [span?.from ?? null, span?.to ?? null];
  const known = kind === "session" || from !== null;
  useEffect(() => {
    if (!known) return;
    return poll((signal) => {
      getVolumeProfile(id, { row, from, to }, signal, replay).then((next) => {
        if (signal.aborted) return;
        setProfile(next);
        setErrors((e) => ({ ...e, profile: "" }));
      }).catch((err: unknown) => {
        if (signal.aborted) return;
        setProfile(null);
        setErrors((e) => ({ ...e, profile: errorMessage(err) }));
      });
    });
  }, [poll, id, replay, row, from, to, known]);

  useEffect(() => () => window.clearTimeout(settle.current), []);

  const bars = series?.bars ?? null;
  const step = BAR_MS[series?.interval ?? interval];
  const seen = useCallback((view: Range) => {
    if (bars === null) return;
    window.clearTimeout(settle.current);
    settle.current = window.setTimeout(() => {
      const next = timesOnScreen(view, bars, step);
      setOnScreen((old) => (next === null || (old !== null && old.from === next.from && old.to === next.to) ? old : next));
    }, SETTLE_MS);
  }, [bars, step]);

  function pickKind(value: string) {
    const next = value as Kind;
    if (next === "fixed" && fixed.from === "" && profile !== null) {
      const end = Date.parse(profile.to);
      setFixed({ from: toIstField(end - HOUR), to: toIstField(end) });
    }
    setKind(next);
  }

  const newest = bars?.[bars.length - 1] ?? null;
  const read = bars?.find((bar) => Date.parse(bar.time) === hover) ?? newest;
  const last = profile?.close ?? null;
  const size = profile === null ? 0 : Number(profile.row);
  const rowText = (low: string) => (row === 1 || size <= tick ? price(low) : `${price(low)} to ${formatMoney((Number(low) + size - tick).toFixed(digits))}`);
  const volume = Number(profile?.volume ?? 0);
  const inValue = (low: string) => profile !== null && profile.val !== null && Number(low) >= Number(profile.val) && Number(low) <= Number(profile.vah);
  const day = (iso: string) => `${istDay(iso)}, ${istClock(iso)}`;
  return (
    <>
      <section className="flow-panel" aria-label="Volume profile">
        <header className="flow-panel-head of-controls">
          <h3>Volume at each price</h3>
          <SelectField label="Profile of" value={kind} onValueChange={pickKind} options={KINDS} />
          {kind === "fixed" && <FormField label="From (IST)" type="datetime-local" value={fixed.from} onValueChange={(value) => setFixed((f) => ({ ...f, from: value }))} />}
          {kind === "fixed" && <FormField label="To (IST)" type="datetime-local" value={fixed.to} onValueChange={(value) => setFixed((f) => ({ ...f, to: value }))} />}
          <SelectField label="Price row" value={String(row)} onValueChange={(value) => setRow(Number(value))} options={ROWS.map((r) => ({ value: String(r), label: (r * tick).toFixed(digits) }))} />
          <SelectField label="Bar" value={interval} onValueChange={(value) => setInterval(value as ProfileInterval)} options={PROFILE_INTERVALS.map((i) => ({ value: i, label: INTERVAL_NAMES[i] }))} />
          <FormField label="Anchored VWAP from (IST)" type="datetime-local" value={anchor} onValueChange={setAnchor} />
          {anchor !== "" && <Button onClick={() => setAnchor("")}>Remove anchor</Button>}
        </header>
        {errors.profile !== "" && <Banner tone="danger" text={`Could not read the profile: ${errors.profile}`} />}
        {errors.series !== "" && <Banner tone="danger" text={`Could not read the bars: ${errors.series}`} />}
        {kind === "fixed" && !known && <InlineNote text="Choose when the profile begins." />}
        <div className="ui-kpi-grid">
          <KpiCard label="POC" value={price(profile?.poc)} context={profile?.poc == null ? "most traded row" : `${row === 1 ? "" : `to ${rowText(profile.poc).split(" to ")[1]}, `}${away(profile.poc, last, digits)}`} />
          <KpiCard label="Value area high" value={price(profile?.vah)} context={away(profile?.vah ?? null, last, digits)} />
          <KpiCard label="Value area low" value={price(profile?.val)} context={away(profile?.val ?? null, last, digits)} />
          <KpiCard label="VWAP of the profile" value={price(profile?.vwap)} context={away(profile?.vwap ?? null, last, digits)} />
        </div>
        {profile !== null && !profile.complete && (
          <InlineNote tone="warn" text={`This profile is partial: some trades between ${day(profile.from)} and ${istClock(profile.to)} IST are missing or were not recorded.`} />
        )}
        <p className="of-readout ui-number" aria-live="off">
          {read === null ? <span>{bars === null ? "Loading the bars…" : "No trade has arrived yet."}</span> : (
            <>
              <span>{day(read.time)} IST{read.forming ? ", forming" : ""}{read.complete ? "" : ", partial"}</span>
              <span>Price {price(read.close)}</span>
              <span>VWAP {price(read.vwap)}{read.session_complete ? "" : " (partial day)"}</span>
              <span>POC so far {price(read.poc)}</span>
              {series?.anchor != null && <span>Anchored VWAP {price(read.anchored)}{read.anchored === null || read.anchored_complete ? "" : " (partial)"}</span>}
            </>
          )}
        </p>
        <ProfileChart label={`${instrument.symbol}, ${INTERVAL_NAMES[interval]} bars with VWAP and the volume profile. The figures are listed as text around it.`}
          bars={bars ?? []} stepMs={step} profile={profile} digits={digits} tick={tick} rowSize={row * tick} onRange={seen} onHover={setHover} onPick={(time) => setAnchor(toIstField(time))} />
        <div className="of-heat-key of-profile-key">
          <span><i className="of-line-key" />VWAP of the day</span>
          <span><i className="of-line-key is-dashed" />Anchored VWAP</span>
          <span><i className="of-line-key is-poc" />POC so far</span>
          <span><i className="of-row-key is-value" />Value area</span>
          <span><i className="of-row-key" />Other prices</span>
          <span><i className="of-line-key is-partial" />Partial bar</span>
        </div>
        <p className="ui-field-hint">
          The profile stands at the right: a longer row traded more. The value area holds {profile?.value_percent ?? 70}% of the volume around the most traded row (POC). VWAP is the average price of all trades, weighted by quantity, from 05:30 IST (00:00 UTC). Press a bar to start the anchored VWAP there. All of it is counted from trades and shows what traded, not what comes next.
        </p>
      </section>

      {profile !== null && (
        <section className="flow-panel" aria-label="Rows of the profile">
          <header className="flow-panel-head"><h3>Rows</h3><span className="ui-field-hint">{day(profile.from)} to {istClock(profile.to)} IST</span></header>
          <div className="of-scroll">
            <DataTable label="Volume of each price row" dense rows={[...profile.rows].reverse()} rowKey={(r) => r.price} emptyMessage="Nothing traded in this time." columns={[
              { key: "price", label: "Price", numeric: true, render: (r) => rowText(r.price) },
              { key: "volume", label: `Volume (${instrument.base_asset})`, numeric: true, render: (r) => (Number(r.buy) + Number(r.sell)).toLocaleString("en-US", { maximumFractionDigits: 3 }) },
              { key: "share", label: "Share", numeric: true, render: (r) => `${(((Number(r.buy) + Number(r.sell)) / volume) * 100).toFixed(1)}%` },
              { key: "delta", label: "Delta", numeric: true, render: (r) => { const delta = (Number(r.buy) - Number(r.sell)).toFixed(3); return <span className={toneOf(delta)}>{signed(delta)}</span>; } },
              { key: "area", label: "Part", render: (r) => (r.price === profile.poc ? "POC" : inValue(r.price) ? "Value area" : "–") },
            ]} />
          </div>
          <p className="ui-field-hint">{Number(profile.buy).toLocaleString("en-US")} bought and {Number(profile.sell).toLocaleString("en-US")} sold by aggressive traders in {profile.trades.toLocaleString("en-US")} trades. The rows add up to that.</p>
        </section>
      )}
    </>
  );
}
