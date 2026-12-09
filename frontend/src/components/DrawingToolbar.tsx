import { Minus, MousePointer2, SeparatorVertical, Square, Trash2, TrendingUp } from "lucide-react";
import type { DrawingTool } from "../lib/drawingsStore";
import { Button } from "./ui/Button";

const TOOLS: { id: DrawingTool; label: string; icon: typeof Minus }[] = [
  { id: "select", label: "Select and move", icon: MousePointer2 },
  { id: "hline", label: "Horizontal price line", icon: Minus },
  { id: "trend", label: "Trend line", icon: TrendingUp },
  { id: "vline", label: "Vertical time line", icon: SeparatorVertical },
  { id: "rect", label: "Rectangle", icon: Square },
];

const TOOL_HINT: Record<DrawingTool, string> = {
  select: "Click a drawing to select it; drag to move it.",
  hline: "Click the chart to place a horizontal price line.",
  trend: "Drag on the chart from the first point to the second.",
  vline: "Click the chart to place a vertical time line.",
  rect: "Drag on the chart across the corners of the rectangle.",
};

interface Props {
  tool: DrawingTool;
  hasSelection: boolean;
  count: number;
  replay: boolean;
  onTool: (tool: DrawingTool) => void;
  onDelete: () => void;
}

/** Drawing tools: pick one, then click or drag on the chart. */
export function DrawingToolbar({ tool, hasSelection, count, replay, onTool, onDelete }: Props) {
  return (
    <div className="drawing-toolbar" role="toolbar" aria-label="Drawing tools">
      {TOOLS.map(({ id, label, icon: Icon }) => (
        <Button key={id} aria-label={label} title={`${label}: ${TOOL_HINT[id]}`} aria-pressed={tool === id} variant={tool === id ? "primary" : "secondary"} onClick={() => onTool(id)}>
          <Icon size={18} aria-hidden="true" />
        </Button>
      ))}
      <Button aria-label="Delete selected drawing" title="Delete selected drawing (Delete key)" disabled={!hasSelection} onClick={onDelete}>
        <Trash2 size={18} aria-hidden="true" />
      </Button>
      <span className="drawing-hint ui-field-hint" role="status">
        {TOOL_HINT[tool]} {count > 0 ? `${count} drawing${count === 1 ? "" : "s"}.` : ""}{replay ? " In replay, drawings stop at the cursor." : ""}
      </span>
    </div>
  );
}
