import type { Mt5Decision } from "../../api/mt5";
import { OUTCOME_TEXT, rulesHeld, valueRows } from "../../lib/mt5Bots";
import { istUtcTextIso } from "../../lib/mt5Market";
import { Badge } from "../ui/Badge";
import type { TableColumn } from "../ui/DataTable";

const timeCell = (iso: string) => {
  const t = istUtcTextIso(iso);
  return <time dateTime={iso} title={t.utc}>{t.ist}</time>;
};

/** Columns of a bot's decisions table: one row per closed bar, with the values behind the decision. */
export const decisionColumns: TableColumn<Mt5Decision>[] = [
  { key: "bar", label: "Bar (opened)", render: (d) => timeCell(d.bar_time) },
  {
    key: "outcome", label: "Decision", render: (d) => (
      <Badge variant={d.outcome === "enter_long" || d.outcome === "enter_short" || d.outcome === "exit" ? "reviewed" : d.outcome === "error" ? "review" : "status"}>
        {OUTCOME_TEXT[d.outcome]}
      </Badge>
    ),
  },
  { key: "reason", label: "Reason", render: (d) => d.reason },
  {
    key: "values", label: "Values at the bar", render: (d) => (
      <span className="mt5-values">
        {valueRows(d).map((v) => <span key={v.name}>{v.name} {v.value} </span>)}
        {rulesHeld(d).length > 0 && <em>rules true: {rulesHeld(d).join(", ")}</em>}
      </span>
    ),
  },
  { key: "order", label: "Order", render: (d) => (d.order_id === null ? "--" : d.order_id.slice(0, 8)) },
];
