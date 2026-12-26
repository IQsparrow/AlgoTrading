import { useCallback, useEffect, useRef, useState } from "react";
import type { ChartKeyAction } from "../lib/chartKeys";
import { announceDrawingsSaved, loadDrawings, onDrawingsSaved, saveDrawings, type Drawing, type DrawingTool } from "../lib/drawingsStore";

const NONE: Drawing[] = [];
const MAX_UNDO = 50;
/** Tools that act on the view and never stay picked. */
const ONE_SHOT: readonly DrawingTool[] = ["select", "zoom", "measure"];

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
  /** Stay in drawing mode: the tool stays picked after a drawing is placed. */
  const [keep, setKeep] = useState(false);
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
  const changeDrawingsRef = useRef<(next: Drawing[]) => void>(() => undefined);
  /** Lists before each change (undo) and lists that were undone (redo), newest last. */
  const history = useRef<{ past: Drawing[][]; future: Drawing[][] }>({ past: [], future: [] });
  const [steps, setSteps] = useState({ undo: 0, redo: 0 });
  const current = useRef(drawings);
  current.current = drawings;
  const state = useRef({ keep, tool });
  state.current = { keep, tool };
  const syncSteps = useCallback(() => setSteps({ undo: history.current.past.length, redo: history.current.future.length }), []);
  const forget = useCallback(() => {
    history.current = { past: [], future: [] };
    setSteps({ undo: 0, redo: 0 });
  }, []);

  useEffect(() => {
    setDrawings(storageKey ? loadDrawings(window.localStorage, storageKey) : []);
    setSelectedDrawingId(null);
    setToolState("select");
    setHidden(false);
    forget();
  }, [storageKey, forget]);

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

  /** The chart asks for the pointer back after a drawing is placed; while "stay in drawing mode" is on, the tool stays. */
  const toolDone = useCallback((next: DrawingTool) => {
    if (next === "select" && state.current.keep && !ONE_SHOT.includes(state.current.tool)) return;
    setTool(next);
  }, [setTool]);

  const toggleMagnet = useCallback(() => setMagnet((m) => !m), []);
  const toggleKeep = useCallback(() => setKeep((k) => !k), []);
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
      if (key !== storageKey || from === origin.current) return;
      setDrawings(loadDrawings(window.localStorage, key));
      forget(); // the other chart's change is not this chart's to undo
    });
  }, [storageKey, forget]);

  const store = useCallback((next: Drawing[]) => {
    setDrawings(next);
    if (storageKey) {
      saveDrawings(window.localStorage, storageKey, next);
      announceDrawingsSaved(storageKey, origin.current);
    }
  }, [storageKey]);

  const changeDrawings = useCallback((next: Drawing[]) => {
    history.current = { past: [...history.current.past.slice(-(MAX_UNDO - 1)), current.current], future: [] };
    syncSteps();
    store(next);
  }, [store, syncSteps]);

  const undo = useCallback(() => {
    const before = history.current.past.pop();
    if (!before) return false;
    history.current.future.push(current.current);
    syncSteps();
    setSelectedDrawingId(null);
    store(before);
    return true;
  }, [store, syncSteps]);

  const redo = useCallback(() => {
    const again = history.current.future.pop();
    if (!again) return false;
    history.current.past.push(current.current);
    syncSteps();
    setSelectedDrawingId(null);
    store(again);
    return true;
  }, [store, syncSteps]);

  changeDrawingsRef.current = changeDrawings;

  const deleteSelected = useCallback(() => {
    if (selectedDrawingId === null) return;
    changeDrawings(drawings.filter((d) => d.id !== selectedDrawingId));
    setSelectedDrawingId(null);
  }, [changeDrawings, drawings, selectedDrawingId]);

  /** Delete removes the selection, Escape drops the tool, undo and redo step through the changes. Called by the chart while it has focus. */
  const handleKey = useCallback((action: ChartKeyAction): boolean => {
    if (!active) return false;
    if (action === "undo") return undo();
    if (action === "redo") return redo();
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
  }, [active, deleteSelected, redo, selectedDrawingId, setTool, tool, undo]);

  /** Everything the drawing rail needs, so a chart passes it on in one piece. */
  const toolbar = {
    tool, count: drawings.length, stamp, hidden, magnet, locked, keep, canUndo: steps.undo > 0, canRedo: steps.redo > 0,
    onTool: setTool, onStamp: setStamp, onHidden: toggleHidden, onMagnet: toggleMagnet, onLocked: toggleLocked, onKeep: toggleKeep, onUndo: undo, onRedo: redo, onClear: clearAll,
  };

  return {
    drawings, visibleDrawings: hidden ? NONE : drawings, tool, setTool, toolDone, stamp, setStamp, hidden, toggleHidden, magnet, toggleMagnet, locked, toggleLocked, selectedDrawingId, setSelectedDrawingId,
    changeDrawings, deleteSelected, clearAll, handleKey, undo, redo, toolbar,
  };
}
