import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import {
  getMt5Orders, getMt5Positions, getMt5Risk, listMt5OrdersLog, putMt5Risk,
  type Mt5Order, type Mt5OrderRecord, type Mt5OrderStatus, type Mt5Position, type Mt5Risk, type Mt5RiskChange,
} from "../../api/mt5";

/** How often open positions and pending orders are read while a panel that shows them is on screen. */
export const LIVE_POLL_MS = 2000;
/** While an order is on its way, status and positions are read every second. */
export const FAST_POLL_MS = 1000;
export const IN_FLIGHT: Mt5OrderStatus[] = ["queued", "sent", "unknown"];

export interface Live {
  positions: Mt5Position[] | null;
  orders: Mt5Order[] | null;
  error: string;
  reload: () => Promise<void>;
}

export function useEvery(run: () => void, ms: number, enabled: boolean): void {
  // The callback is kept in a ref: a timer that restarted on every render would never fire on a screen
  // that renders more often than once per interval.
  const latest = useRef(run);
  latest.current = run;
  useEffect(() => {
    if (!enabled) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") latest.current();
    }, ms);
    return () => window.clearInterval(timer);
  }, [ms, enabled]);
}

/** The terminal's open positions and pending orders, following the bridge's check-ins. */
export function useMt5Live(id: string, enabled = true, intervalMs = LIVE_POLL_MS): Live {
  const [positions, setPositions] = useState<Mt5Position[] | null>(null);
  const [orders, setOrders] = useState<Mt5Order[] | null>(null);
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  const reload = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const [p, o] = await Promise.all([getMt5Positions(id), getMt5Orders(id)]);
      setPositions(p.items);
      setOrders(o.items);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, [id]);

  useEffect(() => {
    if (!enabled) return;
    setPositions(null);
    setOrders(null);
    void reload();
  }, [reload, enabled]);
  useEvery(() => void reload(), intervalMs, enabled);
  return { positions, orders, error, reload };
}

export interface OrdersLog {
  items: Mt5OrderRecord[] | null;
  total: number;
  error: string;
  reload: () => Promise<void>;
  /** An order is queued, sent or unknown: status is worth reading every second. */
  busy: boolean;
}

/** The app's own orders, newest first. Read every second while visible, so a status changes without a reload. */
export function useMt5OrdersLog(id: string, enabled = true, status?: Mt5OrderStatus, limit = 50): OrdersLog {
  const [items, setItems] = useState<Mt5OrderRecord[] | null>(null);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState("");
  const inFlight = useRef(false);

  const reload = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      const page = await listMt5OrdersLog(id, { status, limit });
      setItems(page.items);
      setTotal(page.total);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, [id, status, limit]);

  useEffect(() => {
    if (!enabled) return;
    setItems(null);
    void reload();
  }, [reload, enabled]);
  useEvery(() => void reload(), FAST_POLL_MS, enabled);
  return { items, total, error, reload, busy: (items ?? []).some((o) => IN_FLIGHT.includes(o.status)) };
}

/** The risk settings of one connection. */
export function useMt5Risk(id: string): { risk: Mt5Risk | null; error: string; save: (change: Mt5RiskChange) => Promise<Mt5Risk | null>; reload: () => Promise<void> } {
  const [risk, setRisk] = useState<Mt5Risk | null>(null);
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    try {
      setRisk(await getMt5Risk(id));
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [id]);

  useEffect(() => {
    setRisk(null);
    if (id !== "") void reload();
  }, [reload, id]);

  const save = useCallback(async (change: Mt5RiskChange) => {
    try {
      const next = await putMt5Risk(id, change);
      setRisk(next);
      setError("");
      return next;
    } catch (err) {
      setError(errorMessage(err));
      return null;
    }
  }, [id]);

  return { risk, error, save, reload };
}
