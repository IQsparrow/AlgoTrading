import { useEffect, useRef, useState, type FormEvent } from "react";
import { useCountdown } from "../../lib/useCountdown";
import {
  cancelTelegramLogin, getTelegramLogin, startTelegramLogin, submitTelegramLoginCode, submitTelegramLoginPassword,
  type TelegramLogin, type TelegramLoginResult, type TelegramReader,
} from "../../api/telegram";
import {
  ACK_TEXT, CODE_TEXT, EXPIRED_TEXT, OWNER_STEPS_TEXT, PASSWORD_HINT, PASSWORD_TEXT, formatCountdown, loginErrorText, safeDocsUrl, waitSeconds,
} from "../../lib/telegramLogin";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";

interface Props {
  reader: TelegramReader;
  /** Called once the login finished: the connection is saved. */
  onLoggedIn: () => void | Promise<void>;
  /** Present when this replaces an existing login: lets the user leave without logging in again. */
  onLeave?: () => void;
}

const STEP_A_FIELDS = ["api_id", "api_hash", "phone"];

/**
 * Telegram user-account login (B-27b, docs/27 section 9): the warning first, a tick, then three requests.
 * Every typed value is cleared after each request, successful or not, and none is kept anywhere else.
 */
export function AccountLogin({ reader, onLoggedIn, onLeave }: Props) {
  const [login, setLogin] = useState<TelegramLogin | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [ack, setAck] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [fieldKey, setFieldKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [expires, setExpires] = useCountdown();
  const [wait, setWait] = useCountdown();
  const expiringFor = useRef<string | null>(null);

  const step = login?.pending ? login.step : null;
  const off = login !== null && !login.enabled;

  function clearFields() {
    setValues({});
    setFieldKey((n) => n + 1);
  }

  function show(next: TelegramLogin) {
    setLogin(next);
    expiringFor.current = next.pending ? (next.step ?? "") : null;
    setExpires(next.pending ? Math.max(next.expires_in_seconds, 1) : 0);
    setWait(next.next_code_request_in_seconds);
  }

  useEffect(() => {
    let active = true;
    getTelegramLogin()
      .then((next) => { if (active) show(next); })
      .catch((err: unknown) => { if (active) setError(loginErrorText(err)); })
      .finally(() => { if (active) setLoaded(true); });
    return () => { active = false; };
    // The login is read once on load, to resume at the waiting step.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The half-finished login lasts a few minutes; when the count runs out the user starts again.
  useEffect(() => {
    if (expires === 0 && expiringFor.current !== null && login?.pending) {
      expiringFor.current = null;
      setLogin({ ...login, pending: false, step: null });
      setError(EXPIRED_TEXT);
      clearFields();
    }
  }, [expires, login]);

  async function run(work: () => Promise<TelegramLoginResult | null>) {
    setBusy(true);
    setError("");
    try {
      const result = await work();
      if (result === null) {
        const fresh = await getTelegramLogin().catch(() => null);
        if (fresh) show(fresh);
        else setLogin(null);
      } else if (result.step === "done") {
        setLogin(null);
        expiringFor.current = null;
        setExpires(0);
        await onLoggedIn();
      } else {
        show(result);
      }
    } catch (err) {
      setError(loginErrorText(err));
      const asked = waitSeconds(err);
      if (asked !== null) setWait(asked);
      // Where the login stands may have changed (expired, too many wrong tries): ask, show what it says.
      getTelegramLogin().then((fresh) => { show(fresh); if (asked !== null) setWait(asked); }).catch(() => undefined);
    } finally {
      clearFields();
      setBusy(false);
    }
  }

  function requiredMissing(names: string[]): string | null {
    for (const name of names) {
      if ((values[name] ?? "").trim() === "") {
        const label = reader.fields.find((f) => f.name === name)?.label ?? (name === "code" ? "Login code" : PASSWORD_TEXT);
        return `${label} is required.`;
      }
    }
    return null;
  }

  function sendCode(event: FormEvent) {
    event.preventDefault();
    const missing = requiredMissing(STEP_A_FIELDS);
    if (missing) { setError(missing); return; }
    const body = { api_id: (values.api_id ?? "").trim(), api_hash: (values.api_hash ?? "").trim(), phone: (values.phone ?? "").trim() };
    void run(() => startTelegramLogin(body));
  }

  function sendCodeConfirm(event: FormEvent) {
    event.preventDefault();
    const missing = requiredMissing(["code"]);
    if (missing) { setError(missing); return; }
    const code = (values.code ?? "").trim();
    void run(() => submitTelegramLoginCode(code));
  }

  function sendPassword(event: FormEvent) {
    event.preventDefault();
    const missing = requiredMissing(["password"]);
    if (missing) { setError(missing); return; }
    const password = values.password ?? "";
    void run(() => submitTelegramLoginPassword(password));
  }

  const set = (name: string) => (value: string) => setValues((all) => ({ ...all, [name]: value }));
  const docs = safeDocsUrl(reader.docs_url);
  const waiting = wait > 0;

  return (
    <div className="tg-login" role="group" aria-label="Telegram account login">
      <div className="tg-warning">
        <Banner tone="danger" text={reader.warning ?? ""} />
      </div>
      <p className="ui-field-hint">
        {OWNER_STEPS_TEXT}{docs && <> Get the API id and hash at <a href={docs} target="_blank" rel="noopener noreferrer">{docs.replace(/^https:\/\//, "")}</a>.</>}
      </p>

      {off && <Banner tone="info" text="The account reader is switched off on the server, so a login cannot start." />}
      {!loaded && <p className="ui-field-hint" role="status">Checking where your login stands...</p>}

      {loaded && !off && step === null && (
        <form className="tg-form" onSubmit={sendCode} noValidate aria-label="Start the Telegram login">
          <label className="rates-check">
            <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} disabled={busy} /> {ACK_TEXT}
          </label>
          {reader.fields.map((f) => (
            <FormField key={`${f.name}-${fieldKey}`} secret label={f.label} hint={f.help} disabled={!ack || busy} onValueChange={set(f.name)} />
          ))}
          {waiting && <p className="ui-field-hint" role="status">Telegram asks you to wait. You can ask for a code again in {formatCountdown(wait)}.</p>}
          {error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
          <div className="connections-actions">
            <Button type="submit" variant="primary" busy={busy} busyLabel="Asking Telegram..." disabled={!ack || waiting}>Send code</Button>
            {onLeave && <Button onClick={onLeave} disabled={busy}>Cancel</Button>}
          </div>
        </form>
      )}

      {loaded && !off && step === "code" && login && (
        <form className="tg-form" onSubmit={sendCodeConfirm} noValidate aria-label="Confirm the Telegram code">
          <p>{CODE_TEXT}</p>
          <p className="ui-field-hint" role="status">Expires in {formatCountdown(expires)} · tries left {login.tries_left}</p>
          <FormField key={`code-${fieldKey}`} secret label="Login code" inputMode="numeric" disabled={busy} onValueChange={set("code")} />
          {waiting && <p className="ui-field-hint" role="status">Telegram asks you to wait {formatCountdown(wait)} before trying again.</p>}
          {error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
          <div className="connections-actions">
            <Button type="submit" variant="primary" busy={busy} busyLabel="Confirming..." disabled={waiting}>Confirm</Button>
            <Button onClick={() => void run(() => cancelTelegramLogin().then(() => null))} disabled={busy}>Cancel login</Button>
          </div>
        </form>
      )}

      {loaded && !off && step === "password" && login && (
        <form className="tg-form" onSubmit={sendPassword} noValidate aria-label="Confirm the two-step password">
          <p className="ui-field-hint" role="status">Expires in {formatCountdown(expires)} · tries left {login.tries_left}</p>
          <FormField key={`password-${fieldKey}`} secret label={PASSWORD_TEXT} hint={PASSWORD_HINT} disabled={busy} onValueChange={set("password")} />
          {waiting && <p className="ui-field-hint" role="status">Telegram asks you to wait {formatCountdown(wait)} before trying again.</p>}
          {error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
          <div className="connections-actions">
            <Button type="submit" variant="primary" busy={busy} busyLabel="Confirming..." disabled={waiting}>Confirm</Button>
            <Button onClick={() => void run(() => cancelTelegramLogin().then(() => null))} disabled={busy}>Cancel login</Button>
          </div>
        </form>
      )}

      {loaded && off && error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
    </div>
  );
}
