import { useEffect, useState } from "react";
import { errorMessage } from "../../api/client";
import {
  getMt5Indicator, listMt5Connections, listMt5Symbols,
  type Mt5Connection, type Mt5IndicatorName, type Mt5IndicatorResponse, type Mt5Symbol, type Mt5Timeframe,
} from "../../api/mt5";
import type { StrategyDsl } from "../../api/types";
import { TF_SECONDS } from "../../lib/mt5Chart";
import { isIndicatorName } from "../../lib/mt5Indicators";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { SelectField } from "../ui/SelectField";

const TIMEFRAMES = Object.keys(TF_SECONDS) as Mt5Timeframe[];
const SEARCH_DELAY_MS = 300;

interface Row {
  id: string;
  label: string;
  values: string;
}

function latest(res: Mt5IndicatorResponse): string {
  const parts = Object.entries(res.series).map(([column, points]) => {
    const last = [...points].reverse().find((p) => p[1] !== null);
    return `${column === "value" ? "" : `${column} `}${last?.[1] ?? "--"}`.trim();
  });
  return parts.join(", ");
}

interface Props {
  dsl: StrategyDsl | null;
  strategyId: string;
  versionId: string;
  onCreateBot: (draft: { strategyId: string; versionId: string; symbol: string; timeframe: Mt5Timeframe }) => void;
  /** The strategy has order-flow rules, which a bot refuses. */
  refused?: boolean;
}

/**
 * Point the open strategy at a symbol of a connected broker account: its indicators are read on the stored
 * closed bars of that symbol, so the numbers are what a bot would see. A saved version can then be made into a bot.
 */
export function Mt5StudioTarget({ dsl, strategyId, versionId, onCreateBot, refused = false }: Props) {
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [connectionId, setConnectionId] = useState("");
  const [search, setSearch] = useState("");
  const [found, setFound] = useState<Mt5Symbol[]>([]);
  const [symbol, setSymbol] = useState("");
  const [timeframe, setTimeframe] = useState<Mt5Timeframe>("M5");
  const [rows, setRows] = useState<Row[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    listMt5Connections()
      .then((r) => {
        setConnections(r.items);
        setConnectionId((current) => current || r.items[0]?.id || "");
      })
      .catch((err: unknown) => setError(errorMessage(err)));
  }, []);

  useEffect(() => {
    if (connectionId === "") return;
    const timer = window.setTimeout(() => {
      listMt5Symbols(connectionId, { search: search.trim(), active: true, limit: 12, offset: 0 })
        .then((p) => setFound(p.items))
        .catch((err: unknown) => setError(errorMessage(err)));
    }, SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [connectionId, search]);

  const indicators = dsl?.indicators ?? [];
  const key = JSON.stringify(indicators);
  useEffect(() => {
    if (connectionId === "" || symbol === "" || indicators.length === 0) {
      setRows([]);
      return;
    }
    let cancelled = false;
    void Promise.all(indicators.map(async (ind): Promise<Row> => {
      const label = `${ind.id}: ${ind.type}(${Object.values(ind.params).join(", ")})`;
      if (!isIndicatorName(ind.type)) return { id: ind.id, label, values: "not available on MT5 symbols" };
      try {
        const res = await getMt5Indicator(connectionId, { symbol, timeframe, name: ind.type as Mt5IndicatorName, limit: 5, ...ind.params });
        return { id: ind.id, label, values: latest(res) };
      } catch (err) {
        return { id: ind.id, label, values: errorMessage(err) };
      }
    })).then((next) => !cancelled && setRows(next));
    return () => {
      cancelled = true;
    };
    // `key` stands for the indicator list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connectionId, symbol, timeframe, key]);

  if (connections === null) return error !== "" ? <Banner tone="danger" text={error} /> : <p className="ui-field-hint" role="status">Loading connections...</p>;
  if (connections.length === 0) return <p className="ui-field-hint">No MT5 connection yet. Create one on the MT5 screen.</p>;

  return (
    <div className="mt5-studio-target" aria-label="MT5 target">
      <p className="ui-field-hint">Choose a symbol to see this strategy's indicators on its stored closed bars, then make a bot from a saved version.</p>
      {connections.length > 1 && (
        <SelectField label="Connection" value={connectionId} onValueChange={setConnectionId} options={connections.map((c) => ({ value: c.id, label: c.label }))} />
      )}
      <FormField label="Find a symbol" value={search} onValueChange={setSearch} />
      <SelectField label="Symbol" value={symbol} onValueChange={setSymbol}
        options={[{ value: "", label: "Choose a symbol" }, ...found.map((s) => ({ value: s.name, label: `${s.name} ${s.description}`.trim() }))]} />
      <SelectField label="Timeframe" value={timeframe} onValueChange={(v) => setTimeframe(v as Mt5Timeframe)} options={TIMEFRAMES.map((t) => ({ value: t }))} />
      {symbol !== "" && indicators.length === 0 && <p className="ui-field-hint">This strategy has no indicators; its rules read prices only.</p>}
      {rows.length > 0 && (
        <ul aria-label="Indicators on the symbol">
          {rows.map((r) => <li key={r.id}><code>{r.label}</code>: {r.values}</li>)}
        </ul>
      )}
      {error !== "" && <Banner tone="danger" text={error} />}
      <Button variant="primary" disabled={versionId === "" || strategyId === "" || refused} onClick={() => onCreateBot({ strategyId, versionId, symbol, timeframe })}
        title={refused ? "A bot has no order-flow data, so it refuses these rules" : versionId === "" ? "Save a version first: a bot runs a saved, unchangeable version" : undefined}>
        Make a bot from this version
      </Button>
    </div>
  );
}
