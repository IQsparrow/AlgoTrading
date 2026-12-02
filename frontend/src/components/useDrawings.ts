import { useCallback, useEffect, useRef, useState } from "react";
import { announceDrawingsSaved, loadDrawings, onDrawingsSaved, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";

/**
 * Drawings of one chart (docs/16): the list kept in this browser under `storageKey`, the active tool and
 * the selection. Charts showing the same key stay in step. Delete removes the selection, Escape drops
 * the tool; both only act while `active`.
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

  useEffect(() => {
    if (!active) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))) return;
      if ((event.key === "Delete" || event.key === "Backspace") && selectedDrawingId !== null) {
        event.preventDefault();
        deleteSelected();
      } else if (event.key === "Escape") {
        setTool("select");
        setSelectedDrawingId(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, deleteSelected, selectedDrawingId]);

  return { drawings, tool, setTool, selectedDrawingId, setSelectedDrawingId, changeDrawings, deleteSelected };
}
