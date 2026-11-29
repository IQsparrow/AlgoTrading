import { useEffect, useState } from "react";
import { serverLine, type ServerState } from "../lib/signin";
import { LoginForm } from "./LoginForm";

const CARDS = [
  { title: "Build", text: "Write rules as versioned strategies." },
  { title: "Test", text: "Replay history the same way every time." },
  { title: "Run", text: "Paper trade with risk checks on every order." },
];

interface Props {
  onLoggedIn: () => void;
  notice: string | null;
}

/** Two panels, no shell: brand on the left (wide screens), the form on the right. */
export function SignInPage({ onLoggedIn, notice }: Props) {
  const [server, setServer] = useState<ServerState>("checking");

  useEffect(() => {
    let active = true;
    fetch("/health")
      .then((r) => (r.ok ? "ok" : "unreachable"))
      .catch(() => "unreachable")
      .then((state) => active && setServer(state as ServerState));
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="signin-page">
      <section className="signin-brand" aria-label="About the platform">
        <div className="signin-logo">
          <span className="logo-mark" aria-hidden="true" />
          <span className="brand-name">Sparrow</span>
          <span className="pill-outline">PAPER TRADING</span>
        </div>
        <div className="signin-pitch">
          <p className="caption">Sparrow · dual-market algo trading · India</p>
          <h2>
            Build, test and run your rules <em>without risking a rupee.</em>
          </h2>
          <p className="muted">
            Every strategy is a versioned rule set, and every order passes the risk engine before it
            fills.
          </p>
          <ul className="signin-cards">
            {CARDS.map((card) => (
              <li key={card.title} className="signin-card">
                <strong>{card.title}</strong>
                <span className="muted small">{card.text}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="caption signin-footer">
          <span className={`status-dot signin-dot-${server}`} aria-hidden="true" /> {serverLine(server)}
        </p>
      </section>
      <section className="signin-column">
        <LoginForm onLoggedIn={onLoggedIn} notice={notice} />
      </section>
    </div>
  );
}
