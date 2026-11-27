import { useEffect, useRef, useState } from "react";
import type { LiveStatus } from "../../api/connections";
import type { AuthUser } from "../../api/auth";
import { getFxMarket, type FxMarket } from "../../api/fx";
import type { MarketStatus } from "../../api/market";
import { fxMarketText } from "../../lib/fx";
import { marketText, modeBadgeFor } from "../../lib/marketStatus";
import { feedPill, formatClock, ownerGate, roleLabel } from "../../lib/shell";
import type { ViewId } from "../../lib/nav";
import { Badge } from "../ui/Badge";
import { StatusPill } from "../ui/StatusPill";
import { NavIcon } from "./NavIcon";

interface Props {
  title: string;
  /** Forex screens: show GLOBAL-SIM and Forex hours in place of the paper mode and NSE status. */
  globalSim?: boolean;
  user: AuthUser | null;
  market: MarketStatus | null;
  marketFailed: boolean;
  status: LiveStatus | null;
  statusFailed: boolean;
  killSwitchOn: boolean | null;
  killSwitchBusy: boolean;
  onToggleKillSwitch: () => void;
  onOpenMenu: () => void;
  onOpen: (view: ViewId) => void;
  onSignOut: () => void;
}

/** Title, mode badge, IST clock, feed pill, kill switch and user menu (docs/25 §3). */
export function TopBar(props: Props) {
  const { title, user, market, marketFailed, status, statusFailed, killSwitchOn, killSwitchBusy } = props;
  const [now, setNow] = useState(() => new Date());
  const [menuOpen, setMenuOpen] = useState(false);
  const [fxMarket, setFxMarket] = useState<FxMarket | null>(null);
  const [fxFailed, setFxFailed] = useState(false);
  const globalSim = props.globalSim === true;

  useEffect(() => {
    if (!globalSim) return;
    let active = true;
    const load = () =>
      getFxMarket()
        .then((next) => {
          if (!active) return;
          setFxMarket(next);
          setFxFailed(false);
        })
        .catch(() => {
          if (active) setFxFailed(true);
        });
    void load();
    const timer = window.setInterval(load, 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [globalSim]);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!menuOpen) {
      return;
    }
    const onPointer = (event: MouseEvent) => {
      if (menuRef.current !== null && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const pill = feedPill(status, statusFailed);
  const mode = modeBadgeFor(market?.live_paper_active ?? null);
  const exchange = marketText(market, marketFailed);
  const gate = ownerGate(user?.role ?? null);
  const killLabel = killSwitchOn ? "KILL SWITCH ON" : "Kill switch";

  return (
    <header className="topbar">
      <button type="button" className="topbar-menu btn-ghost" onClick={props.onOpenMenu} aria-label="Open menu">
        <NavIcon name="menu" />
      </button>
      <h1 className="topbar-title">{title}</h1>
      {globalSim ? <Badge variant="synthetic">GLOBAL-SIM</Badge> : <Badge variant={mode.variant}>{mode.text}</Badge>}
      <span className="topbar-break" aria-hidden="true" />
      <span className="market-status">
        {globalSim ? (
          <StatusPill tone={fxMarketText(fxMarket, fxFailed).tone}>{fxMarketText(fxMarket, fxFailed).text}</StatusPill>
        ) : (
          <StatusPill tone={exchange.tone}>{exchange.text}</StatusPill>
        )}
        {!globalSim && exchange.warning !== null && (
          <span className="warn-mark" role="img" title={exchange.warning} aria-label={exchange.warning}>
            !
          </span>
        )}
      </span>
      <span className="topbar-spacer" />
      <span className="topbar-clock mono" title="Indian Standard Time" aria-label="IST clock">
        {formatClock(now)} IST
      </span>
      <button type="button" className="pill-button" onClick={() => props.onOpen("connections")} title="Open Connections">
        <StatusPill tone={pill.tone}>{pill.text}</StatusPill>
      </button>
      <button
        type="button"
        className={`btn-kill${killSwitchOn ? " on" : ""}`}
        aria-pressed={killSwitchOn === true}
        disabled={gate.disabled || killSwitchOn === null || killSwitchBusy}
        title={gate.hint ?? "Block new entries on every paper account"}
        aria-label={gate.hint !== null ? `${killLabel}, ${gate.hint}` : undefined}
        onClick={props.onToggleKillSwitch}
      >
        {killLabel}
        {gate.hint !== null && <span className="btn-hint"> · {gate.hint}</span>}
      </button>
      <div className="user-menu" ref={menuRef}>
        <button
          type="button"
          className="pill-button"
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((open) => !open)}
        >
          <span className="user-email">{user?.email ?? "..."}</span>
          {user !== null && <Badge variant="owner">{roleLabel(user.role)}</Badge>}
        </button>
        {menuOpen && (
          <div className="menu" role="menu">
            <div className="menu-head">
              <div>{user?.email}</div>
              <div className="muted small">{roleLabel(user?.role ?? null)}</div>
              <div className="menu-clock mono small">{formatClock(now)} IST</div>
              <div className="menu-market small">{globalSim ? fxMarketText(fxMarket, fxFailed).text : exchange.text}</div>
            </div>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setMenuOpen(false);
                props.onOpen("account");
              }}
            >
              Account
            </button>
            <button type="button" role="menuitem" onClick={props.onSignOut}>
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
