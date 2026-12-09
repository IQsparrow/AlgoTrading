import { useState } from "react";
import { changePassword, type AuthUser } from "../api/auth";
import { errorMessage } from "../api/client";
import { passwordFormProblems, MIN_PASSWORD_LENGTH } from "../lib/users";
import { applyTheme, loadTheme, saveTheme, type Theme } from "../lib/theme";
import { roleLabel } from "../lib/shell";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";
import { Toast } from "./ui/Toast";
import { HelpTip } from "./ui/HelpTip";

/** Account: who you are, change your own password, theme. */
export function AccountScreen({ user }: { user: AuthUser | null }) {
  const [theme, setTheme] = useState<Theme>(() => loadTheme(window.localStorage));
  const [formKey, setFormKey] = useState(0);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const problems = passwordFormProblems({ current, next, confirm });

  function pickTheme(value: string) {
    const chosen: Theme = value === "light" ? "light" : "dark";
    setTheme(chosen);
    saveTheme(window.localStorage, chosen);
    applyTheme(document.documentElement, chosen);
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setShown(true);
    if (Object.keys(problems).length > 0) return;
    setBusy(true);
    setError("");
    try {
      await changePassword(current, next);
      setCurrent("");
      setNext("");
      setConfirm("");
      setShown(false);
      setFormKey((k) => k + 1);
      setToast("Password changed.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="account-page">
      <div className="deployment-page-head">
        <div>
          <div className="ui-heading-row"><h2>Account</h2><HelpTip label="Account">Your sign-in, password and appearance.</HelpTip></div>
        </div>
      </div>

      <section className="ui-card" aria-label="Profile">
        <h3>Profile</h3>
        {user === null ? <p className="ui-field-hint" role="status">Loading your profile...</p> : (
          <p>{user.email} <Badge variant={user.role === "owner" ? "owner" : "status"}>{roleLabel(user.role)}</Badge></p>
        )}
      </section>

      <form key={formKey} className="ui-card" onSubmit={(e) => void submit(e)} aria-label="Change password">
        <h3>Change password</h3>
        <FormField label="Current password" secret autoComplete="current-password" onValueChange={setCurrent} disabled={busy} error={shown ? problems.current : undefined} />
        <FormField label="New password" secret autoComplete="new-password" onValueChange={setNext} disabled={busy}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters.`} error={shown ? problems.next : undefined} />
        <FormField label="Repeat new password" secret autoComplete="new-password" onValueChange={setConfirm} disabled={busy} error={shown ? problems.confirm : undefined} />
        {error && <Banner tone="danger" text={error} />}
        <div><Button variant="primary" type="submit" busy={busy} busyLabel="Changing...">Change password</Button></div>
      </form>

      <section className="ui-card" aria-label="Appearance">
        <h3>Appearance</h3>
        <SelectField label="Theme" value={theme} onValueChange={pickTheme} hint="Saved on this device."
          options={[{ value: "dark", label: "Dark" }, { value: "light", label: "Light" }]} />
      </section>
      {toast && <Toast message={toast} onDismiss={() => setToast("")} />}
    </div>
  );
}
