import { useState, type FormEvent } from "react";
import { REPLAY_SPEEDS, type ReplaySpeed } from "../lib/replay";
import { ChevronLeft, ChevronRight, Pause, Play, X } from "lucide-react";
import { Button } from "./ui/Button";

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
  /** Accessible name of the start date field; Forex replays start on a UTC day. */
  dateLabel?: string;
  /** Speeds to offer; the Indian chart uses the full list. */
  speeds?: readonly ReplaySpeed[];
  /** Pick a date and a time (IST) instead of a date; `onStart` then gets "YYYY-MM-DDTHH:mm". */
  withTime?: boolean;
  /** Start at the bar the pointer last touched. Shown only when given. */
  onStartHere?: () => void;
  startHereDisabled?: boolean;
  /** Leave replay for the live chart. Shown while replaying when given. */
  onJumpToLive?: () => void;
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
  dateLabel = "Replay start date (IST)",
  speeds = REPLAY_SPEEDS,
  withTime = false,
  onStartHere,
  startHereDisabled = false,
  onJumpToLive,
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
          type={withTime ? "datetime-local" : "date"}
          aria-label={dateLabel}
          value={date}
          onChange={(e) => setDate(e.target.value)}
        />
        <Button type="submit" disabled={!date || busy} title="Start replay">
          <Play size={16} aria-hidden="true" /> Start
        </Button>
        {onStartHere && (
          <Button onClick={onStartHere} disabled={startHereDisabled || busy} title="Start replay at the bar under the pointer">
            Start at pointer bar
          </Button>
        )}
      </form>
    );
  }

  return (
    <div className="replay-bar">
      <span className="replay-label on">REPLAY</span>
      <Button aria-label="Step back" title="Step back" onClick={() => onStep(-1)} disabled={busy}>
        <ChevronLeft size={16} aria-hidden="true" />
      </Button>
      <Button aria-label={playing ? "Pause" : "Play"} title={playing ? "Pause" : "Play"} onClick={onTogglePlay}>
        {playing ? <Pause size={16} aria-hidden="true" /> : <Play size={16} aria-hidden="true" />}
      </Button>
      <label className="pane-select">
        <span className="muted small">Speed</span>
        <select
          aria-label="Replay speed"
          value={speed}
          onChange={(e) => onSpeed(Number(e.target.value) as ReplaySpeed)}
        >
          {speeds.map((s) => (
            <option key={s} value={s}>
              {s}x
            </option>
          ))}
        </select>
      </label>
      <Button aria-label="Step forward" title="Step forward" onClick={() => onStep(1)} disabled={busy}>
        <ChevronRight size={16} aria-hidden="true" />
      </Button>
      {cursorLabel && <span className="muted small">at {cursorLabel}</span>}
      {onJumpToLive && <Button onClick={onJumpToLive} title="Leave replay and show the live chart">Jump to live</Button>}
      <Button onClick={onExit} title="Exit replay"><X size={16} aria-hidden="true" /> Exit replay</Button>
    </div>
  );
}
