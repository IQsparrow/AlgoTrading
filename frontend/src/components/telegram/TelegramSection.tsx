import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { getAiUsage } from "../../api/ai";
import { errorMessage } from "../../api/client";
import { listMt5Connections, listMt5Deployments } from "../../api/mt5";
import { listAccounts, listDeployments } from "../../api/paper";
import {
  checkTelegramConnection, createTelegramLink, deleteTelegramConnection, deleteTelegramLink, getTelegramStatus, listTelegramChats, listTelegramLinks,
  listTelegramMessages, listTelegramReaders, loadTelegramAccountChats, saveTelegramConnection, updateTelegramLink,
  type TelegramAccountChat, type TelegramChat, type TelegramLink, type TelegramMessage, type TelegramReader, type TelegramRules, type TelegramStatus,
} from "../../api/telegram";
import { enumLabel, formatIstTime } from "../../lib/format";
import { describeInstrument } from "../../lib/paper";
import { isOutsideSignal } from "../../lib/signals";
import {
  DELETE_CONNECTION_NOTE, EMPTY_RULES, MT5_TARGET, PAPER_NOTE, connectionProblem, linkTarget, outcomeBadge, outcomeLabel, parseChatId, readerStatus, rulesProblem, sameRules, targetValue,
} from "../../lib/telegram";
import {
  CHATS_NOTE, DELETE_ACCOUNT_CONNECTION_NOTE, OFF_BY_OWNER, accountConnectionProblem, accountReaderOf, botReaderOf, formatCountdown, isAccountConnection, waitSeconds,
} from "../../lib/telegramLogin";
import { useCountdown } from "../../lib/useCountdown";
import { AccountLogin } from "./AccountLogin";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { DataTable } from "../ui/DataTable";
import { Drawer } from "../ui/Drawer";
import { FormField } from "../ui/FormField";
import { HelpTip } from "../ui/HelpTip";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { StatusPill } from "../ui/StatusPill";
import { Toast } from "../ui/Toast";
import { RulesEditor } from "./RulesEditor";

const POLL_MS = 10_000;
const TYPE_ID = "__type__";

interface DeploymentOption {
  id: string;
  label: string;
}

type Editing = { kind: "new" } | { kind: "edit"; link: TelegramLink } | { kind: "try" };

/** Paper deployments and MT5 demo bots that take outside signals, as one list for the picker. Either source may fail alone. */
async function loadTargets(): Promise<DeploymentOption[]> {
  const paper = listAccounts()
    .then(async (accounts) => {
      const lists = await Promise.all(accounts.map(async (a) => (await listDeployments(a.id)).map((d) => ({ a, d }))));
      return lists.flat().filter(({ d }) => isOutsideSignal(d)).map(({ a, d }) => ({
        id: d.id, label: `${a.name} · ${describeInstrument(d.instrument, "Instrument unavailable")} · ${d.mode === "paper-live" ? "Live paper" : "Paper"}`,
      }));
    })
    .catch(() => [] as DeploymentOption[]);
  const mt5 = listMt5Connections()
    .then(async (body) => {
      const lists = await Promise.all(body.items.map(async (c) => (await listMt5Deployments(c.id)).items.map((d) => ({ c, d }))));
      return lists.flat().filter(({ d }) => d.signal_source === "external").map(({ c, d }) => ({
        id: `${MT5_TARGET}${d.id}`, label: `MT5 demo · ${d.symbol} ${d.timeframe}${d.label ? ` · ${d.label}` : ""} · ${c.label}`,
      }));
    })
    .catch(() => [] as DeploymentOption[]);
  return [...(await paper), ...(await mt5)];
}

