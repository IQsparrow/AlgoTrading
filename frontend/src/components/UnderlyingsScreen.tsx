import { useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { getUnderlying, type UnderlyingDetail } from "../api/fno";
import { underlyingTags } from "../lib/underlyings";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { EmptyState } from "./ui/EmptyState";
import { UnderlyingPicker } from "./UnderlyingPicker";

/** The F&O underlyings from the broker's contract files: pick one to see its lot size and expiries. */
export function UnderlyingsScreen() {
  const [key, setKey] = useState("");
  const [detail, setDetail] = useState<UnderlyingDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (key === "") return;
    let active = true;
    setError("");
    getUnderlying(key)
      .then((next) => active && setDetail(next))
      .catch((err: unknown) => { if (active) { setDetail(null); setError(`Could not load ${key}: ${errorMessage(err)}`); } });
    return () => { active = false; };
  }, [key]);

  return (
    <section className="underlyings" aria-label="Underlyings">
      <h2>Underlyings</h2>
      <UnderlyingPicker value={key} onChange={(next) => { setDetail(null); setKey(next); }} includeInactive />
      {error !== "" && <Banner tone="danger" text={error} />}
      {key === "" && <EmptyState message="Choose an underlying to see its lot size, strike step and expiries." />}
      {detail !== null && detail.key === key && (
        <dl className="underlying-detail">
          <dt>Name</dt><dd>{detail.display_name} {underlyingTags(detail).map((tag) => <Badge key={tag} variant="status">{tag}</Badge>)}</dd>
          <dt>Kind</dt><dd>{detail.kind}, {detail.exchange} {detail.segment}</dd>
          <dt>Lot size today</dt><dd className="ui-number">{detail.lot_size_today ?? "not known"}</dd>
          <dt>Strike step</dt><dd className="ui-number">{detail.strike_step ?? "not known"}</dd>
          <dt>Option expiries</dt><dd>{detail.expiries.options.join(", ") || "none"}</dd>
          <dt>Futures expiries</dt><dd>{detail.expiries.futures.join(", ") || "none"}</dd>
          <dt>Source</dt><dd>{detail.source === "scrip_master" ? "Broker contract files" : "Offline sample"}</dd>
        </dl>
      )}
    </section>
  );
}