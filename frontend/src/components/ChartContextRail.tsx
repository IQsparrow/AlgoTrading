import { useState } from "react";
import type { StrategySignal } from "../api/types";
import { formatIstTime, formatIstDate } from "../lib/format";
import { Tabs } from "./ui/Tabs";
import { EmptyState } from "./ui/EmptyState";
import { DataTable } from "./ui/DataTable";

export function ChartContextRail({ signals, strategyLabel }: { signals: StrategySignal[]; strategyLabel?: string }) {
  const [tab, setTab] = useState("positions");
  return <div className="chart-context-content">
    <Tabs label="Chart context" value={tab} onChange={setTab} items={[
      { id: "positions", label: "Positions" }, { id: "signals", label: "Signals" }, { id: "notes", label: "Notes" },
    ]} />
    <div role="tabpanel">
      {tab === "positions" ? <EmptyState message="No deployment selected for this chart." />
        : tab === "notes" ? <EmptyState message="No notes for this instrument." />
        : <><p className="caption">{strategyLabel ?? "Strategy not selected"}</p>
          <DataTable label="Chart signals" rows={signals} rowKey={(row) => `${row.ts}-${row.type}`} columns={[
            { key: "time", label: "Time IST", render: (row) => <span className="ui-number" title={formatIstDate(row.ts)}>{formatIstTime(row.ts)}</span> },
            { key: "signal", label: "Signal", render: (row) => row.type.split("_").join(" ") },
            { key: "reason", label: "Reason", render: (row) => row.reason },
          ]} emptyMessage={strategyLabel ? "No signals in this visible window." : "Select a strategy to view its signals."} />
        </>}
    </div>
  </div>;
}