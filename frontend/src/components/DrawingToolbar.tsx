import { useCallback, useRef, useState } from "react";
import {
  Activity, AlignJustify, ArrowRight, ArrowUpRight, Brush, BrushCleaning, Circle, Crosshair, DraftingCompass, Expand, Eye, EyeOff, Fan, GitFork, Highlighter, Info, Lock, LockOpen,
  Magnet, MessageSquare, Minus, MoveDiagonal, MoveHorizontal, MoveUpRight, MoveVertical, PencilLine, Pin, Plus, Radius, Redo2, Rows3, Ruler, SeparatorVertical, Slash, Smile, Spline,
  Square, Tag, Timer, TrendingDown, TrendingUp, TrendingUpDown, Triangle, Type, Undo2, Waypoints, ZoomIn,
} from "lucide-react";
import type { DrawingTool } from "../lib/drawingsStore";
import { STAMPS, TOOL_GROUPS, TOOL_INFO } from "../lib/drawingTools";
import { useDismiss } from "./chart/useDismiss";
import { Button } from "./ui/Button";

const ICONS: Record<DrawingTool, typeof Minus> = {
  select: Crosshair, trend: Slash, ray: MoveUpRight, extended: MoveDiagonal, hline: Minus, hray: ArrowRight, vline: SeparatorVertical,
  channel: TrendingUpDown, fib: AlignJustify, fibext: Rows3, xabcd: Waypoints, abcd: Spline, shoulders: Activity, long: TrendingUp,
  short: TrendingDown, brush: Brush, rect: Square, text: Type, stamp: Smile, measure: Ruler, zoom: ZoomIn,
  info: Info, angle: DraftingCompass, arrow: ArrowUpRight, cross: Plus, pitchfork: GitFork, fibfan: Fan, fibtime: Timer, gannfan: Radius, circle: Circle, ellipse: Circle,
  triangle: Triangle, polyline: PencilLine, highlighter: Highlighter, pricerange: MoveVertical, daterange: MoveHorizontal, range: Expand, callout: MessageSquare, pricelabel: Tag,
};

const PHONE = 768;
const MENU_WIDTH = 232;
const ROW_HEIGHT = 36;

interface Props {
  tool: DrawingTool;
  count: number;
  replay: boolean;
  /** The symbol the Symbols tool places. */
  stamp: string;
  hidden: boolean;
  magnet: boolean;
  locked: boolean;
  /** Stay in drawing mode: the tool stays picked after a drawing is placed. */
  keep: boolean;
  canUndo: boolean;
  canRedo: boolean;
  onMagnet: () => void;
  onLocked: () => void;
  onKeep: () => void;
  onUndo: () => void;
  onRedo: () => void;
  onTool: (tool: DrawingTool) => void;
  onStamp: (stamp: string) => void;
  onHidden: () => void;
  onClear: () => void;
}

