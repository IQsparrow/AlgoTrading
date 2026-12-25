import { useCallback, useEffect, useRef, useState } from "react";
import type { ChartKeyAction } from "../lib/chartKeys";
import { announceDrawingsSaved, loadDrawings, onDrawingsSaved, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";

const NONE: Drawing[] = [];

/**
 * Drawings of one chart (docs/16): the list kept in this browser under `storageKey`, the active tool and
 * the selection. Charts showing the same key stay in step. Keys reach it only through the focused chart
 * (`handleKey`), and only while `active`.
 */
export function useDrawings(storageKey: string | null, active: boolean) {
  const origin = useRef(`pane${Math.random().toString(36).slice(2, 8)}`);
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [tool, setToolState] = useState<DrawingTool>("select");
  const [stamp, setStamp] = useState("★");
  const [hidden, setHidden] = useState(false);
  const [magnet, setMagnet] = useState(false);
  const [locked, setLocked] = useState(false);
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
  const changeDrawingsRef = useRef<(next: Drawing[]) => void>(() => undefined);

  useEffect(() => {
    setDrawings(storageKey ? loadDrawings(window.localStorage, storageKey) : []);
    setSelectedDrawingId(null);
    setToolState("select");
    setHidden(false);
  }, [storageKey]);

  /** A tool that adds a drawing shows the hidden ones again, so nothing is drawn over what cannot be seen. */
  const setTool = useCallback((next: DrawingTool) => {
    setToolState(next);
    if (next !== "select" && next !== "zoom" && next !== "measure") setHidden(false);
  }, []);

  const toggleHidden = useCallback(() => {
    setHidden((h) => !h);
    setToolState("select");
    setSelectedDrawingId(null);
  }, []);

  const toggleMagnet = useCallback(() => setMagnet((m) => !m), []);
  const toggleLocked = useCallback(() => {
    setLocked((l) => !l);
    setSelectedDrawingId(null);
  }, []);

  const clearAll = useCallback(() => {
    changeDrawingsRef.current([]);
    setSelectedDrawingId(null);
  }, []);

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

  changeDrawingsRef.current = changeDrawings;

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
  }, [active, deleteSelected, selectedDrawingId, setTool, tool]);

  return {
    drawings, visibleDrawings: hidden ? NONE : drawings, tool, setTool, stamp, setStamp, hidden, toggleHidden, magnet, toggleMagnet, locked, toggleLocked, selectedDrawingId, setSelectedDrawingId,
    changeDrawings, deleteSelected, clearAll, handleKey,
  };
}
