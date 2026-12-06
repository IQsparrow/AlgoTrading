import type { FxPair } from "../../api/fx";
import { FX_NOTICE, pairLabel } from "../../lib/fx";
import { Badge } from "../ui/Badge";
import { SelectField } from "../ui/SelectField";

/** Title, the GLOBAL-SIM badge and the simulation notice, shown on every Forex screen. A screen showing real broker data says so with `simulated={false}` and gets neither. */
export function FxHeader({ title, text, simulated = true }: { title: string; text: string; simulated?: boolean }) {
  return (
    <div className="deployment-page-head">
      <div>
        <h2>{title} {simulated && <Badge variant="synthetic">GLOBAL-SIM</Badge>}</h2>
        <p className="ui-field-hint">{simulated ? `${text} ${FX_NOTICE}` : text}</p>
      </div>
    </div>
  );
}

export function PairSelect({ pairs, value, onChange, error }: { pairs: FxPair[]; value: string; onChange: (id: string) => void; error?: string }) {
  return (
    <SelectField label="Pair" value={value} onValueChange={onChange} error={error}
      options={pairs.map((p) => ({ value: p.instrument_id, label: pairLabel(p) }))} />
  );
}
