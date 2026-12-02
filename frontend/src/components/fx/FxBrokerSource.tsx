import type { Mt5Connection } from "../../api/mt5";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { SelectField } from "../ui/SelectField";
import type { FxSource } from "./useBrokerSource";

interface Props {
  connections: Mt5Connection[];
  source: FxSource;
  onSource: (source: FxSource) => void;
  connectionId: string;
  onConnection: (id: string) => void;
}

/** Broker symbols come first when a connection exists; the built-in pairs are labelled as an offline sample. */
export function SourceSwitch({ connections, source, onSource, connectionId, onConnection }: Props) {
  const current = connections.find((c) => c.id === connectionId) ?? null;
  return (
    <div className="fx-source" role="group" aria-label="Symbol source">
      <div className="chip-row">
        <button type="button" className={`chip${source === "broker" ? " active" : ""}`} aria-pressed={source === "broker"} onClick={() => onSource("broker")}>Broker symbols (MT5)</button>
        <button type="button" className={`chip${source === "sample" ? " active" : ""}`} aria-pressed={source === "sample"} onClick={() => onSource("sample")}>Offline sample (7 built-in pairs)</button>
      </div>
      {source === "broker" && connections.length > 1 && (
        <SelectField label="Connection" value={connectionId} onValueChange={onConnection} options={connections.map((c) => ({ value: c.id, label: c.label }))} />
      )}
      {source === "broker" && current && (
        <p className="ui-field-hint">
          {current.label} · {current.state === "online" ? "online" : "offline"} {current.is_demo ? <Badge variant="paper">DEMO</Badge> : <Badge variant="review">NOT DEMO</Badge>}
        </p>
      )}
      {source === "sample" && <Banner tone="info" text="Offline sample: the seven built-in pairs use synthetic prices made for testing. They are not your broker's symbols." />}
    </div>
  );
}