/** The drawing rail: pick a tool, then click or drag on the chart. A group with several tools opens a menu. */
export function DrawingToolbar({ tool, count, replay, stamp, hidden, magnet, locked, keep, canUndo, canRedo, onTool, onStamp, onHidden, onMagnet, onLocked, onKeep, onUndo, onRedo, onClear }: Props) {
  const [open, setOpen] = useState<{ id: string; top: number; left: number } | null>(null);
  /** The tool last used in each group: the one its button shows. */
  const [last, setLast] = useState<Record<string, DrawingTool>>({});
  const root = useRef<HTMLDivElement>(null);
  const close = useCallback(() => setOpen(null), []);
  useDismiss(root, open !== null, close);

  function openMenu(id: string, rows: number, button: HTMLElement) {
    if (open?.id === id) return close();
    const at = button.getBoundingClientRect();
    const height = rows * ROW_HEIGHT + 12;
    const below = window.innerWidth < PHONE;
    const top = below ? at.bottom + 4 : Math.max(8, Math.min(at.top, window.innerHeight - height - 8));
    const left = below ? Math.max(8, Math.min(at.left, window.innerWidth - MENU_WIDTH - 8)) : at.right + 8;
    setOpen({ id, top, left });
  }

  function pick(group: string, next: DrawingTool) {
    setLast((l) => ({ ...l, [group]: next }));
    close();
    onTool(next);
  }

  return (
    <div className="drawing-toolbar" role="toolbar" aria-label="Drawing tools" ref={root}>
      {TOOL_GROUPS.map((group) => {
        const current = group.tools.includes(tool) ? tool : last[group.id] ?? group.tools[0];
        const Icon = ICONS[current];
        const many = group.tools.length > 1 || group.id === "stamps";
        const label = many ? group.label : TOOL_INFO[current].label;
        const pressed = group.tools.includes(tool);
        const expanded = open?.id === group.id;
        return (
          <span key={group.id} className="drawing-group">
            <Button aria-label={label} title={many ? `${group.label} (${TOOL_INFO[current].label})` : `${label}: ${TOOL_INFO[current].hint}`}
              aria-pressed={pressed} aria-haspopup={many ? "menu" : undefined} aria-expanded={many ? expanded : undefined}
              variant={pressed ? "primary" : "secondary"}
              onClick={(event) => (many ? openMenu(group.id, group.id === "stamps" ? 2 : group.tools.length, event.currentTarget) : pick(group.id, current))}>
              <Icon size={18} aria-hidden="true" />
            </Button>
            {expanded && (
              <div className={`drawing-menu${group.id === "stamps" ? " drawing-stamps" : ""}`} role="menu" aria-label={group.label} style={{ top: open.top, left: open.left }}>
                {group.id === "stamps"
                  ? STAMPS.map((symbol) => (
                    <button key={symbol} type="button" role="menuitemradio" aria-checked={symbol === stamp} aria-label={`Symbol ${symbol}`}
                      onClick={() => { onStamp(symbol); pick(group.id, "stamp"); }}>{symbol}</button>
                  ))
                  : group.tools.map((id) => {
                    const Row = ICONS[id];
                    return (
                      <button key={id} type="button" role="menuitemradio" aria-checked={id === tool} title={TOOL_INFO[id].hint} onClick={() => pick(group.id, id)}>
                        <Row size={16} aria-hidden="true" /> {TOOL_INFO[id].label}
                      </button>
                    );
                  })}
              </div>
            )}
          </span>
        );
      })}
      <span className="drawing-separator" aria-hidden="true" />
      <Button aria-label="Magnet" title="Magnet: new points stick to a candle's open, high, low or close" aria-pressed={magnet} variant={magnet ? "primary" : "secondary"} onClick={onMagnet}>
        <Magnet size={18} aria-hidden="true" />
      </Button>
      <Button aria-label="Stay in drawing mode" title="Stay in drawing mode: the tool stays picked after each drawing. Press Escape to stop." aria-pressed={keep} variant={keep ? "primary" : "secondary"} onClick={onKeep}>
        <Pin size={18} aria-hidden="true" />
      </Button>
      <Button aria-label="Lock drawings" title={locked ? "Unlock drawings" : "Lock drawings so they cannot be moved"} aria-pressed={locked} variant={locked ? "primary" : "secondary"} onClick={onLocked}>
        {locked ? <Lock size={18} aria-hidden="true" /> : <LockOpen size={18} aria-hidden="true" />}
      </Button>
      <Button aria-label="Hide drawings" title={hidden ? "Show drawings" : "Hide drawings"} aria-pressed={hidden} onClick={onHidden}>
        {hidden ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
      </Button>
      <span className="drawing-separator" aria-hidden="true" />
      <Button aria-label="Undo" title="Undo the last drawing change (Ctrl+Z)" disabled={!canUndo} onClick={onUndo}>
        <Undo2 size={18} aria-hidden="true" />
      </Button>
      <Button aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!canRedo} onClick={onRedo}>
        <Redo2 size={18} aria-hidden="true" />
      </Button>
      <Button aria-label="Remove all drawings" title="Remove all drawings on this chart" disabled={count === 0}
        onClick={() => { if (window.confirm(`Remove all ${count} drawing${count === 1 ? "" : "s"} on this chart?`)) onClear(); }}>
        <BrushCleaning size={18} aria-hidden="true" />
      </Button>
      <span className="drawing-hint ui-field-hint" role="status">
        {TOOL_INFO[tool].hint} {count > 0 ? `${count} drawing${count === 1 ? "" : "s"}${hidden ? ", hidden" : ""}.` : ""}{replay ? " In replay, drawings stop at the cursor." : ""}
      </span>
    </div>
  );
}
