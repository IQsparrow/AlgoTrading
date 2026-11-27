import { useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT, clearToken, getToken } from "./api/client";
import { Connections } from "./components/Connections";
import { DailySummary } from "./components/DailySummary";
import { LoginForm } from "./components/LoginForm";
import { OptionChain } from "./components/OptionChain";
import { PaperPanel } from "./components/PaperPanel";
import { StrategyStudio } from "./components/StrategyStudio";
import { TradingScreen } from "./components/TradingScreen";
import { initialViewFor } from "./lib/connections";

type View = "trading" | "studio" | "paper" | "chain" | "summary" | "connections";

export default function App() {
  const [authed, setAuthed] = useState<boolean>(() => getToken() !== null);
  const [health, setHealth] = useState<string>("checking...");
  const [view, setView] = useState<View>(
    () => initialViewFor(window.location.search) ?? "trading",
  );

  useEffect(() => {
    fetch("/health")
      .then((r) => r.json())
      .then((d) => setHealth(d.status ?? "unknown"))
      .catch(() => setHealth("backend unreachable"));
  }, []);

  useEffect(() => {
    const onExpired = () => setAuthed(false);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  function logout() {
    clearToken();
    setAuthed(false);
  }

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Dual-Market Algo Platform</span>
        <span className="pill paper">PAPER</span>
        <span className="muted small">Indian market · no AI · backend: {health}</span>
        {authed && (
          <nav className="view-tabs" aria-label="Views">
            <button
              type="button"
              className={view === "trading" ? "active" : ""}
              onClick={() => setView("trading")}
            >
              Trading
            </button>
            <button
              type="button"
              className={view === "studio" ? "active" : ""}
              onClick={() => setView("studio")}
            >
              Strategy Studio
            </button>
            <button
              type="button"
              className={view === "paper" ? "active" : ""}
              onClick={() => setView("paper")}
            >
              Paper
            </button>
            <button
              type="button"
              className={view === "chain" ? "active" : ""}
              onClick={() => setView("chain")}
            >
              Option chain
            </button>
            <button
              type="button"
              className={view === "summary" ? "active" : ""}
              onClick={() => setView("summary")}
            >
              Daily summary
            </button>
            <button
              type="button"
              className={view === "connections" ? "active" : ""}
              onClick={() => setView("connections")}
            >
              Connections
            </button>
          </nav>
        )}
        {authed && (
          <button type="button" onClick={logout} className="topbar-right">
            Log out
          </button>
        )}
      </header>
      {authed ? (
        view === "trading" ? (
          <TradingScreen />
        ) : view === "studio" ? (
          <StrategyStudio />
        ) : view === "chain" ? (
          <OptionChain />
        ) : view === "summary" ? (
          <DailySummary />
        ) : view === "connections" ? (
          <Connections />
        ) : (
          <PaperPanel />
        )
      ) : (
        <div className="login-wrap">
          <LoginForm onLoggedIn={() => setAuthed(true)} />
        </div>
      )}
    </div>
  );
}
