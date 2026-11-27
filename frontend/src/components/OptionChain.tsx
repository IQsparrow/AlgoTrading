import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../api/client";
import {
  getLiveChain,
  getSyntheticChain,
  listLiveExpiries,
  listSyntheticExpiries,
} from "../api/fno";
import type { OptionChain as OptionChainData } from "../api/types";
import {
  UNDERLYINGS,
  cell,
  chainPollMs,
  dataSourceLabel,
  defaultAsOf,
  defaultExpiry,
  groupByStrike,
  ivCell,
  ivSourceLabel,
  oiCell,
  rowNote,
  todayIst,
  type ChainMode,
} from "../lib/chain";

function message(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : "request failed";
}

/** Read-only option chain (D61): a fixed as-of snapshot, or the live chain polled every 3 s. */
export function OptionChain() {
  const [underlying, setUnderlying] = useState<string>(UNDERLYINGS[0]);
  const [mode, setMode] = useState<ChainMode>("asof");
  const [expiries, setExpiries] = useState<string[]>([]);
  const [expiry, setExpiry] = useState("");
  // The underlying and mode the listed expiry belongs to, so a stale expiry is never fetched.
  const [expiryFor, setExpiryFor] = useState("");
  const key = `${underlying}|${mode}`;
  const [asOf, setAsOf] = useState(todayIst());
  const [chain, setChain] = useState<OptionChainData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setExpiries([]);
    setExpiry("");
    setExpiryFor("");
    setChain(null);
    setError(null);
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
          setError(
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
  }, [underlying, mode]);

  useEffect(() => {
    if (expiry === "" || expiryFor !== key) {
      return;
    }
    let cancelled = false;
    const fetchChain = () => {
      const request =
        mode === "live" ? getLiveChain(underlying, expiry) : getSyntheticChain(underlying, expiry, asOf);
      request
        .then((data) => {
          if (!cancelled) {
            setChain(data);
            setError(null);
          }
        })
        .catch((e: unknown) => {
          if (!cancelled) {
            setChain(null);
            setError(message(e));
          }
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
  }, [underlying, mode, expiry, asOf, expiryFor, key]);

  const rows = useMemo(
    () => (chain === null ? [] : groupByStrike(chain.rows, chain.atm_strike)),
    [chain],
  );

  return (
    <div className="paper">
      <section className="paper-section">
        <h2>Option chain</h2>
        <div className="bt-form">
          <label>
            Underlying
            <select
              aria-label="Chain underlying"
              value={underlying}
              onChange={(e) => setUnderlying(e.target.value)}
            >
              {UNDERLYINGS.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Mode
            <select
              aria-label="Chain mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as ChainMode)}
            >
              <option value="asof">As-of snapshot (synthetic)</option>
              <option value="live">Live (stored real quotes, every 3 s)</option>
            </select>
          </label>
          <label>
            Expiry
            <select
              aria-label="Chain expiry"
              value={expiry}
              onChange={(e) => {
                setExpiry(e.target.value);
                setAsOf(defaultAsOf(e.target.value, todayIst()));
              }}
              disabled={expiries.length === 0}
            >
              {expiries.map((day) => (
                <option key={day} value={day}>
                  {day}
                </option>
              ))}
            </select>
          </label>
          {mode === "asof" && (
            <label>
              As of
              <input
                aria-label="Chain as-of date"
                type="date"
                value={asOf}
                max={expiry || undefined}
                onChange={(e) => setAsOf(e.target.value)}
              />
            </label>
          )}
        </div>
        {error !== null && (
          <p role="alert" className="paper-tone-down">
            {error}
          </p>
        )}
        {chain !== null && (
          <>
            <p className="chain-badges">
              <span className="live-badge" aria-label="Data source">
                {dataSourceLabel(chain.data_source)}
              </span>
              <span className="live-badge" aria-label="IV source">
                IV {ivSourceLabel(chain)}
              </span>
              <span>
                Spot {cell(chain.spot)} · as of {chain.as_of} · ATM {chain.atm_strike}
              </span>
            </p>
            {chain.iv_source === "assumed" && (
              <p className="muted small">
                IV is an assumed placeholder, not a market value. {chain.caveat}
              </p>
            )}
            <table className="bt-table chain-table" aria-label="Option chain">
              <thead>
                <tr>
                  <th colSpan={6} className="chain-side">
                    CALLS
                  </th>
                  <th />
                  <th colSpan={6} className="chain-side">
                    PUTS
                  </th>
                </tr>
                <tr>
                  <th className="num">OI</th>
                  <th className="num">IV</th>
                  <th className="num">Delta</th>
                  <th className="num">Bid</th>
                  <th className="num">Ask</th>
                  <th className="num">Premium</th>
                  <th className="num">Strike</th>
                  <th className="num">Premium</th>
                  <th className="num">Bid</th>
                  <th className="num">Ask</th>
                  <th className="num">Delta</th>
                  <th className="num">IV</th>
                  <th className="num">OI</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.strike} className={r.isAtm ? "chain-atm" : undefined}>
                    <td className="num">{oiCell(r.ce?.oi)}</td>
                    <td className="num" title={rowNote(r.ce)}>
                      {ivCell(r.ce?.iv)}
                    </td>
                    <td className="num">{cell(r.ce?.delta, 3)}</td>
                    <td className="num">{cell(r.ce?.bid)}</td>
                    <td className="num">{cell(r.ce?.ask)}</td>
                    <td className="num">{cell(r.ce?.premium)}</td>
                    <td className="num chain-strike">{Number(r.strike)}</td>
                    <td className="num">{cell(r.pe?.premium)}</td>
                    <td className="num">{cell(r.pe?.bid)}</td>
                    <td className="num">{cell(r.pe?.ask)}</td>
                    <td className="num">{cell(r.pe?.delta, 3)}</td>
                    <td className="num" title={rowNote(r.pe)}>
                      {ivCell(r.pe?.iv)}
                    </td>
                    <td className="num">{oiCell(r.pe?.oi)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </div>
  );
}
