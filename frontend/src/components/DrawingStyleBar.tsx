import { Copy, Trash2 } from "lucide-react";
import { DRAWING_COLORS, DRAWING_DASHES, DRAWING_WIDTHS, type DrawingStyle } from "../lib/drawingsStore";
import { COLOR_TEXT, DASH_TEXT } from "../lib/drawingTools";
import { Button } from "./ui/Button";

interface Props {
  /** What the selected drawing is, for example "Trend line". */
  name: string;
  style: DrawingStyle | undefined;
  onStyle: (style: DrawingStyle) => void;
  onDuplicate: () => void;
  onDelete: () => void;
}

const after = <T,>(list: readonly T[], current: T): T => list[(list.indexOf(current) + 1) % list.length] as T;

/** The bar over the chart while one drawing is selected: its colour, line width and line style, a copy and delete. */
export function DrawingStyleBar({ name, style, onStyle, onDuplicate, onDelete }: Props) {
  const color = style?.color;
  const width = style?.width ?? 2;
  const dash = style?.dash ?? "solid";
  return (
    <div className="drawing-stylebar" role="toolbar" aria-label={`${name} style`}>
      <span className="drawing-swatches" role="group" aria-label="Colour">
        {DRAWING_COLORS.map((c) => (
          <Button key={c} className="drawing-swatch-button" aria-label={`${COLOR_TEXT[c]} colour`} title={COLOR_TEXT[c]} aria-pressed={color === c} onClick={() => onStyle({ ...style, color: c })}>
            <span className={`drawing-swatch drawing-swatch-${c}`} aria-hidden="true" />
          </Button>
        ))}
      </span>
      <Button aria-label={`Line width ${width}, change`} title="Line width" onClick={() => onStyle({ ...style, width: after(DRAWING_WIDTHS, width) })}>
        <span className="num">{width}px</span>
      </Button>
      <Button aria-label={`Line style ${DASH_TEXT[dash]}, change`} title="Line style" onClick={() => onStyle({ ...style, dash: after(DRAWING_DASHES, dash) })}>
        {DASH_TEXT[dash]}
      </Button>
      <Button aria-label="Duplicate drawing" title="Duplicate" onClick={onDuplicate}>
        <Copy size={16} aria-hidden="true" />
      </Button>
      <Button aria-label="Delete drawing" title="Delete (Delete key)" variant="danger" onClick={onDelete}>
        <Trash2 size={16} aria-hidden="true" />
      </Button>
    </div>
  );
}
