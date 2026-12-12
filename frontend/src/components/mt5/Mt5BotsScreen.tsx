import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { listMt5Connections, type Mt5Connection, type Mt5Deployment } from "../../api/mt5";
import { POLL_MS } from "../../lib/mt5";
import { lastConnectionKey } from "../../lib/mt5Chart";
import { trim } from "../../lib/mt5Orders";
import { MODE_TEXT, moneyTone, signedMoney, STATUS_TEXT, type FormState } from "../../lib/mt5Bots";
import { Badge } from "../ui/Badge";
import { Banner } from "../ui/Banner";
import { Button } from "../ui/Button";
import { DataTable, type TableColumn } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { SelectField } from "../ui/SelectField";
import { HelpTip } from "../ui/HelpTip";
import { InlineNote } from "../ui/InlineNote";
import { Mt5BotForm } from "./Mt5BotForm";
import { Mt5BotPage } from "./Mt5BotPage";
import { Mt5ConnectionLine } from "./Mt5ConnectionLine";
import { Mt5TlbReportView } from "./Mt5TlbReportView";
import { useMt5Deployments } from "./useMt5Bots";

/** A bot to start the create form from, for example the version open in Strategy Studio. */
export interface BotDraft {
  strategyId: string;
  versionId: string;
  symbol?: string;
  timeframe?: FormState["timeframe"];
}

type Mode = { kind: "list" } | { kind: "new" } | { kind: "bot"; id: string } | { kind: "report" };

/**
 * Forex > Bots: strategy bots on a demo account. A list with each bot's state, a create flow that shows the
 * checks and the history needed, and a page for each bot with its decisions, orders and results.
 */
