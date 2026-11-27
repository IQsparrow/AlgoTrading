import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiRequest, setToken } from "../api/client";
import {
  canSubmit,
  classifySignInError,
  signInMessage,
  type SignInFailure,
} from "../lib/signin";

interface Props {
  onLoggedIn: () => void;
  /** Shown above the form, for example when a session ended. */
  notice?: string | null;
}

/** Email and password. Nothing is prefilled; the login call and token storage are unchanged. */
export function LoginForm({ onLoggedIn, notice = null }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [failure, setFailure] = useState<SignInFailure | null>(null);
  const [busy, setBusy] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);

  useEffect(() => {
    if (failure === "credentials") {
      passwordRef.current?.focus();
    }
  }, [failure]);

  async function submit(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (!canSubmit(email, password, busy)) {
      return;
    }
    setBusy(true);
    setFailure(null);
    try {
      const res = await apiRequest<{ access_token: string }>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setToken(res.access_token);
      onLoggedIn();
    } catch (err) {
      const kind = classifySignInError(err);
      if (kind === "credentials") {
        setPassword("");
      }
      setFailure(kind);
      setBusy(false);
    }
  }

  return (
    <form className="signin-form" onSubmit={(e) => void submit(e)} aria-label="Sign in" noValidate>
      <h1>Sign in</h1>
      <p className="muted">Use the email and password the server owner gave you.</p>
      {notice !== null && failure === null && (
        <p className="signin-notice" role="status">
          {notice}
        </p>
      )}
      {failure !== null && (
        <div className="banner banner-danger signin-error" role="alert">
          <span className="banner-icon" aria-hidden="true">
            !
          </span>
          <span className="banner-text">{signInMessage(failure)}</span>
          {failure === "network" && (
            <button type="button" className="btn-ghost" onClick={() => void submit()} disabled={busy}>
              Retry
            </button>
          )}
        </div>
      )}
      <label className="signin-field">
        Email
        <input
          ref={emailRef}
          className="signin-input"
          type="email"
          name="email"
          autoComplete="username"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          disabled={busy}
        />
      </label>
      <label className="signin-field">
        Password
        <span className="signin-password">
          <input
            ref={passwordRef}
            className="signin-input"
            type={shown ? "text" : "password"}
            name="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={busy}
          />
          <button
            type="button"
            className="btn-ghost signin-toggle"
            onClick={() => setShown((value) => !value)}
            aria-pressed={shown}
          >
            {shown ? "Hide" : "Show"}
          </button>
        </span>
      </label>
      <button type="submit" className="btn-primary signin-submit" disabled={busy}>
        {busy ? "Signing in…" : "Sign in"}
      </button>
      <p className="muted small">Forgot your password? Ask the server owner to reset it.</p>
      <p className="muted small">New here? Accounts are created by the server owner.</p>
    </form>
  );
}
