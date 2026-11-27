import type { FxPair } from "../../api/fx";
import { FX_NOTICE, pairLabel } from "../../lib/fx";
import { Badge } from "../ui/Badge";
import { SelectField } from "../ui/SelectField";

/** Title, the GLOBAL-SIM badge and the simulation notice, shown on every Forex screen. */
export function FxHeader({ title, text }: { title: string; text: string }) {
  return (
    <div className="deployment-page-head">
      <div>
        <h2>{title} <Badge variant="synthetic">GLOBAL-SIM</Badge></h2>
        <p className="ui-field-hint">{text} {FX_NOTICE}</p>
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
