import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../api/client";
import type { LiveStatus } from "../api/connections";
import {
  getLiveChain,
  getSyntheticChain,
  listLiveExpiries,
  listSyntheticExpiries,
} from "../api/fno";
import type { OptionChain as OptionChainData } from "../api/types";
import {
  DEFAULT_UNDERLYING,
  cell,
  chainPollMs,
  dataSourceLabel,
  defaultAsOf,
  defaultExpiry,
  groupByStrike,
  ivCell,
  isItm,
  ivSourceLabel,
  oiCell,
  rowNote,
  todayIst,
  type ChainMode,
  type StrikeRow,
} from "../lib/chain";
import { formatIstDate, formatMoney } from "../lib/format";
import { formatAsOf } from "../lib/market";
import { sessionMissing } from "../lib/brokerSession";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { Tabs } from "./ui/Tabs";
import { HelpTip } from "./ui/HelpTip";
import { UnderlyingPicker } from "./UnderlyingPicker";
import { SessionNotice } from "./SessionNotice";

function message(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : "request failed";
}

/**
 * Read-only option chain (D61): a fixed as-of snapshot, or the live chain polled every 3 s. `session` is the shell's
 * broker status: with no session the live chain waits with a log-in note and starts by itself after login.
 */
export function OptionChain({ onUseInStrategy, session = null }: { onUseInStrategy?: (right: "CE" | "PE") => void; session?: LiveStatus | null }) {
  const [underlying, setUnderlying] = useState<string>(DEFAULT_UNDERLYING);
  // Only the offline sample names have synthetic prices; the default one is a sample name.
  const [sample, setSample] = useState(true);
  const [mode, setMode] = useState<ChainMode>("asof");
  const [expiries, setExpiries] = useState<string[]>([]);
  const [expiry, setExpiry] = useState("");
  // The underlying and mode the listed expiry belongs to, so a stale expiry is never fetched.
  const [expiryFor, setExpiryFor] = useState("");
  const key = `${underlying}|${mode}`;
  const [asOf, setAsOf] = useState(todayIst());
  const [chain, setChain] = useState<OptionChainData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [empty, setEmpty] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [strikesEachSide, setStrikesEachSide] = useState(10);
  const waiting = mode === "live" && sessionMissing(session);

  useEffect(() => {
    let cancelled = false;
    setExpiries([]);
    setExpiry("");
    setExpiryFor("");
    setChain(null);
    setError(null);
    setEmpty(null);
    setPicked(null);
    const load = mode === "live" ? listLiveExpiries : listSyntheticExpiries;
    load(underlying)
      .then((list) => {
        if (cancelled) {
          return;
        }
        const first = defaultExpiry(list.expiries, todayIst());
        setExpiries(list.expiries);
        setExpiry(first);
        setExpiryFor(`${underlying}|${mode}`);
        setAsOf(defaultAsOf(first, todayIst()));
        if (list.expiries.length === 0) {
          setEmpty(
            mode === "live"
              ? "No real option contracts are listed yet. Import the scrip master first."
              : "No expiries available.",
          );
        }
      })
      .catch((e: unknown) => !cancelled && setError(message(e)));
    return () => {
      cancelled = true;
    };
  }, [underlying, mode, reload]);

  useEffect(() => {
    if (expiry === "" || expiryFor !== key || waiting) {
      return;
    }
    let cancelled = false;
    const fetchChain = () => {
      const request =
        mode === "live"
          ? getLiveChain(underlying, expiry, strikesEachSide)
          : getSyntheticChain(underlying, expiry, asOf);
      request
        .then((data) => {
          if (!cancelled) {
            setChain(data);
            setError(null);
            setPending(null);
          }
        })
        .catch((e: unknown) => {
          if (cancelled) return;
          if (e instanceof ApiError && e.code === "NO_PRICE_YET") {
            // The server subscribed the index and asks for a short wait; the poll retries by itself.
            setChain(null);
            setError(null);
            setPending(e.message);
            return;
          }
          setChain(null);
          setPending(null);
          setError(message(e));
        });
    };
    fetchChain();
    const interval = chainPollMs(mode);
    const timer = interval === null ? null : window.setInterval(fetchChain, interval);
    return () => {
      cancelled = true;
      if (timer !== null) {
        window.clearInterval(timer);
      }
    };
  }, [underlying, mode, expiry, asOf, expiryFor, key, reload, strikesEachSide, waiting]);

  const rows = useMemo(
    () => (chain === null ? [] : groupByStrike(chain.rows, chain.atm_strike)),
    [chain],
  );

  const pickedRow = rows.find((r) => r.strike === picked) ?? null;
  const loading = !waiting && error === null && empty === null && chain === null;
  const money = (value: string | null | undefined, digits = 2) => cell(value, digits);

  return (
    <div className="chain-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Option chain</h2><HelpTip label="Option chain">Read only. Select a strike to see its Greeks.</HelpTip></div>
        </div>
        {chain !== null && (
          <div className="chain-badges" aria-label="Chain labels">
            <Badge variant={dataSourceLabel(chain.data_source) === "SYNTHETIC" ? "synthetic" : "real"}>{dataSourceLabel(chain.data_source)}</Badge>
            <Badge variant={chain.iv_source === "assumed" ? "review" : "reviewed"}>IV {ivSourceLabel(chain)}</Badge>
          </div>
        )}
      </div>

      <div className="chain-controls">
        <UnderlyingPicker
          value={underlying}
          onChange={(key, item) => {
            setUnderlying(key);
            setSample(item.sample);
            // The as-of chain has no prices for a real-only name, so open its live chain instead.
            if (!item.sample) setMode("live");
          }}
        />
        <Tabs label="Mode" value={mode} onChange={(id) => setMode(id as ChainMode)} items={[
          { id: "asof", label: "As-of snapshot (synthetic)", disabled: !sample },
          { id: "live", label: "Live (stored real quotes, every 3 s)" },
        ]} />
        {!sample && (
          <p className="ui-field-hint">The as-of snapshot has synthetic prices only for the offline sample names. {underlying} has the live chain only.</p>
        )}
        {expiries.length > 0 && (
          <Tabs label="Expiry" value={expiry} items={expiries.map((day) => ({ id: day, label: formatIstDate(day) }))}
            onChange={(day) => {
              setExpiry(day);
              setAsOf(defaultAsOf(day, todayIst()));
            }} />
        )}
        {mode === "asof" && <FormField label="As of" type="date" value={asOf} max={expiry || undefined} onValueChange={setAsOf} />}
        {mode === "live" && (
          <FormField
            label="Strikes each side"
            type="number"
            value={String(strikesEachSide)}
            onValueChange={(value) => setStrikesEachSide(Math.max(1, Math.min(40, Number(value) || 10)))}
          />
        )}
      </div>

      {waiting && <SessionNotice status={session} detail="The live chain starts by itself after login." />}
      {!waiting && pending !== null && <p className="ui-field-hint" role="status">{pending} Retrying by itself.</p>}
      {!waiting && error !== null && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => setReload((n) => n + 1) }} />}
      {empty !== null && <EmptyState message={empty} />}
      {loading && <p className="ui-field-hint" role="status">Loading option chain...</p>}

      {!waiting && chain !== null && (
        <>
          <p className="chain-summary">
            <span>Spot <strong className="ui-number">{money(chain.spot)}</strong></span>
            <span>ATM <strong className="ui-number">{formatMoney(chain.atm_strike, 0)}</strong></span>
            <span>As of {chain.as_of.includes("T") ? formatAsOf(chain.as_of) : chain.as_of}</span>
            {chain.futures_price !== undefined && (
              <span title={chain.futures_symbol ?? undefined}>
                Future {chain.futures_expiry ?? ""} <strong className="ui-number">{money(chain.futures_price)}</strong>
              </span>
            )}
            {chain.put_call_ratio !== undefined && <span>PCR <strong className="ui-number">{money(chain.put_call_ratio, 2)}</strong></span>}
            {chain.max_pain !== undefined && <span>Max pain <strong className="ui-number">{chain.max_pain === null ? "—" : formatMoney(chain.max_pain, 0)}</strong></span>}
          </p>
          {(chain.rest_error ?? null) !== null && <p className="ui-field-hint">Some far strikes have no quote: {chain.rest_error}</p>}
          {chain.iv_source === "assumed" && (
            <p className="ui-field-hint">IV is an assumed placeholder, not a market value. {chain.caveat}</p>
          )}
          <div className="ui-table-box ui-table-dense chain-box" role="region" aria-label="Option chain" tabIndex={0}>
            <table className="ui-table chain-table">
              <caption className="sr-only">Option chain</caption>
              <thead>
                <tr>
                  <th colSpan={6} className="chain-side">CALLS</th>
                  <th className="chain-strike" />
                  <th colSpan={6} className="chain-side">PUTS</th>
                </tr>
                <tr>
                  {["OI", "IV", "Delta", "Bid", "Ask", "Premium"].map((h) => <th key={`c${h}`} scope="col" className="ui-number">{h}</th>)}
                  <th scope="col" className="ui-number chain-strike">Strike</th>
                  {["Premium", "Bid", "Ask", "Delta", "IV", "OI"].map((h) => <th key={`p${h}`} scope="col" className="ui-number">{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const call = isItm("CE", r.strike, chain.spot) ? "ui-number chain-itm" : "ui-number";
                  const put = isItm("PE", r.strike, chain.spot) ? "ui-number chain-itm" : "ui-number";
                  return (
                    <tr key={r.strike} className={`chain-row${r.isAtm ? " chain-atm" : ""}`} onClick={() => setPicked(r.strike)}>
                      <td className={call}>{oiCell(r.ce?.oi)}</td>
                      <td className={call} title={rowNote(r.ce)}>{ivCell(r.ce?.iv)}</td>
                      <td className={call}>{money(r.ce?.delta, 3)}</td>
                      <td className={call}>{money(r.ce?.bid)}</td>
                      <td className={call}>{money(r.ce?.ask)}</td>
                      <td className={call}>{money(r.ce?.premium)}</td>
                      <td className="ui-number chain-strike">
                        <button type="button" className="chain-strike-button" aria-label={`Strike ${formatMoney(r.strike, 0)} details`}
                          onClick={(event) => { event.stopPropagation(); setPicked(r.strike); }}>
                          {formatMoney(r.strike, 0)}
                        </button>
                        {r.isAtm && <Badge variant="status">ATM</Badge>}
                      </td>
                      <td className={put}>{money(r.pe?.premium)}</td>
                      <td className={put}>{money(r.pe?.bid)}</td>
                      <td className={put}>{money(r.pe?.ask)}</td>
                      <td className={put}>{money(r.pe?.delta, 3)}</td>
                      <td className={put} title={rowNote(r.pe)}>{ivCell(r.pe?.iv)}</td>
                      <td className={put}>{oiCell(r.pe?.oi)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}

      <Drawer open={pickedRow !== null} title={pickedRow ? `${underlying} ${expiry} ${formatMoney(pickedRow.strike, 0)}` : "Strike"} onClose={() => setPicked(null)}>
        {pickedRow && <StrikeDetail row={pickedRow} onUse={onUseInStrategy} />}
      </Drawer>
    </div>
  );
}

function StrikeDetail({ row, onUse }: { row: StrikeRow; onUse?: (right: "CE" | "PE") => void }) {
  return (
    <div className="chain-detail">
      {([["CE", row.ce], ["PE", row.pe]] as const).map(([right, side]) => (
        <section key={right} className="ui-card" aria-label={`${right} detail`}>
          <div className="deployment-page-head">
            <h3>{right === "CE" ? "Call (CE)" : "Put (PE)"}</h3>
            <Button onClick={() => onUse?.(right)} disabled={!onUse || side === null}>Use {right} in strategy</Button>
          </div>
          {side === null ? (
            <p className="ui-field-hint">No {right} contract at this strike.</p>
          ) : (
            <dl className="chain-greeks">
              {[
                ["Premium", cell(side.premium)], ["Bid", cell(side.bid)], ["Ask", cell(side.ask)], ["IV", ivCell(side.iv)],
                ["Delta", cell(side.delta, 4)], ["Gamma", cell(side.gamma, 6)], ["Theta", cell(side.theta, 4)], ["Vega", cell(side.vega, 4)],
                ["OI", oiCell(side.oi)], ["OI change", side.oi_change == null ? "—" : oiCell(side.oi_change)],
                ["Quote age", side.quote_age_seconds == null ? "—" : `${Math.round(side.quote_age_seconds)} s`],
              ].map(([label, value]) => (
                <div key={label}><dt>{label}</dt><dd className="ui-number">{value}</dd></div>
              ))}
            </dl>
          )}
          {side !== null && rowNote(side) !== "" && <p className="ui-field-hint">{rowNote(side)}</p>}
        </section>
      ))}
    </div>
  );
}
