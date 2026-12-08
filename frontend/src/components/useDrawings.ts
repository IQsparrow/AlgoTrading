import { useCallback, useEffect, useRef, useState } from "react";
import type { ChartKeyAction } from "../lib/chartKeys";
import { announceDrawingsSaved, loadDrawings, onDrawingsSaved, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";

/**
 * Drawings of one chart (docs/16): the list kept in this browser under `storageKey`, the active tool and
 * the selection. Charts showing the same key stay in step. Keys reach it only through the focused chart
 * (`handleKey`), and only while `active`.
 */
export function useDrawings(storageKey: string | null, active: boolean) {
  const origin = useRef(`pane${Math.random().toString(36).slice(2, 8)}`);
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [tool, setTool] = useState<DrawingTool>("select");
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);

  useEffect(() => {
    setDrawings(storageKey ? loadDrawings(window.localStorage, storageKey) : []);
    setSelectedDrawingId(null);
    setTool("select");
  }, [storageKey]);

  // Another chart on the same key saved its drawings.
  useEffect(() => {
    if (!storageKey) return;
    return onDrawingsSaved((key, from) => {
      if (key === storageKey && from !== origin.current) setDrawings(loadDrawings(window.localStorage, key));
    });
  }, [storageKey]);

  const changeDrawings = useCallback((next: Drawing[]) => {
    setDrawings(next);
    if (storageKey) {
      saveDrawings(window.localStorage, storageKey, next);
      announceDrawingsSaved(storageKey, origin.current);
    }
  }, [storageKey]);

  const deleteSelected = useCallback(() => {
    if (selectedDrawingId === null) return;
    changeDrawings(drawings.filter((d) => d.id !== selectedDrawingId));
    setSelectedDrawingId(null);
  }, [changeDrawings, drawings, selectedDrawingId]);

  /** Delete removes the selection, Escape drops the tool. Called by the chart while it has focus. */
  const handleKey = useCallback((action: ChartKeyAction): boolean => {
    if (!active) return false;
    if (action === "delete" && selectedDrawingId !== null) {
      deleteSelected();
      return true;
    }
    if (action === "escape" && (tool !== "select" || selectedDrawingId !== null)) {
      setTool("select");
      setSelectedDrawingId(null);
      return true;
    }
    return false;
  }, [active, deleteSelected, selectedDrawingId, tool]);

  return { drawings, tool, setTool, selectedDrawingId, setSelectedDrawingId, changeDrawings, deleteSelected, handleKey };
}
