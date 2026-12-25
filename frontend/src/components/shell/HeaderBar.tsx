import { type ReactNode, useEffect, useRef, useState } from "react";
import { getFxMarket, type FxMarket } from "../../api/fx";
import type { AuthUser } from "../../api/auth";
import type { LiveStatus } from "../../api/connections";
import type { Mt5Connection } from "../../api/mt5";
import type { MarketStatus } from "../../api/market";
import { feedReason, sessionState } from "../../lib/brokerSession";
import { fxMarketText } from "../../lib/fx";
import { marketText, modeBadgeFor } from "../../lib/marketStatus";
import { MARKETS, MENU_ITEMS, type MarketId, type MenuId, type ViewId } from "../../lib/nav";
import { feedPill, formatClock, ownerGate, restartNote, roleLabel } from "../../lib/shell";
import { Mt5KillSwitch } from "../mt5/Mt5RiskPanel";
import { Badge } from "../ui/Badge";
import { Logo } from "../ui/Logo";
import { StatusPill } from "../ui/StatusPill";

interface Props {
  market: MarketId;
  menu: MenuId;
  onMarket: (market: MarketId) => void;
  onMenu: (menu: MenuId) => void;
  user: AuthUser | null;
  india: { market: MarketStatus | null; marketFailed: boolean; status: LiveStatus | null; statusFailed: boolean };
  /** The MT5 connection the Forex screens use, or null when none exists yet (the offline sample). */
  connection: Mt5Connection | null;
  connectionsLoaded: boolean;
  killSwitchOn: boolean | null;
  killSwitchBusy: boolean;
  onToggleKillSwitch: () => void;
  /** Called after the MT5 kill switch changed, so the connection is read again. */
  onConnectionChanged: () => void;
  /** The approvals bell. */
  bell: ReactNode;
  onOpen: (view: ViewId) => void;
  onSignOut: () => void;
}

const MT5_WORDS: Record<string, string> = { online: "online", offline: "offline", never_seen: "waiting for the bridge" };

function mt5Chip(connection: Mt5Connection | null, loaded: boolean): { tone: "green" | "amber" | "red" | "grey"; text: string } {
  if (connection === null) return { tone: "grey", text: loaded ? "No MT5 connection" : "Checking MT5..." };
  const word = MT5_WORDS[connection.state] ?? connection.state;
  return { tone: connection.state === "online" ? "green" : connection.state === "offline" ? "red" : "amber", text: `${connection.label} · ${word}` };
}

