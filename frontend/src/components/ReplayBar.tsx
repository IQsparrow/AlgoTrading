import { useState, type FormEvent } from "react";
import { REPLAY_SPEEDS, type ReplaySpeed } from "../lib/replay";

interface Props {
  active: boolean;
  busy: boolean;
  playing: boolean;
  speed: ReplaySpeed;
  onSpeed: (speed: ReplaySpeed) => void;
  /** Label for the bar the replay is currently on. */
  cursorLabel: string | null;
  onStart: (date: string) => void;
  onStep: (direction: -1 | 1) => void;
  onTogglePlay: () => void;
  onExit: () => void;
}

/**
 * Bar replay controls. Replay reveals bars one at a time from a chosen IST date; the
 * client never requests bars after the cursor (docs/16).
 */
export function ReplayBar({
  active,
  busy,
  playing,
  speed,
  onSpeed,
  cursorLabel,
  onStart,
  onStep,
  onTogglePlay,
  onExit,
}: Props) {
  const [date, setDate] = useState("");

  function submitStart(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (date) {
      onStart(date);
    }
  }

  if (!active) {
    return (
      <form className="replay-bar" onSubmit={submitStart}>
        <span className="replay-label">Replay</span>
        <input
          type="date"
          aria-label="Replay start date (IST)"
          value={date}
          onChange={(e) => setDate(e.target.value)}
        />
        <button type="submit" disabled={!date || busy}>
          Start
        </button>
      </form>
    );
  }

  return (
    <div className="replay-bar">
      <span className="replay-label on">REPLAY</span>
      <button type="button" aria-label="Step back" onClick={() => onStep(-1)} disabled={busy}>
        Back
      </button>
      <button type="button" aria-label={playing ? "Pause" : "Play"} onClick={onTogglePlay}>
        {playing ? "Pause" : "Play"}
      </button>
      <label className="pane-select">
        <span className="muted small">Speed</span>
        <select
          aria-label="Replay speed"
          value={speed}
          onChange={(e) => onSpeed(Number(e.target.value) as ReplaySpeed)}
        >
          {REPLAY_SPEEDS.map((s) => (
            <option key={s} value={s}>
              {s}x
            </option>
          ))}
        </select>
      </label>
      <button type="button" aria-label="Step forward" onClick={() => onStep(1)} disabled={busy}>
        Forward
      </button>
      {cursorLabel && <span className="muted small">at {cursorLabel}</span>}
      <button type="button" onClick={onExit}>
        Exit replay
      </button>
    </div>
  );
}
