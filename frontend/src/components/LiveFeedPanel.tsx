import { useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import {
  getFlattradeStatus,
  getLoginUrl,
  logoutFlattrade,
  type FlattradeStatus,
} from "../api/broker";
import { getGlobalKillSwitch, setGlobalKillSwitch } from "../api/system";
import { STATUS_POLL_MS, callbackNotice, feedLag, reconnectBanner } from "../lib/live";

/** Live paper (1b-d): Connect Flattrade, session and feed status, the reconnect banner, and the
 * global kill switch. Status is polled; the token is never shown (D79, D81). */
export function LiveFeedPanel() {
  const [status, setStatus] = useState<FlattradeStatus | null>(null);
  const [killOn, setKillOn] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState("");
  const [notice] = useState<string | null>(() => callbackNotice(window.location.search));

  useEffect(() => {
    if (window.location.search.includes("flattrade=")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const load = () => {
      Promise.all([getFlattradeStatus(), getGlobalKillSwitch()])
        .then(([next, kill]) => {
          if (active) {
            setStatus(next);
            setKillOn(kill.enabled);
            setNow(Date.now());
            setError("");
          }
        })
        .catch((err: unknown) => {
          if (active) {
            setError(errorMessage(err));
          }
        });
    };
    load();
    const timer = window.setInterval(load, STATUS_POLL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const onConnect = () => {
    getLoginUrl()
      .then(({ url }) => window.location.assign(url))
      .catch((err: unknown) => setError(errorMessage(err)));
  };

  const onDisconnect = () => {
    logoutFlattrade()
      .then(() => getFlattradeStatus())
      .then((next) => setStatus(next))
      .catch((err: unknown) => setError(errorMessage(err)));
  };

  const onKillSwitch = () => {
    setGlobalKillSwitch(!killOn)
      .then((result) => setKillOn(result.enabled))
      .catch((err: unknown) => setError(errorMessage(err)));
  };

  const banner = reconnectBanner(status);

  return (
    <section className="paper-section live-feed" aria-label="Live feed">
      <h2>Live paper (Flattrade)</h2>
      {notice !== null && <p className="muted">{notice}</p>}
      {banner.show && (
        <p className="live-banner" role="alert">
          {banner.text}
        </p>
      )}
      {error !== "" && <p className="error">{error}</p>}
      <div className="paper-actions">
        <button type="button" onClick={onConnect}>
          Connect Flattrade
        </button>
        <button type="button" onClick={onDisconnect} disabled={!status?.session.connected}>
          Disconnect
        </button>
        <button type="button" aria-pressed={killOn} onClick={onKillSwitch}>
          {killOn ? "Global kill switch: ON (turn off)" : "Global kill switch: OFF (turn on)"}
        </button>
      </div>
      {status !== null && (
        <dl className="live-status">
          <dt>Session</dt>
          <dd>
            {status.session.connected
              ? `connected until ${status.session.expires_at ?? "unknown"}`
              : "not connected"}
          </dd>
          <dt>Feed</dt>
          <dd>
            {status.feed.state}
            {status.feed.stale ? " (stale)" : ""}
          </dd>
          <dt>Last tick or heartbeat</dt>
          <dd>{feedLag(status.feed.last_message_at, now)}</dd>
          <dt>Watching</dt>
          <dd>
            {status.runner.watching} keys; runner{" "}
            {status.runner.owns_lock ? "held by this process" : "not held by this process"}
          </dd>
          {status.feed.last_error !== "" && (
            <>
              <dt>Last error</dt>
              <dd>{status.feed.last_error}</dd>
            </>
          )}
        </dl>
      )}
    </section>
  );
}
