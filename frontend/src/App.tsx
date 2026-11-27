import { useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT, clearToken, getToken } from "./api/client";
import { LoginForm } from "./components/LoginForm";
import { AppShell } from "./components/shell/AppShell";

export default function App() {
  const [authed, setAuthed] = useState<boolean>(() => getToken() !== null);
  const [health, setHealth] = useState<string>("checking...");

  useEffect(() => {
    if (authed) {
      return;
    }
    fetch("/health")
      .then((r) => r.json())
      .then((d) => setHealth(d.status ?? "unknown"))
      .catch(() => setHealth("backend unreachable"));
  }, [authed]);

  useEffect(() => {
    const onExpired = () => setAuthed(false);
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  function logout() {
    clearToken();
    setAuthed(false);
  }

  if (authed) {
    return <AppShell onSignOut={logout} />;
  }
  return (
    <div className="login-page">
      <div className="login-wrap">
        <LoginForm onLoggedIn={() => setAuthed(true)} />
      </div>
      <p className="muted small login-health">Backend: {health}</p>
    </div>
  );
}
