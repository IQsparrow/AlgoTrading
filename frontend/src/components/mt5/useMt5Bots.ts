import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import {
  getMt5Deployment, getMt5DeploymentResults, listMt5Approvals, listMt5Decisions, listMt5DeploymentOrders, listMt5Deployments, listMt5Signals,
  type Mt5Approval, type Mt5BotResults, type Mt5BotSignal, type Mt5Decision, type Mt5Deployment, type Mt5DeploymentDetail, type Mt5OrderRecord,
} from "../../api/mt5";
import { useEvery } from "./useMt5Orders";

/** Bots and their decisions change with each closed bar; two seconds is quick enough and cheap. */
export const BOT_POLL_MS = 2000;
/** An approval has 60 seconds: while one waits it is read every second; otherwise every 3 seconds. */
export const APPROVAL_POLL_MS = 1000;
export const APPROVAL_IDLE_POLL_MS = 3000;

export interface Deployments {
  items: Mt5Deployment[] | null;
  botsEnabled: boolean;
  error: string;
  reload: () => Promise<void>;
}

/** The bots of one connection, read while the screen is visible. */
export function useMt5Deployments(connectionId: string, enabled = true): Deployments {
  const [loaded, setLoaded] = useState<{ id: string; items: Mt5Deployment[]; botsEnabled: boolean } | null>(null);
  const [failure, setFailure] = useState<{ id: string; text: string } | null>(null);
  // The connection being read right now; an answer for any other connection is dropped, and a read of a
  // different connection is never skipped because one for the old connection is still waiting.
  const reading = useRef("");
  const current = useRef(connectionId);
  current.current = connectionId;

  const reload = useCallback(async () => {
    if (connectionId === "" || reading.current === connectionId) return;
    reading.current = connectionId;
    try {
      const got = await listMt5Deployments(connectionId);
      if (current.current === connectionId) {
        setLoaded({ id: connectionId, items: got.items, botsEnabled: got.bots_enabled });
        setFailure(null);
      }
    } catch (err) {
      if (current.current === connectionId) setFailure({ id: connectionId, text: errorMessage(err) });
    } finally {
      if (reading.current === connectionId) reading.current = "";
    }
  }, [connectionId]);

  useEffect(() => {
    if (!enabled) return;
    void reload();
  }, [reload, enabled]);
  useEvery(() => void reload(), BOT_POLL_MS, enabled && connectionId !== "");
  const mine = loaded !== null && loaded.id === connectionId ? loaded : null;
  return { items: mine?.items ?? null, botsEnabled: mine?.botsEnabled ?? false, error: failure !== null && failure.id === connectionId ? failure.text : "", reload };
}
export interface BotPage {
  detail: Mt5DeploymentDetail | null;
  decisions: Mt5Decision[] | null;
  decisionsTotal: number;
  orders: Mt5OrderRecord[] | null;
  results: Mt5BotResults | null;
  error: string;
  reload: () => Promise<void>;
}

/** One bot with its decisions, orders and results, read together so the page never shows a mixed state. */
export function useMt5BotPage(connectionId: string, deploymentId: string, decisionLimit = 50): BotPage {
  const [state, setState] = useState<Omit<BotPage, "reload" | "error">>({ detail: null, decisions: null, decisionsTotal: 0, orders: null, results: null });
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  const reload = useCallback(async () => {
    if (connectionId === "" || deploymentId === "" || inFlight.current) return;
    inFlight.current = true;
    try {
      const [detail, decisions, orders, results] = await Promise.all([
        getMt5Deployment(connectionId, deploymentId),
        listMt5Decisions(connectionId, deploymentId, { limit: decisionLimit }),
        listMt5DeploymentOrders(connectionId, deploymentId, { limit: 50 }),
        getMt5DeploymentResults(connectionId, deploymentId),
      ]);
      setState({ detail, decisions: decisions.items, decisionsTotal: decisions.total, orders: orders.items, results });
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, [connectionId, deploymentId, decisionLimit]);

  useEffect(() => {
    setState({ detail: null, decisions: null, decisionsTotal: 0, orders: null, results: null });
    void reload();
  }, [reload]);
  useEvery(() => void reload(), BOT_POLL_MS, connectionId !== "" && deploymentId !== "");
  return { ...state, error, reload };
}

/** Orders waiting for the owner, on every connection. Read while the app is visible. */
export function useMt5Approvals(enabled: boolean): { items: Mt5Approval[]; error: string; loaded: boolean; reload: () => Promise<void> } {
  const [items, setItems] = useState<Mt5Approval[]>([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const inFlight = useRef(false);

  const reload = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      setItems((await listMt5Approvals()).items);
      setError("");
      setLoaded(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    if (enabled) void reload();
  }, [reload, enabled]);
  useEvery(() => void reload(), items.length > 0 ? APPROVAL_POLL_MS : APPROVAL_IDLE_POLL_MS, enabled);
  return { items, error, loaded, reload };
}

/** The outside signals one bot received, newest first. Read only while the Signals tab is open. */
export function useMt5BotSignals(connectionId: string, deploymentId: string, active: boolean): { items: Mt5BotSignal[] | null; enabled: boolean; error: string } {
  const [items, setItems] = useState<Mt5BotSignal[] | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  const reload = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const body = await listMt5Signals(connectionId, deploymentId);
      setItems(body.items);
      setEnabled(body.enabled);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, [connectionId, deploymentId]);

  useEffect(() => {
    if (active) void reload();
  }, [reload, active]);
  useEvery(() => void reload(), BOT_POLL_MS, active);
  return { items, enabled, error };
}
