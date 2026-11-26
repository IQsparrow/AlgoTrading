import { useState } from "react";
import type { RiskProfileUpdate } from "../api/paper";
import type { PaperAccountView } from "../api/types";
import { validateRiskLimits } from "../lib/paper";

type Profile = PaperAccountView["risk_profile"];

/** Edits the limits enforced on paper entries. Remount with a new key after each save. */
export function RiskLimitsForm({
  profile,
  onSave,
  busy,
}: {
  profile: Profile;
  onSave: (body: RiskProfileUpdate) => void;
  busy: boolean;
}) {
  const [maxOrderQty, setMaxOrderQty] = useState(String(profile.max_order_qty));
  const [maxNotional, setMaxNotional] = useState(Number(profile.max_notional).toFixed(2));
  const [maxOpenPositions, setMaxOpenPositions] = useState(String(profile.max_open_positions));
  const [error, setError] = useState("");

  const submit = () => {
    const checked = validateRiskLimits({ maxOrderQty, maxNotional, maxOpenPositions });
    if (!checked.ok) {
      setError(checked.error);
      return;
    }
    setError("");
    onSave({ expected_version: profile.version, ...checked.value });
  };

  return (
    <div className="risk-limits">
      <h3>Risk limits</h3>
      <div className="studio-row">
        <label>
          Max order qty
          <input
            aria-label="Max order qty"
            value={maxOrderQty}
            onChange={(e) => setMaxOrderQty(e.target.value)}
          />
        </label>
        <label>
          Max notional
          <input
            aria-label="Max notional"
            value={maxNotional}
            onChange={(e) => setMaxNotional(e.target.value)}
          />
        </label>
        <label>
          Max open positions
          <input
            aria-label="Max open positions"
            value={maxOpenPositions}
            onChange={(e) => setMaxOpenPositions(e.target.value)}
          />
        </label>
        <button type="button" onClick={submit} disabled={busy}>
          Save risk limits
        </button>
      </div>
      {error && <p className="muted small" role="alert">{error}</p>}
      <p className="muted small">
        Futures entries are bounded by margin and free cash (D66); the notional cap applies to
        equity orders. Daily and per-trade loss limits are not enforced in M6 (D49).
      </p>
    </div>
  );
}
