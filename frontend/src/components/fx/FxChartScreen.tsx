import { useEffect } from "react";
import type { ParsedRoute } from "../../lib/mt5Chart";
import { Mt5ChartWorkspace } from "../mt5/Mt5ChartWorkspace";
import { SourceSwitch } from "./FxBrokerSource";
import { FxHeader } from "./FxHeader";
import { FxSampleChart } from "./FxSampleChart";
import { useBrokerConnections, useFxSource } from "./useBrokerSource";

/**
 * Forex chart: broker symbols when a connection exists, the built-in pairs as an offline sample. Both use
 * the shared chart workspace. Another connection keeps the same chart on screen: only its data changes.
 */
export function FxChartScreen({ role, initial = null, userId = null }: { role: string | null; initial?: ParsedRoute | null; userId?: string | null }) {
  const { connections } = useBrokerConnections();
  const { source, setSource, connectionId, setConnectionId } = useFxSource(connections, userId);
  // A chart opened from an address is that connection's: the header must show the same one.
  const linked = connections?.find((c) => c.id === initial?.connection)?.id;
  useEffect(() => { if (linked !== undefined) setConnectionId(linked); }, [linked, setConnectionId]);
  if (connections === null) return <p className="ui-field-hint" role="status">Loading...</p>;
  if (connections.length === 0) return <FxSampleChart role={role} />;
  // An address that names a connection and a symbol opens that chart as it is.
  if (initial !== null) return <div className="fx-page chart-page"><h2 className="sr-only">Forex chart</h2><Mt5ChartWorkspace route={initial} onBack={() => undefined} embedded /></div>;
  // A chart page gives the chart the room: no page heading block, just the source switch above the workspace.
  return (
    <div className="fx-page chart-page">
      {source === "broker"
        ? <h2 className="sr-only">Forex chart</h2>
        : <FxHeader title="Forex pairs and chart (offline sample)" text="Built-in pairs with synthetic prices, not your broker's." />}
      <SourceSwitch connections={connections} source={source} onSource={setSource} connectionId={connectionId} onConnection={setConnectionId} />
      {source === "broker"
        ? <Mt5ChartWorkspace route={{ connection: connectionId, symbol: "", timeframe: null }} onBack={() => undefined} embedded />
        : <FxSampleChart role={role} headless />}
    </div>
  );
}
