import { useEffect, useState } from "react";
import { AUTH_EXPIRED_EVENT, clearToken, getToken } from "./api/client";
import { SignInPage } from "./components/SignInPage";
import { AppShell } from "./components/shell/AppShell";
import { SESSION_ENDED_NOTICE } from "./lib/signin";

export default function App() {
  const [authed, setAuthed] = useState<boolean>(() => getToken() !== null);
  const [notice, setNotice] = useState<string | null>(null);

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
