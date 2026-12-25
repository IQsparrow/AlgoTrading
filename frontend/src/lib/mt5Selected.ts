import { useCallback, useEffect, useState } from "react";
import { lastConnectionKey } from "./mt5Chart";

/**
 * The one MT5 connection the user is looking at. The header (and its kill switch) and every Forex screen
 * read and set it here, so they can never show two different accounts. It is remembered per user; a change
 * reaches the other screens of this tab at once, and another tab only when it next opens a screen, so an
 * account never changes under an open form.
 */
const listeners = new Set<(userId: string, connectionId: string) => void>();

const read = (userId: string): string => (userId === "" ? "" : window.localStorage.getItem(lastConnectionKey(userId)) ?? "");

export function useSelectedConnection(userId: string | null | undefined): [string, (connectionId: string) => void] {
  const user = userId ?? "";
  const [picked, setPicked] = useState(() => ({ user, id: read(user) }));
  const current = picked.user === user ? picked.id : read(user); // the user is known only after the first render

  useEffect(() => {
    const listen = (who: string, id: string) => { if (who === user) setPicked({ user, id }); };
    listeners.add(listen);
    return () => { listeners.delete(listen); };
  }, [user]);

  const select = useCallback((id: string) => {
    if (user !== "") window.localStorage.setItem(lastConnectionKey(user), id);
    setPicked({ user, id });
    listeners.forEach((listen) => listen(user, id));
  }, [user]);

  return [current, select];
}
