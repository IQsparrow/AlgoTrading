import { useCallback, useEffect, useState } from "react";
import { ApiError, errorMessage } from "../api/client";
import { createUser, listUsers, updateUser, type UserRole, type UserRow } from "../api/users";
import { formatIstDate } from "../lib/format";
import { emailProblem, isSelf, newPasswordProblem, sortUsers } from "../lib/users";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { SelectField } from "./ui/SelectField";
import { Toast } from "./ui/Toast";

const ROLES = [{ value: "member", label: "Member" }, { value: "owner", label: "Owner" }];

function AddUserForm({ onCreate, onCancel }: { onCreate: (body: { email: string; password: string; role: UserRole }) => Promise<void>; onCancel: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("member");
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const emailError = emailProblem(email);
  const passwordError = newPasswordProblem(password);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setShown(true);
    if (emailError || passwordError) return;
    setBusy(true);
    setError("");
    try {
      await onCreate({ email: email.trim(), password, role });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="ai-panel" noValidate onSubmit={(e) => void submit(e)} aria-label="Add user">
      <FormField label="Email" type="email" value={email} onValueChange={setEmail} disabled={busy} autoComplete="off" error={shown ? (emailError ?? undefined) : undefined} />
      <FormField label="Password" secret onValueChange={setPassword} disabled={busy} hint="At least 12 characters. Share it with the user privately; they can change it under Account."
        error={shown ? (passwordError ?? undefined) : undefined} />
      <SelectField label="Role" value={role} onValueChange={(v) => setRole(v as UserRole)} disabled={busy} options={ROLES}
        hint="Members use the app but cannot change server-wide settings." />
      {error && <Banner tone="danger" text={error} />}
      <div className="ui-dialog-actions">
        <Button onClick={onCancel} disabled={busy}>Cancel</Button>
        <Button variant="primary" type="submit" busy={busy} busyLabel="Adding...">Add user</Button>
      </div>
    </form>
  );
}

/** Users (owner only): list, add, role and active switch. A 403 means the caller is not an owner. */
export function UsersScreen({ role, meId }: { role: string | null; meId: string | null }) {
  const [users, setUsers] = useState<UserRow[] | null>(null);
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [adding, setAdding] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ message: string; tone: "success" | "error" } | null>(null);

  const load = useCallback(async () => {
    setError("");
    try {
      setUsers(sortUsers((await listUsers()).items));
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setForbidden(true);
      else setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    if (role === "owner") void load();
  }, [role, load]);

  if (role !== null && role !== "owner") return <EmptyState message="Owner only. Ask the server owner to manage users." />;
  if (forbidden) return <EmptyState message="Owner only. The server refused this request." />;

  async function change(user: UserRow, patch: { role?: UserRole; is_active?: boolean }, done: string) {
    setBusyId(user.id);
    try {
      const saved = await updateUser(user.id, patch);
      setUsers((list) => (list ? list.map((u) => (u.id === saved.id ? saved : u)) : list));
      setToast({ message: done, tone: "success" });
    } catch (err) {
      setToast({ message: errorMessage(err), tone: "error" });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="users-page">
      <div className="deployment-page-head">
        <div>
          <h2>Users</h2>
          <p className="ui-field-hint">Everyone who can sign in to this server. Each user has their own accounts, strategies and connections. The last active owner cannot be demoted or switched off.</p>
        </div>
        <Button variant="primary" onClick={() => setAdding(true)} disabled={role !== "owner"}>Add user</Button>
      </div>
      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void load() }} />}
      <DataTable label="Users" rows={users ?? []} rowKey={(u: UserRow) => u.id} loading={users === null && error === "" && role === "owner"} stickyFirst
        emptyMessage="No users." columns={[
          { key: "email", label: "Email", render: (u) => <>{u.email} {isSelf(u, meId) && <Badge variant="status">You</Badge>}</> },
          { key: "role", label: "Role", render: (u) => (
            <SelectField label={`Role for ${u.email}`} value={u.role} options={ROLES} disabled={isSelf(u, meId) || busyId === u.id}
              onValueChange={(v) => void change(u, { role: v as UserRole }, `${u.email} is now ${v}.`)} />
          ) },
          { key: "active", label: "Active", render: (u) => (
            <label className="rates-check">
              <input type="checkbox" role="switch" aria-label={`Active ${u.email}`} checked={u.is_active} disabled={isSelf(u, meId) || busyId === u.id}
                onChange={(e) => void change(u, { is_active: e.target.checked }, `${u.email} ${e.target.checked ? "can sign in again" : "is switched off"}.`)} />
              {u.is_active ? "Active" : "Off"}
            </label>
          ) },
          { key: "created", label: "Added", render: (u) => formatIstDate(u.created_at) },
        ]} />
      <Drawer open={adding} title="Add user" onClose={() => setAdding(false)}>
        {adding && <AddUserForm onCancel={() => setAdding(false)} onCreate={async (body) => {
          await createUser(body);
          setAdding(false);
          setToast({ message: `Added ${body.email}.`, tone: "success" });
          await load();
        }} />}
      </Drawer>
      {toast && <Toast message={toast.message} tone={toast.tone} onDismiss={() => setToast(null)} />}
    </div>
  );
}
