import { useCallback, useEffect, useMemo, useState } from "react";
import { getAccount, listAccounts, setKillSwitch, updateRiskProfile, type RiskProfileUpdate } from "../../api/paper";
import type { PaperAccount, PaperAccountView } from "../../api/types";
import { errorMessage, } from "../../api/client";
import { listMt5Connections, type Mt5Connection } from "../../api/mt5";
import { lastConnectionKey } from "../../lib/mt5Chart";
import type { MarketId } from "../../lib/nav";
import { Mt5RiskPanel } from "../mt5/Mt5RiskPanel";
import { useMt5Risk } from "../mt5/useMt5Orders";
import { RiskLimitsForm } from "../RiskLimitsForm";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState } from "../ui/EmptyState";
import { SelectField } from "../ui/SelectField";

/** Paper trading limits of the chosen paper account. The same form the deployments screen used to hold. */
function PaperLimits() {
  const [accounts, setAccounts] = useState<PaperAccount[] | null>(null);
  const [accountId, setAccountId] = useState("");
  const [view, setView] = useState<PaperAccountView | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmKill, setConfirmKill] = useState(false);

  const load = useCallback(async (id: string) => {
    try {
      setView(await getAccount(id));
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    let active = true;
    listAccounts()
      .then((list) => {
        if (!active) return;
        setAccounts(list);
        setAccountId(list[0]?.id ?? "");
      })
      .catch((err: unknown) => {
        if (!active) return;
        setAccounts([]);
        setError(errorMessage(err));
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setView(null);
    if (accountId !== "") void load(accountId);
  }, [accountId, load]);

  async function save(body: RiskProfileUpdate) {
    setBusy(true);
    setNote("");
    try {
      await updateRiskProfile(accountId, body);
      await load(accountId);
      setNote("Risk limits saved.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function toggleKill() {
    if (view === null) return;
    setBusy(true);
    setNote("");
    try {
      await setKillSwitch(accountId, !view.kill_switch);
      await load(accountId);
      setNote("Account kill switch updated.");
      setConfirmKill(false);
    } catch (err) {
      setError(errorMessage(err));
      setConfirmKill(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ui-card" aria-label="Paper trading limits">
      <h3>Paper trading limits</h3>
      <p className="ui-field-hint">The checks every paper order meets before it is accepted.</p>
      {error !== "" && <Banner tone="danger" text={error} action={accountId !== "" ? { label: "Retry", onClick: () => void load(accountId) } : undefined} />}
      {accounts === null && error === "" && <p className="ui-field-hint" role="status">Loading the paper accounts...</p>}
      {accounts !== null && accounts.length === 0 && <EmptyState message="No paper account yet. Create one in Automation, then its limits appear here." />}
      {accounts !== null && accounts.length > 1 && (
        <SelectField label="Paper account" value={accountId} onValueChange={setAccountId} options={accounts.map((a) => ({ value: a.id, label: a.name }))} />
      )}
      {view !== null && <RiskLimitsForm key={`${view.id}-${view.risk_profile.version}`} profile={view.risk_profile} busy={busy} onSave={(body) => void save(body)} />}
      {view !== null && (
        <div className="risk-kill">
          <h3>Account kill switch</h3>
          <p className="ui-field-hint">Blocks new entries on this paper account. Exits still run. The market kill switch is in the header.</p>
          <Button variant="danger" aria-pressed={view.kill_switch} disabled={busy} onClick={() => setConfirmKill(true)}>
            {view.kill_switch ? "Account kill switch ON" : "Account kill switch"}
          </Button>
          {view.kill_switch && <Banner tone="danger" text="Account kill switch is on. New entries are blocked; exits still run." />}
        </div>
      )}
      {note !== "" && <p className="ui-field-hint" role="status">{note}</p>}
      <ConfirmDialog
        open={confirmKill}
        title={view?.kill_switch ? "Turn account kill switch off?" : "Turn account kill switch on?"}
        consequence={view?.kill_switch ? "New entries are allowed again on this account." : "New entries are blocked on this account. Exits still run."}
        busy={busy}
        onClose={() => setConfirmKill(false)}
        onConfirm={() => void toggleKill()}
      />
    </section>
  );
}

function Mt5Limits({ userId }: { userId: string | null }) {
  const user = userId ?? "anonymous";
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [error, setError] = useState("");
  const [chosen, setChosen] = useState(() => window.localStorage.getItem(lastConnectionKey(user)) ?? "");

  const load = useCallback(() => {
    listMt5Connections()
      .then((next) => {
        setConnections(next.items);
        setError("");
      })
      .catch((err: unknown) => setError(errorMessage(err)));
  }, []);
  useEffect(load, [load]);

  const connection = useMemo(() => connections?.find((c) => c.id === chosen) ?? connections?.[0] ?? null, [connections, chosen]);
  const riskState = useMt5Risk(connection?.id ?? "");

  return (
    <div className="settings-stack">
      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: load }} />}
      {connections === null && error === "" && <p className="ui-field-hint" role="status">Loading the MT5 connections...</p>}
      {connections !== null && connections.length === 0 && <EmptyState message="No MT5 connection yet. Create one in Connections, then its limits appear here." />}
      {connection !== null && (
        <>
          {(connections?.length ?? 0) > 1 && (
            <SelectField label="MT5 connection" value={connection.id}
              onValueChange={(id) => { setChosen(id); window.localStorage.setItem(lastConnectionKey(user), id); }}
              options={(connections ?? []).map((c) => ({ value: c.id, label: c.label }))} />
          )}
          <Mt5RiskPanel connection={connection} risk={riskState.risk} error={riskState.error} save={riskState.save} />
        </>
      )}
    </div>
  );
}

/** Settings > Risk limits of one market: India's paper accounts, or Forex's MT5 connections. */
export function RiskSettings({ userId, market }: { userId: string | null; market: MarketId }) {
  return <div className="settings-stack">{market === "india" ? <PaperLimits /> : <Mt5Limits userId={userId} />}</div>;
}