export function Mt5BotsScreen({ userId, draft = null, onDraftUsed, report = false }: { userId: string | null; draft?: BotDraft | null; onDraftUsed?: () => void; report?: boolean }) {
  const user = userId ?? "anonymous";
  const [connections, setConnections] = useState<Mt5Connection[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [connectionId, setConnectionId] = useState(() => window.localStorage.getItem(lastConnectionKey(user)) ?? "");
  const [mode, setMode] = useState<Mode>(report ? { kind: "report" } : draft === null ? { kind: "list" } : { kind: "new" });
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      setConnections((await listMt5Connections()).items);
      setLoadError("");
    } catch (err) {
      setLoadError(errorMessage(err));
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void refresh();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const connection = useMemo(() => connections?.find((c) => c.id === connectionId) ?? connections?.[0] ?? null, [connections, connectionId]);
  const id = connection?.id ?? "";
  const bots = useMt5Deployments(id, connection !== null);

  function pick(next: string) {
    setConnectionId(next);
    window.localStorage.setItem(lastConnectionKey(user), next);
    setMode({ kind: "list" });
  }

  if (connections === null) {
    return <section aria-label="Bots">{loadError !== "" ? <Banner tone="danger" text={loadError} /> : <p role="status">Loading connections...</p>}</section>;
  }
  if (connection === null) {
    return <EmptyState message="No MT5 connection yet. Create one on the MT5 screen, attach the bridge, and come back." />;
  }

  const columns: TableColumn<Mt5Deployment>[] = [
    { key: "bot", label: "Bot", render: (b) => <strong>{b.label || b.strategy_name || "Strategy"}</strong> },
    { key: "strategy", optional: true, label: "Strategy", render: (b) => `${b.strategy_name ?? "?"} v${b.strategy_version ?? "?"}` },
    { key: "symbol", label: "Symbol", render: (b) => <>{b.symbol} <span className="ui-field-hint">· {b.timeframe}</span></> },
    { key: "mode", label: "Mode", render: (b) => (b.mode === "auto" ? "Auto" : "Approval") },
    {
      key: "status", label: "Status", render: (b) => (
        <span title={b.status_note}>
          <Badge variant={b.status === "running" ? "reviewed" : b.status === "error" ? "review" : "status"}>{STATUS_TEXT[b.status].split(":")[0]}</Badge>
          {b.gap !== null && " gap"}
        </span>
      ),
    },
    {
      key: "position", label: "Open position", render: (b) => (b.open_positions.length === 0
        ? (b.pending_entries > 0 ? "order on its way" : "none")
        : b.open_positions.map((p) => `${p.side} ${trim(p.volume)}`).join(", ")),
    },
    {
      key: "today", label: `Today (${connection.account?.currency ?? ""})`, numeric: true,
      render: (b) => <span className={`ui-value-${moneyTone(b.today)}`}>{signedMoney(b.today, "")}</span>,
    },
    { key: "open", pinned: true, label: "", render: (b) => <Button onClick={() => setMode({ kind: "bot", id: b.id })} aria-label={`Open bot ${b.label || b.symbol}`}>Open</Button> },
  ];

  return (
    <section className="mt5-bots" aria-label="Strategy bots">
      <div className="mt5-markets-head">
        <h2>{report ? "Trendline Breaker report" : "Bots (MT5)"}</h2>
        <SelectField label="Connection" value={connection.id} onValueChange={pick}
          options={connections.map((c) => ({ value: c.id, label: c.label }))} />
      </div>
      <Mt5ConnectionLine connection={connection} />
      {loadError !== "" && <Banner tone="danger" text={loadError} />}
      {!report && bots.botsEnabled === false && bots.items !== null && (
        <InlineNote text="Bots are switched off on the server: you can make and edit bots, but none can start or send an order."
          help={<HelpTip label="Bots switched off">The server setting MT5_BOTS_ENABLED is not true. The owner turns it on in the server settings.</HelpTip>} />
      )}
      {connection.is_demo === false && <InlineNote tone="danger" text="This is not a demo account. Bots run on a demo account only." />}
      {connection.kill_switch === true && <InlineNote tone="warn" text="The kill switch is on: no bot enters a position. Exits still work." />}

      {mode.kind === "list" && (
        <>
          <div className="mt5-form-actions">
            <Button variant="primary" onClick={() => setMode({ kind: "new" })}>New bot</Button>
            <Button onClick={() => setMode({ kind: "report" })}>Trendline Breaker report</Button>
            <span className="ui-field-hint">
              {connection.account?.margin_mode === undefined ? "" : `Account type: ${connection.account.margin_mode}. `}
              Up to 10 bots at once.
            </span>
          </div>
          <DataTable label="Bots" columns={columns} rows={bots.items ?? []} rowKey={(b) => b.id} loading={bots.items === null && bots.error === ""}
            error={bots.error !== "" && bots.items === null ? bots.error : undefined} onRetry={() => void bots.reload()}
            emptyMessage="No bots yet. A bot runs a saved strategy version on closed bars of one symbol." />
          {bots.error !== "" && bots.items !== null && <Banner tone="warn" text={`Could not refresh the bots: ${bots.error}`} />}
          <p className="ui-field-hint">{MODE_TEXT.approval}. {MODE_TEXT.auto}.</p>
        </>
      )}
      {mode.kind === "new" && (
        <Mt5BotForm connection={connection}
          initial={draft === null ? undefined : { versionId: draft.versionId, symbol: draft.symbol ?? "", timeframe: draft.timeframe ?? "M5" }}
          initialStrategyId={draft?.strategyId}
          onCreated={(bot) => { onDraftUsed?.(); void bots.reload(); setMode({ kind: "bot", id: bot.id }); }}
          onCancel={() => { onDraftUsed?.(); setMode({ kind: "list" }); }} />
      )}
      {mode.kind === "report" && <Mt5TlbReportView connection={connection} onBack={report ? undefined : () => setMode({ kind: "list" })} />}
      {mode.kind === "bot" && (
        <Mt5BotPage connection={connection} deploymentId={mode.id} onBack={() => setMode({ kind: "list" })} onChanged={() => void bots.reload()} />
      )}
    </section>
  );
}
