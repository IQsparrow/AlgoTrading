import { lazy, Suspense, useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT, clearToken, getToken } from "./api/client";
import { SignInPage } from "./components/SignInPage";
import { AppShell } from "./components/shell/AppShell";
import { parseChartHash, type ParsedRoute } from "./lib/mt5Chart";
import { SESSION_ENDED_NOTICE } from "./lib/signin";

const UiPreview = lazy(() => import("./components/ui/UiPreview"));
const Mt5ChartWorkspace = lazy(() => import("./components/mt5/Mt5ChartWorkspace").then((m) => ({ default: m.Mt5ChartWorkspace })));

export default function App() {
  const [preview, setPreview] = useState(() => window.location.hash === "#/ui-preview");
  const [chart, setChart] = useState<ParsedRoute | null>(() => parseChartHash(window.location.hash));
  const [authed, setAuthed] = useState<boolean>(() => getToken() !== null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    const onHash = () => {
      setPreview(window.location.hash === "#/ui-preview");
      setChart(parseChartHash(window.location.hash));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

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
  if (authed && chart) {
    // The chart workspace is its own screen at its own address (#/mt5/chart?c=..&s=..&tf=..), so a tab can be reloaded or bookmarked.
    return (
      <Suspense fallback={<p role="status">Loading the chart...</p>}>
        <Mt5ChartWorkspace key={chart.connection} route={chart} onBack={() => { window.location.hash = ""; }} />
      </Suspense>
    );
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