/** Signals → Telegram (B-27, D155): connect a bot, link chats to outside-signal paper deployments or MT5 demo bots, edit rules, read the log. */
export function TelegramSection({ onShowSignals }: { onShowSignals?: () => void }) {
  const [status, setStatus] = useState<TelegramStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [readers, setReaders] = useState<TelegramReader[]>([]);
  const [readerId, setReaderId] = useState("");
  const [links, setLinks] = useState<TelegramLink[] | null>(null);
  const [chats, setChats] = useState<TelegramChat[]>([]);
  const [deployments, setDeployments] = useState<DeploymentOption[] | null>(null);
  const [aiConfigured, setAiConfigured] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [fieldKey, setFieldKey] = useState(0);
  const [values, setValues] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState("");
  const [deletingConnection, setDeletingConnection] = useState(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [deletingLink, setDeletingLink] = useState<TelegramLink | null>(null);
  const [logLinkId, setLogLinkId] = useState("");
  const [messages, setMessages] = useState<TelegramMessage[] | null>(null);
  const [logError, setLogError] = useState("");

  const connection = status?.connection ?? null;
  const accountReader = accountReaderOf(readers);
  const botReader = botReaderOf(readers) ?? (accountReader === null ? readers[0] ?? null : null);
  // The bot reader stays the default; the account reader is offered only when the API lists it.
  const reader = readers.find((r) => r.id === readerId) ?? botReader ?? accountReader;
  const accountConnection = isAccountConnection(connection);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await getTelegramStatus());
      setStatusFailed(false);
    } catch {
      setStatusFailed(true);
    }
  }, []);

  const loadLinks = useCallback(async () => {
    try {
      const [linkBody, chatBody] = await Promise.all([listTelegramLinks(), listTelegramChats()]);
      setLinks(linkBody.items);
      setChats(chatBody.items);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadLinks();
    listTelegramReaders().then((body) => setReaders(body.items)).catch((err: unknown) => setError(errorMessage(err)));
    getAiUsage().then((usage) => setAiConfigured(usage.configured)).catch(() => setAiConfigured(false));
    void loadTargets().then(setDeployments);
    const timer = window.setInterval(() => void loadStatus(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [loadStatus, loadLinks]);

  // The message log of the chosen link, refreshed while it is open.
  useEffect(() => {
    if (logLinkId === "") return;
    let active = true;
    setMessages(null);
    setLogError("");
    const load = () =>
      listTelegramMessages(logLinkId)
        .then((body) => { if (active) { setMessages(body.items); setLogError(""); } })
        .catch((err: unknown) => { if (active) setLogError(errorMessage(err)); });
    void load();
    const timer = window.setInterval(() => void load(), POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [logLinkId]);

  const deploymentName = useMemo(() => new Map((deployments ?? []).map((d) => [d.id, d.label])), [deployments]);

  async function act(work: () => Promise<unknown>, done: string, after?: () => void) {
    setBusy(true);
    try {
      await work();
      after?.();
      setToast({ message: done, tone: "success" });
      await Promise.all([loadStatus(), loadLinks()]);
    } catch (err) {
      after?.();
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  async function saveConnection(event: FormEvent) {
    event.preventDefault();
    if (formReader === null) return;
    const missing = formReader.fields.find((f) => f.required && (values[f.name] ?? "").trim() === "");
    if (missing) {
      setFormError(`${missing.label} is required.`);
      return;
    }
    setFormError("");
    setBusy(true);
    try {
      await saveTelegramConnection(formReader.id, Object.fromEntries(formReader.fields.map((f) => [f.name, (values[f.name] ?? "").trim()])));
      setToast({ message: "Token saved.", tone: "success" });
      setReplacing(false);
      await loadStatus();
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      // The token is never kept after the request: clear the state and remount the field.
      setValues({});
      setFieldKey((n) => n + 1);
      setBusy(false);
    }
  }

  async function check() {
    setBusy(true);
    try {
      const result = await checkTelegramConnection();
      setToast({ message: result.ok ? `Telegram answered: ${result.account_name || "bot"}.` : result.message, tone: result.ok ? "success" : "error" });
      await loadStatus();
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const strip = readerStatus(status, statusFailed, formatIstTime);
  const problem = accountConnection ? accountConnectionProblem(connection) : connectionProblem(connection);
  // Replacing an account login stays with the account reader; a new connection uses the chosen reader.
  const formReader = replacing && accountConnection ? accountReader : reader;
  const showForm = formReader !== null && (connection === null || replacing);
  const accountOff = accountConnection && connection?.reader_enabled === false;
  const logLink = links?.find((l) => l.id === logLinkId) ?? null;

  return (
    <div className="signals-page tg-page">
      <div className="deployment-page-head">
        <div>
          <h2>Telegram signals <Badge variant="paper">PAPER · DEMO</Badge></h2>
          <p className="ui-field-hint">{PAPER_NOTE}</p>
        </div>
        <StatusPill tone={strip.tone}>{strip.text}</StatusPill>
      </div>

      {status !== null && !status.enabled && (
        <InlineNote text="The reader is off, so no messages arrive. You can still connect, link chats and test rules."
          help={<HelpTip label="Reader off">The owner sets TELEGRAM_READER_ENABLED=true in .env and restarts the backend.</HelpTip>} />
      )}
      {problem !== null && <Banner tone={problem === OFF_BY_OWNER ? "info" : "danger"} text={problem} />}
      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void loadLinks() }} />}

      <section className="tg-card" aria-label="Connect">
        <h3>{readers.length > 1 ? "Connect Telegram" : "Connect a bot"}</h3>
        {connection === null || replacing ? (
          readers.length > 1 && (
            <SelectField label="Reader" value={formReader?.id ?? ""} onValueChange={setReaderId} disabled={busy}
              options={readers.map((r) => ({ value: r.id, label: r.id === botReader?.id ? `${r.name} (Recommended)` : r.name }))} />
          )
        ) : null}
        {formReader !== null && <p className="ui-field-hint">{formReader.reads} {formReader.notes}</p>}
        {formReader?.interactive_login !== true && <p className="ui-field-hint">Owner steps for creating the bot are in docs/27_TELEGRAM_SIGNALS.md, section 8.</p>}
        {connection !== null && !replacing && (
          <div className="tg-row">
            <span><Badge variant="reviewed">{accountConnection ? "Logged in" : "Token saved"}</Badge> {connection.account_name || connection.reader_name}</span>
            <span className="connections-actions">
              <Button onClick={() => void check()} disabled={busy || accountOff}>Check</Button>
              {!accountOff && <Button onClick={() => setReplacing(true)} disabled={busy}>{accountConnection ? "Log in again" : "Replace token"}</Button>}
              <Button variant="danger" onClick={() => setDeletingConnection(true)} disabled={busy}>Delete connection</Button>
            </span>
          </div>
        )}
        {showForm && formReader !== null && formReader.interactive_login === true && (
          <AccountLogin reader={formReader} onLeave={replacing ? () => setReplacing(false) : undefined}
            onLoggedIn={async () => { setReplacing(false); setToast({ message: "Logged in.", tone: "success" }); await Promise.all([loadStatus(), loadLinks()]); }} />
        )}
        {showForm && formReader !== null && formReader.interactive_login !== true && (
          <form className="tg-form" onSubmit={(e) => void saveConnection(e)} noValidate aria-label="Telegram connection">
            {formReader.fields.map((f) => f.secret
              ? <FormField key={`${f.name}-${fieldKey}`} secret label={f.label} hint={f.help} onValueChange={(v) => setValues((all) => ({ ...all, [f.name]: v }))} />
              : <FormField key={`${f.name}-${fieldKey}`} label={f.label} hint={f.help} value={values[f.name] ?? ""} onValueChange={(v) => setValues((all) => ({ ...all, [f.name]: v }))} />)}
            {formError !== "" && <p className="ui-field-error" role="alert">{formError}</p>}
            <div className="connections-actions">
              <Button type="submit" variant="primary" busy={busy} busyLabel="Saving...">Save token</Button>
              {replacing && <Button onClick={() => { setReplacing(false); setValues({}); setFieldKey((n) => n + 1); setFormError(""); }} disabled={busy}>Cancel</Button>}
            </div>
          </form>
        )}
      </section>

      <section className="tg-card" aria-label="Links">
        <div className="tg-row">
          <h3>Linked chats</h3>
          <span className="connections-actions">
            <Button onClick={() => setEditing({ kind: "try" })}>Try rules</Button>
            <Button variant="primary" onClick={() => setEditing({ kind: "new" })} disabled={connection === null || busy}
              title={connection === null ? "Connect a bot first" : undefined}>Link a chat</Button>
          </span>
        </div>
        {connection === null && <p className="ui-field-hint">Connect a bot first, then link a chat to an outside-signal paper deployment or MT5 demo bot.</p>}
        <DataTable label="Telegram links" dense rows={links ?? []} rowKey={(l) => l.id} loading={links === null && error === ""}
          emptyMessage="No chats linked yet." columns={[
            { key: "chat", label: "Chat", render: (l: TelegramLink) => <>{l.chat_title || String(l.chat_id)}{l.label ? <span className="ui-field-hint"> · {l.label}</span> : null}</> },
            { key: "deployment", label: "Sends signals to", render: (l) => deploymentName.get(targetValue(l)) ?? (l.target === "mt5" ? "MT5 bot unavailable" : "Deployment unavailable") },
            { key: "enabled", label: "Enabled", render: (l) => (
              <input type="checkbox" role="switch" aria-label={`Enabled ${l.chat_title || l.chat_id}`} checked={l.enabled} disabled={busy}
                onChange={(e) => void act(() => updateTelegramLink(l.id, { enabled: e.target.checked }), e.target.checked ? "Link enabled." : "Link disabled.")} />
            ) },
            { key: "note", label: "Note", render: (l) => (l.status_note ? <Badge variant="review">{l.status_note}</Badge> : "--") },
            { key: "actions", label: "Actions", render: (l) => (
              <span className="connections-actions">
                <Button onClick={() => setEditing({ kind: "edit", link: l })} disabled={busy}>Rules</Button>
                <Button onClick={() => setLogLinkId(l.id)} aria-pressed={logLinkId === l.id}>Log</Button>
                <Button variant="danger" onClick={() => setDeletingLink(l)} disabled={busy}>Delete</Button>
              </span>
            ) },
          ]} />
      </section>

      {logLink !== null && (
        <section className="tg-card" aria-label="Message log">
          <div className="tg-row">
            <h3>Message log · {logLink.chat_title || logLink.chat_id}</h3>
            <Button onClick={() => setLogLinkId("")}>Close log</Button>
          </div>
          <p className="ui-field-hint">Refreshes every 10 seconds. Times are IST. Message text is shown as plain text.</p>
          {logError !== "" && <Banner tone="danger" text={logError} />}
          <DataTable label="Telegram messages" dense rows={messages ?? []} rowKey={(m) => m.id} loading={messages === null && logError === ""}
            emptyMessage="No messages read for this link yet." columns={[
              { key: "time", label: "Read", render: (m: TelegramMessage) => formatIstTime(m.read_at) },
              { key: "excerpt", label: "Message", render: (m) => <span className="tg-excerpt">{m.excerpt || "--"}</span> },
              { key: "outcome", label: "Outcome", render: (m) => <Badge variant={outcomeBadge(m.outcome)}>{outcomeLabel(m.outcome)}</Badge> },
              { key: "action", label: "Action", render: (m) => (m.action ? enumLabel(m.action) : "--") },
              { key: "detail", label: "Detail", render: (m) => m.detail || "--" },
              { key: "signal", label: "Signal", render: (m) => (m.signal_id === null ? "--" : onShowSignals ? <Button variant="ghost" onClick={onShowSignals}>View in Send signals</Button> : "Created") },
            ]} />
        </section>
      )}

      <Drawer open={editing !== null} title={editing?.kind === "edit" ? "Edit rules" : editing?.kind === "try" ? "Try rules" : "Link a chat"} onClose={() => setEditing(null)}>
        {editing?.kind === "try" && <TryRules aiConfigured={aiConfigured} onClose={() => setEditing(null)} />}
        {editing !== null && editing.kind !== "try" && (
          <LinkForm key={editing.kind === "edit" ? editing.link.id : "new"} editing={editing} chats={chats} accountReader={accountConnection ? accountReader : null} deployments={deployments ?? []} aiConfigured={aiConfigured}
            onCancel={() => setEditing(null)}
            onSaved={async (message) => {
              setEditing(null);
              setToast({ message, tone: "success" });
              await Promise.all([loadStatus(), loadLinks()]);
            }} />
        )}
      </Drawer>

      <ConfirmDialog open={deletingConnection} title="Delete the Telegram connection" consequence={accountConnection ? DELETE_ACCOUNT_CONNECTION_NOTE : DELETE_CONNECTION_NOTE} confirmLabel="Delete connection" busy={busy}
        onClose={() => setDeletingConnection(false)}
        onConfirm={() => void act(() => deleteTelegramConnection(), "Connection deleted.", () => { setDeletingConnection(false); setLogLinkId(""); })} />
      <ConfirmDialog open={deletingLink !== null} title="Delete link" confirmLabel="Delete link" busy={busy}
        consequence={`Stop reading ${deletingLink?.chat_title || deletingLink?.chat_id || "this chat"} for this deployment? Its message log is deleted too.`}
        onClose={() => setDeletingLink(null)}
        onConfirm={() => deletingLink && void act(() => deleteTelegramLink(deletingLink.id), "Link deleted.", () => { if (logLinkId === deletingLink.id) setLogLinkId(""); setDeletingLink(null); })} />
      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}

/** Write rules and test sample messages without a connection or a link. Nothing is saved. */
function TryRules({ aiConfigured, onClose }: { aiConfigured: boolean; onClose: () => void }) {
  const [rules, setRules] = useState<TelegramRules>(EMPTY_RULES);
  return (
    <div className="tg-form" role="group" aria-label="Try rules">
      <p className="ui-field-hint">Write keywords and test a sample message. Nothing here is saved and no signal is created.</p>
      <RulesEditor rules={rules} onChange={setRules} aiConfigured={aiConfigured} />
      <div className="connections-actions"><Button onClick={onClose}>Close</Button></div>
    </div>
  );
}

interface LinkFormProps {
  editing: Exclude<Editing, { kind: "try" }>;
  chats: TelegramChat[];
  /** The account reader when the connection is a Telegram account login: the chat list is then loaded on request. */
  accountReader: TelegramReader | null;
  deployments: DeploymentOption[];
  aiConfigured: boolean;
  onCancel: () => void;
  onSaved: (message: string) => Promise<void>;
}

/** Create a link (chat, deployment, rules) or edit an existing link's label and rules. */
function LinkForm({ editing, chats, accountReader, deployments, aiConfigured, onCancel, onSaved }: LinkFormProps) {
  const link = editing.kind === "edit" ? editing.link : null;
  const [chatChoice, setChatChoice] = useState(accountReader === null && chats[0] ? String(chats[0].chat_id) : TYPE_ID);
  const [accountChats, setAccountChats] = useState<TelegramAccountChat[] | null>(null);
  const [chatsBusy, setChatsBusy] = useState(false);
  const [chatsError, setChatsError] = useState("");
  const [chatsWait, setChatsWait] = useCountdown();
  const [chatId, setChatId] = useState("");
  const [deploymentId, setDeploymentId] = useState(deployments[0]?.id ?? "");
  const [label, setLabel] = useState(link?.label ?? "");
  const [rules, setRules] = useState<TelegramRules>(link?.rules ?? EMPTY_RULES);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  /** Asked from Telegram only when the user presses the button. A wait Telegram names disables the button until it passes. */
  async function loadChats() {
    setChatsBusy(true);
    setChatsError("");
    try {
      const body = await loadTelegramAccountChats();
      setAccountChats(body.items);
      const first = body.items.find((c) => !c.linked);
      if (first) setChatChoice(String(first.chat_id));
    } catch (err) {
      setChatsError(errorMessage(err));
      const asked = waitSeconds(err);
      if (asked !== null) setChatsWait(asked);
    } finally {
      setChatsBusy(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = rulesProblem(rules);
    if (problem !== null) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (link !== null) {
        await updateTelegramLink(link.id, { label: label.trim(), ...(sameRules(rules, link.rules) ? {} : { rules }) });
        await onSaved("Rules saved.");
        return;
      }
      const chosen = chatChoice === TYPE_ID ? parseChatId(chatId) : Number(chatChoice);
      if (chosen === null) {
        setError("Enter the chat id as a whole number, for example -1001234567890.");
        return;
      }
      if (deploymentId === "") {
        setError("Choose where the signals go: an outside-signal paper deployment or MT5 demo bot.");
        return;
      }
      await createTelegramLink({ chat_id: chosen, ...linkTarget(deploymentId), rules, enabled: false, ...(label.trim() ? { label: label.trim() } : {}) });
      await onSaved("Chat linked. It is disabled until you enable it.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="tg-form" onSubmit={(e) => void submit(e)} noValidate aria-label="Link settings">
      {link !== null ? (
        <p className="ui-field-hint">Chat {link.chat_title || link.chat_id}. The chat and deployment cannot change: delete the link and create it again.</p>
      ) : (
        <>
          {accountReader !== null && (
            <div className="tg-chats">
              <p className="ui-field-hint">{CHATS_NOTE}{accountReader.max_linked_chats ? ` At most ${accountReader.max_linked_chats} chats.` : ""}</p>
              <Button onClick={() => void loadChats()} busy={chatsBusy} busyLabel="Asking Telegram..." disabled={chatsWait > 0}>Load my chats</Button>
              {chatsWait > 0 && <p className="ui-field-hint" role="status">Telegram asks you to wait. You can load the list again in {formatCountdown(chatsWait)}.</p>}
              {chatsError !== "" && <p className="ui-field-error" role="alert">{chatsError}</p>}
              {accountChats !== null && accountChats.length === 0 && <p className="ui-field-hint">No groups or channels were found. Private chats are never listed.</p>}
            </div>
          )}
          <SelectField label="Chat" value={chatChoice} onValueChange={setChatChoice}
            hint={accountReader === null ? "Chats appear here after the bot has seen a message in them." : "Groups and channels of your account. Private chats are never listed."}
            options={[
              ...(accountReader === null ? chats.map((c) => ({ value: String(c.chat_id), label: `${c.title || c.chat_id} · ${c.kind}` }))
                : (accountChats ?? []).map((c) => ({ value: String(c.chat_id), label: `${c.title || c.chat_id} · ${c.kind}${c.linked ? " · already linked" : ""}`, disabled: c.linked }))),
              { value: TYPE_ID, label: "Type a chat id" },
            ]} />
          {chatChoice === TYPE_ID && <FormField label="Chat id" value={chatId} onValueChange={setChatId} inputMode="numeric" hint="Groups and channels have a negative id." />}
          {deployments.length === 0 ? (
            <Banner tone="info" text="Nothing takes outside signals yet. For Indian markets create a paper deployment under Run → Deployments with the signal source set to outside signals; for Forex create an MT5 bot with Entries come from set to Outside signals." />
          ) : (
            <SelectField label="Send signals to" value={deploymentId} onValueChange={setDeploymentId} hint="Outside-signal paper deployments and MT5 demo bots are offered."
              options={deployments.map((d) => ({ value: d.id, label: d.label }))} />
          )}
        </>
      )}
      <FormField label="Label" value={label} onValueChange={setLabel} maxLength={60} hint="Optional name for this link" />
      <RulesEditor rules={rules} onChange={setRules} aiConfigured={aiConfigured} disabled={busy} />
      {error !== "" && <p className="ui-field-error" role="alert">{error}</p>}
      <div className="connections-actions">
        <Button type="submit" variant="primary" busy={busy} busyLabel="Saving..." disabled={link === null && deployments.length === 0}>{link !== null ? "Save rules" : "Link chat"}</Button>
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </form>
  );
}
