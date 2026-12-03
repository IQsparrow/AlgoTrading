import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { approveMt5Order, rejectMt5Order, type Mt5Approval } from "../../api/mt5";
import { secondsLeft } from "../../lib/mt5Bots";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { useMt5Approvals } from "./useMt5Bots";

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
 * Orders that bots in approval mode are waiting to send, on any screen, each with a countdown. An order
 * left for 60 seconds is dropped. Approving makes the order now, and it still goes through every check.
 */
export function Mt5ApprovalBanner({ enabled = true }: { enabled?: boolean }) {
  const { items, reload } = useMt5Approvals(enabled);
  const now = useNow(items.length > 0);
  const [busy, setBusy] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const waiting = items.filter((a) => secondsLeft(a.expires_at, now) > 0);

  async function decide(a: Mt5Approval, approve: boolean) {
    setBusy(a.id);
    setError("");
    try {
      if (approve) {
        const done = await approveMt5Order(a.id);
        setNotes((prev) => ({ ...prev, [a.id]: done.note }));
      } else {
        await rejectMt5Order(a.id);
      }
      await reload();
    } catch (err) {
      setError(errorMessage(err));
      await reload();
    } finally {
      setBusy("");
    }
  }

  if (waiting.length === 0 && error === "") return null;
  return (
    <section className="mt5-approvals" aria-label="Bot orders waiting for approval">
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
      {error !== "" && <Banner tone="danger" text={error} onDismiss={() => setError("")} />}
    </section>
  );
}
