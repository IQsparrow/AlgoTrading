import { useState } from "react";
import type { RiskProfileUpdate } from "../api/paper";
import type { PaperAccountView } from "../api/types";
import { riskAmountInput, validateRiskLimits } from "../lib/paper";
import { FormField } from "./ui/FormField";
import { Button } from "./ui/Button";
import { Banner } from "./ui/Banner";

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
  const [maxNotional, setMaxNotional] = useState(riskAmountInput(profile.max_notional));
  const [maxOpenPositions, setMaxOpenPositions] = useState(String(profile.max_open_positions));
  const [maxTradeLoss, setMaxTradeLoss] = useState(riskAmountInput(profile.max_trade_loss ?? ""));
  const [maxDailyLoss, setMaxDailyLoss] = useState(riskAmountInput(profile.max_daily_loss ?? ""));
  const [error, setError] = useState("");

  const submit = () => {
    const checked = validateRiskLimits({ maxOrderQty, maxNotional, maxOpenPositions, maxTradeLoss, maxDailyLoss });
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
      <div className="deployment-form-grid">
        <FormField label="Max order qty" value={maxOrderQty} onValueChange={setMaxOrderQty} disabled={busy} />
        <FormField label="Max notional" value={maxNotional} onValueChange={setMaxNotional} disabled={busy} />
        <FormField label="Max open positions" value={maxOpenPositions} onValueChange={setMaxOpenPositions} disabled={busy} />
        <FormField label="Max loss per trade (at the stop)" value={maxTradeLoss} onValueChange={setMaxTradeLoss}
          hint="0 = no limit. Leave blank to keep the current limit." disabled={busy} />
        <FormField label="Max daily loss" value={maxDailyLoss} onValueChange={setMaxDailyLoss}
          hint="Leave blank to keep the current limit." disabled={busy} />
      </div>
      <Button onClick={submit} busy={busy}>Save risk limits</Button>
      {error && <Banner tone="danger" text={error} />}
      <p className="muted small">
        Futures entries are bounded by margin and free cash (D66); the notional cap applies to
        equity orders. Daily and per-trade loss limits are enforced by the risk engine.
      </p>
    </div>
  );
}
