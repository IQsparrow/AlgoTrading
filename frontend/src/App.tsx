import { lazy, Suspense, useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT, clearToken, getToken, restoreSession, serveSession } from "./api/client";
import { SignInPage } from "./components/SignInPage";
import { AppShell } from "./components/shell/AppShell";
import { SESSION_ENDED_NOTICE } from "./lib/signin";

const UiPreview = lazy(() => import("./components/ui/UiPreview"));

export default function App() {
  const [preview, setPreview] = useState(() => window.location.hash === "#/ui-preview");
  const [authed, setAuthed] = useState<boolean>(() => getToken() !== null);
  // A tab opened from another one (a chart in a new tab) asks the open tabs for the session before showing the sign in page.
  const [restoring, setRestoring] = useState<boolean>(() => getToken() === null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const onHash = () => setPreview(window.location.hash === "#/ui-preview");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => serveSession(), []);

  useEffect(() => {
    if (!restoring) return;
    let active = true;
    void restoreSession().then((ok) => {
      if (!active) return;
      setAuthed(ok);
      setRestoring(false);
    });
    return () => {
      active = false;
    };
  }, [restoring]);

  useEffect(() => {
    const onExpired = () => {
      setNotice(SESSION_ENDED_NOTICE);
      setAuthed(false);
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  function logout() {
    clearToken();
    setNotice(null);
    setAuthed(false);
  }

  if (preview) {
    return <Suspense fallback={<p role="status">Loading preview...</p>}><UiPreview /></Suspense>;
  }
  if (restoring) {
    return <p className="ui-field-hint" role="status">Checking for a signed-in tab...</p>;
  }
  if (authed) {
    return <AppShell onSignOut={logout} />;
  }
  return (
    <SignInPage
      notice={notice}
      onLoggedIn={() => {
        setNotice(null);
        setAuthed(true);
      }}
    />
  );
}