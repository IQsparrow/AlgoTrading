import type { LiveStatus } from "../api/connections";
import { CONNECTIONS_HASH, sessionMissing, sessionState } from "../lib/brokerSession";
import { InlineNote } from "./ui/InlineNote";

/**
 * "Not connected, log in" for an India screen that needs the broker session. Renders nothing while the session
 * works or the status is not known yet. The screen resumes by itself: the shell polls the status, so this goes
 * away after login without a reload.
 */
export function SessionNotice({ status, detail }: { status: LiveStatus | null; detail: string }) {
  if (!sessionMissing(status)) return null;
  const state = sessionState(status);
  return (
    <InlineNote
      tone="warn"
      text={`Not connected, log in (Flattrade session ${state.text}). ${detail}`}
      action={{ label: "Open Connections", onClick: () => { window.location.hash = CONNECTIONS_HASH; } }}
    />
  );
}
