import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import { listMt5Decisions, type Mt5Decision } from "../../api/mt5";
import { DataTable } from "../ui/DataTable";
import { SelectField } from "../ui/SelectField";
import { decisionColumns } from "./decisionColumns";
import { BOT_POLL_MS, useMt5Deployments } from "./useMt5Bots";
import { useEvery } from "./useMt5Orders";

const DECISIONS = 50;

/**
 * The chart dock's Bot decisions tab: one bot of this connection (those on the chart's symbol first) and its
 * newest decisions, one per closed bar, read while the tab is open. Read only.
 */
export function Mt5BotDecisionsDock({ connectionId, symbol }: { connectionId: string; symbol: string }) {
  const bots = useMt5Deployments(connectionId);
  const [botId, setBotId] = useState("");
  const [rows, setRows] = useState<Mt5Decision[] | null>(null);
  const [error, setError] = useState("");
  const items = [...(bots.items ?? [])].sort((a, b) => Number(b.symbol === symbol) - Number(a.symbol === symbol));
  const chosen = items.find((b) => b.id === botId) ?? items[0] ?? null;
  const chosenId = chosen?.id ?? "";

  const read = useCallback(async () => {
    if (chosenId === "") return;
    try {
      setRows((await listMt5Decisions(connectionId, chosenId, { limit: DECISIONS })).items);
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [connectionId, chosenId]);

  useEffect(() => {
    setRows(null);
    void read();
  }, [read]);
  useEvery(() => void read(), BOT_POLL_MS, chosenId !== "");

  if (bots.error !== "") return <p className="ui-field-error" role="alert">{bots.error}</p>;
  if (bots.items === null) return <p className="ui-field-hint" role="status">Reading the bots...</p>;
  if (items.length === 0) return <p className="ui-field-hint">No bot on this connection. Bots are set up under Automation.</p>;
  return (
    <div className="cw-dock-panel">
      <div className="cw-dock-tools">
        <SelectField label="Bot" value={chosenId} onValueChange={setBotId}
          options={items.map((b) => ({ value: b.id, label: `${b.label} · ${b.symbol} ${b.timeframe} · ${b.status}` }))} />
      </div>
      <DataTable label="Decisions, one for each closed bar" columns={decisionColumns} rows={rows ?? []} rowKey={(r) => r.id}
        loading={rows === null && error === ""} error={error} onRetry={() => void read()} emptyMessage="No decision yet." />
    </div>
  );
}
