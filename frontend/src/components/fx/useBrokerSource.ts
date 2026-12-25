import { useEffect, useState } from "react";
import { listMt5Connections, type Mt5Connection } from "../../api/mt5";
import { errorText } from "../../lib/connections";
import { useSelectedConnection } from "../../lib/mt5Selected";

export type FxSource = "broker" | "sample";

export interface BrokerConnections {
  connections: Mt5Connection[] | null;
  error: string;
}

/** The user's MT5 connections. Null while loading; an empty list means the built-in pairs are all there is. */
export function useBrokerConnections(): BrokerConnections {
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    listMt5Connections()
      .then((body) => active && setConnections(body.items))
      .catch((err) => {
        if (!active) return;
        // The built-in pairs still work when the connections cannot be read.
        setConnections([]);
        setError(errorText(err));
      });
    return () => {
      active = false;
    };
  }, []);
  return { connections, error };
}

/** The source choice and the connection it applies to, shared by the Forex screens. */
export function useFxSource(connections: Mt5Connection[] | null, userId?: string | null): {
  source: FxSource;
  setSource: (s: FxSource) => void;
  connectionId: string;
  setConnectionId: (id: string) => void;
} {
  const [source, setSource] = useState<FxSource>("broker");
  const [picked, setPicked] = useSelectedConnection(userId);
  const first = connections?.[0]?.id ?? "";
  const connectionId = connections?.some((c) => c.id === picked) ? picked : first;
  return { source: connections !== null && connections.length > 0 ? source : "sample", setSource, connectionId, setConnectionId: setPicked };
}
