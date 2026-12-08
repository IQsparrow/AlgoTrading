import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { getAccount, getOrders, listAccounts } from "../api/paper";
import type { PaperAccount, PaperOrder, PaperPosition } from "../api/types";
import { LIVE_POLL_MS } from "../lib/live";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { SelectField } from "./ui/SelectField";
import { PaperOrdersTable, PaperPositionsTable } from "./PaperTables";

interface Props {
  kind: "positions" | "orders";
  accountId: string;
  onAccount: (id: string) => void;
  /** Only rows of this instrument when set; the whole account otherwise. */
  instrumentId?: string | null;
}

/**
 * The India chart's Positions or Orders tab: the selected paper account's real positions and orders from
 * the paper routes, read again every few seconds while the tab is open. Paper only; there is no live order.
 */
export function IndiaPaperDock({ kind, accountId, onAccount, instrumentId = null }: Props) {
  const [accounts, setAccounts] = useState<PaperAccount[] | null>(null);
  const [positions, setPositions] = useState<PaperPosition[] | null>(null);
  const [orders, setOrders] = useState<PaperOrder[] | null>(null);
  const [error, setError] = useState("");
  const [thisOnly, setThisOnly] = useState(false);

  useEffect(() => {
    let active = true;
    listAccounts()
      .then((items) => {
        if (!active) return;
        setAccounts(items);
        if (!items.some((a) => a.id === accountId) && items[0]) onAccount(items[0].id);
      })
      .catch((err: unknown) => active && setError(errorMessage(err)));
    return () => {
      active = false;
    };
    // The list is read once per tab; the chosen account is checked against it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const read = useCallback(async () => {
    if (accountId === "") return;
    try {
      if (kind === "positions") setPositions((await getAccount(accountId)).positions);
      else setOrders(await getOrders(accountId));
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, [accountId, kind]);

  useEffect(() => {
    setPositions(null);
    setOrders(null);
    void read();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") void read();
    }, LIVE_POLL_MS);
    return () => window.clearInterval(timer);
  }, [read]);

  if (accounts !== null && accounts.length === 0) {
    return <p className="ui-field-hint">No paper account yet. Create one under Automation to see its positions and orders here.</p>;
  }
  const filter = <T extends { instrument_id: string }>(rows: T[]) => (thisOnly && instrumentId ? rows.filter((r) => r.instrument_id === instrumentId) : rows);
  return (
    <div className="cw-dock-panel">
      <div className="cw-dock-tools">
        <SelectField label="Paper account" value={accountId} onValueChange={onAccount} disabled={accounts === null}
          options={(accounts ?? []).map((a) => ({ value: a.id, label: a.name }))} />
        {instrumentId && (
          <Button aria-pressed={thisOnly} variant={thisOnly ? "primary" : "secondary"} onClick={() => setThisOnly((on) => !on)}>This instrument only</Button>
        )}
      </div>
      {error !== "" && <Banner tone="danger" text={error} action={{ label: "Retry", onClick: () => void read() }} />}
      {kind === "positions"
        ? <PaperPositionsTable rows={filter(positions ?? [])} loading={positions === null && error === ""} />
        : <PaperOrdersTable rows={filter(orders ?? [])} loading={orders === null && error === ""} />}
    </div>
  );
}
