import { Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { approveMt5Order, rejectMt5Order, type Mt5Approval } from "../../api/mt5";
import { secondsLeft } from "../../lib/mt5Bots";
import { useMt5Approvals } from "../mt5/useMt5Bots";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { Drawer } from "../ui/Drawer";
import { Toast } from "../ui/Toast";

function what(a: Mt5Approval): string {
  if (a.action === "exit") return `close its position ${a.plan.position_ticket ?? ""}`.trim();
  return `${a.plan.side ?? "buy"} ${a.symbol}`;
}

/** The current time, ticking twice a second only while something waits for a countdown. */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}

/**
 * The bell in the header: a count of orders that bots in approval mode are waiting to send, a tray with a live
 * countdown for each, and a toast when a new one arrives. An order left for 60 seconds is dropped.
 * Approving makes the order now, and it still goes through every check.
 */
export function ApprovalBell({ enabled = true }: { enabled?: boolean }) {
  const { items, error: readError, loaded, reload } = useMt5Approvals(enabled);
  const now = useNow(items.length > 0);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [toast, setToast] = useState<string | null>(null);
  const seen = useRef<Set<string> | null>(null);
  const waiting = items.filter((a) => secondsLeft(a.expires_at, now) > 0);

  // The first read only sets what is already waiting; later arrivals raise a toast.
  useEffect(() => {
    if (!loaded) return;
    if (seen.current === null) {
      seen.current = new Set(items.map((a) => a.id));
      return;
    }
    const fresh = items.filter((a) => !seen.current!.has(a.id));
    for (const a of fresh) seen.current.add(a.id);
    if (fresh.length > 0) {
      const first = fresh[0];
      setToast(fresh.length === 1 ? `${first.label || first.symbol} wants to ${what(first)}. Open the bell to decide.` : `${fresh.length} bot orders are waiting for approval.`);
    }
  }, [items, loaded]);

  async function decide(a: Mt5Approval, approve: boolean) {
    setBusy(a.id);
    setError("");
    try {
      if (approve) {
        const done = await approveMt5Order(a.id);
        setNotes((prev) => ({ ...prev, [a.id]: done.note }));
        setToast(done.note === "" ? "Approved." : `Approved: ${done.note}`);
      } else {
        await rejectMt5Order(a.id);
        setToast("Rejected. Nothing was sent.");
      }
      await reload();
    } catch (err) {
      setError(errorMessage(err));
      await reload();
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <button type="button" className="bell" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}
        aria-label={waiting.length === 0 ? "Approvals, none waiting" : `Approvals, ${waiting.length} waiting`}>
        <Bell size={18} aria-hidden="true" />
        {waiting.length > 0 && <span className="bell-count" aria-hidden="true">{waiting.length}</span>}
      </button>
      <Drawer open={open} title="Approvals" onClose={() => setOpen(false)}>
        <section className="mt5-approvals" aria-label="Bot orders waiting for approval">
          {waiting.length === 0 && <p className="ui-field-hint" role="status">No orders are waiting for approval.</p>}
          {waiting.map((a) => (
            <div key={a.id} className="mt5-approval" role="group" aria-label={`Approval for ${a.symbol}`}>
              <span>
                <strong>{a.label || a.symbol}</strong> wants to {what(a)}.{" "}
                <span className="ui-field-hint" aria-live="off">{secondsLeft(a.expires_at, now)} s left, then it is dropped.</span>
              </span>
              <span className="mt5-approval-actions">
                <Button variant="primary" busy={busy === a.id} onClick={() => void decide(a, true)}>Approve</Button>
                <Button variant="secondary" disabled={busy === a.id} onClick={() => void decide(a, false)}>Reject</Button>
              </span>
              {notes[a.id] !== undefined && <span className="ui-field-hint">{notes[a.id]}</span>}
            </div>
          ))}
          {readError !== "" && <Banner tone="danger" text={`Could not read the approvals: ${readError}`} action={{ label: "Retry", onClick: () => void reload() }} />}
          {error !== "" && <Banner tone="danger" text={error} onDismiss={() => setError("")} />}
        </section>
      </Drawer>
      {toast !== null && <Toast message={toast} tone="info" onDismiss={() => setToast(null)} />}
    </>
  );
}