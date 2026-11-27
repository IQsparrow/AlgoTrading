import type { ReactNode } from "react";

interface Props { label: string; value: ReactNode; context: string; loading?: boolean; error?: string }

export function KpiCard({ label, value, context, loading, error }: Props) {
  return <section className="ui-kpi" aria-label={label} aria-busy={loading || undefined}>
    <h3>{label}</h3>
    {loading ? <span className="ui-skeleton ui-kpi-value" role="status" aria-label="Loading value" />
      : error ? <p className="ui-field-error" role="alert">{error}</p>
      : <div className="ui-kpi-value ui-number">{value}</div>}
    <p>{context}</p>
  </section>;
}