/** Row 1 of the header: logo, market switch, status chips, the one kill switch, approvals, clock and user. Row 2 is the pill row. */
export function HeaderBar(props: Props) {
  const { market, menu, user, india, connection } = props;
  const forex = market === "forex";
  const [now, setNow] = useState(() => new Date());
  const [menuOpen, setMenuOpen] = useState(false);
  const [fx, setFx] = useState<FxMarket | null>(null);
  const [fxFailed, setFxFailed] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!forex) return;
    let active = true;
    const load = () =>
      getFxMarket()
        .then((next) => {
          if (!active) return;
          setFx(next);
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
  }, [forex]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointer = (event: MouseEvent) => {
      if (menuRef.current !== null && !menuRef.current.contains(event.target as Node)) setMenuOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const feed = feedPill(india.status, india.statusFailed);
  const session = sessionState(india.status, india.statusFailed, now);
  const exchange = marketText(india.market, india.marketFailed);
  const fxText = fxMarketText(fx, fxFailed);
  const mode = modeBadgeFor(india.market?.live_paper_active ?? null);
  const gate = ownerGate(user?.role ?? null);
  const killWords = props.killSwitchOn ? "KILL SWITCH ON" : "Kill switch";
  const killScope = ` · ${forex ? "MT5" : "paper"}`; // says what it stops
  const killLabel = killWords + killScope;
  const mt5 = mt5Chip(connection, props.connectionsLoaded);
  const restart = forex ? null : restartNote(india.status);
  const utc = `${now.toISOString().slice(11, 19)} UTC`;
  const account = forex
    ? connection === null ? { variant: "synthetic" as const, text: "SAMPLE" } : { variant: "paper" as const, text: connection.is_demo === false ? "NOT DEMO" : "DEMO" }
    : { variant: mode.variant, text: mode.text };
  const marketChip = forex ? fxText : exchange;

  return (
    <header className="hdr">
      <div className="hdr-row hdr-top">
        <div className="hdr-brand">
          <Logo />
          <span className="brand-name">Ragent</span>
        </div>
        <div className="market-switch" role="group" aria-label="Market">
          {MARKETS.map((entry) => (
            <button key={entry.id} type="button" className="market-switch-btn" aria-pressed={market === entry.id} onClick={() => props.onMarket(entry.id)}>
              {entry.label}
            </button>
          ))}
        </div>
        <div className="hdr-chips" aria-label="Status">
          <Badge variant={account.variant}>{account.text}{forex ? "" : " · India"}</Badge>
          {forex ? (
            <button type="button" className="chip-button" onClick={() => props.onOpen("mt5")} title="Open the MT5 connections">
              <StatusPill tone={mt5.tone}>{mt5.text}</StatusPill>
            </button>
          ) : (
            <>
              {session.kind !== "unknown" && (
                <button type="button" className="chip-button" onClick={() => props.onOpen("connections")} title={`Flattrade session ${session.text}. Open the broker connection.`}>
                  <StatusPill tone={session.tone}>{session.chip}</StatusPill>
                </button>
              )}
              {(session.kind === "connected" || session.kind === "unknown") && (
                <button type="button" className="chip-button" onClick={() => props.onOpen("connections")}
                  title={india.status === null ? "Open the broker connection" : `Live feed: ${feedReason(india.status)}. Open the broker connection.`}>
                  <StatusPill tone={feed.tone}>{feed.text}</StatusPill>
                </button>
              )}
            </>
          )}
          <span className="market-status">
            <StatusPill tone={marketChip.tone}>{marketChip.text}</StatusPill>
            {!forex && exchange.warning !== null && (
              <span className="warn-mark" role="img" title={exchange.warning} aria-label={exchange.warning}>!</span>
            )}
          </span>
          {restart !== null && <span className="chip-note" role="status" title={restart}>Restart needed</span>}
        </div>
        <div className="hdr-actions">
          {forex && connection !== null ? (
            <Mt5KillSwitch compact connection={connection} onChanged={props.onConnectionChanged} />
          ) : (
          <button
            type="button"
            className={`btn-kill${props.killSwitchOn ? " on" : ""}`}
            aria-pressed={props.killSwitchOn === true}
            disabled={forex || gate.disabled || props.killSwitchOn === null || props.killSwitchBusy}
            title={forex ? "No MT5 connection to switch off yet" : gate.hint ?? "Block new entries on every paper account and OrderFlow paper run. MT5 has its own switch."}
            aria-label={gate.hint !== null ? `${killLabel}, ${gate.hint}` : killLabel}
            onClick={props.onToggleKillSwitch}
          >
            {killWords}<span className="kill-scope">{killScope}</span>
            {gate.hint !== null && !forex && <span className="btn-hint"> · {gate.hint}</span>}
          </button>
          )}
          {props.bell}
          <span className="topbar-clock mono" title={utc} aria-label="IST clock">{formatClock(now)} IST</span>
          <div className="user-menu" ref={menuRef}>
            <button type="button" className="pill-button" aria-haspopup="menu" aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>
              <span className="user-email">{user?.email ?? "..."}</span>
              {user !== null && <Badge variant="owner">{roleLabel(user.role)}</Badge>}
            </button>
            {menuOpen && (
              <div className="menu" role="menu">
                <div className="menu-head">
                  <div>{user?.email}</div>
                  <div className="muted small">{roleLabel(user?.role ?? null)}</div>
                  <div className="menu-clock mono small">{formatClock(now)} IST · {utc}</div>
                </div>
                <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); props.onOpen("account"); }}>Account</button>
                <button type="button" role="menuitem" onClick={props.onSignOut}>Sign out</button>
              </div>
            )}
          </div>
        </div>
      </div>
      <nav className="hdr-row hdr-nav" aria-label="Main">
        <ul className="pill-row">
          {MENU_ITEMS.map((item) => (
            <li key={item.id}>
              <button type="button" className="pill" aria-current={menu === item.id ? "page" : undefined} onClick={() => props.onMenu(item.id)}>
                {item.label}
              </button>
            </li>
          ))}
        </ul>
      </nav>
    </header>
  );
}