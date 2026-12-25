import { useState } from "react";
import { ApiError, errorMessage } from "../../api/client";
import { importNews, type NewsImport } from "../../api/news";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";

const EXAMPLE = `ref,title,category,importance,country,currency,scheduled_at,consensus,previous,unit
us-cpi-nov,US CPI (YoY),economic_release,high,US,USD,2026-12-15T19:00:00+05:30,3.1,3.2,%
rbi-dec,RBI policy,rate_decision,high,IN,INR,2026-12-08,,,`;

interface Problem { line: number; message: string }

/** Import a CSV or JSON file: it is checked first, then written as a whole or not at all. */
export function NewsImportPanel({ onImported }: { onImported: (done: NewsImport) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [checked, setChecked] = useState<NewsImport | null>(null);
  const [error, setError] = useState("");
  const [problems, setProblems] = useState<Problem[]>([]);
  const [busy, setBusy] = useState(false);

  async function send(dryRun: boolean) {
    if (file === null) return;
    setBusy(true);
    setError("");
    setProblems([]);
    try {
      const answer = await importNews(file, dryRun);
      if (dryRun) setChecked(answer);
      else onImported(answer);
    } catch (err) {
      setChecked(null);
      setError(errorMessage(err));
      setProblems(err instanceof ApiError ? (err.details as { rows?: Problem[] } | undefined)?.rows ?? [] : []);
    } finally {
      setBusy(false);
    }
  }

  const writes = checked ? checked.created + checked.changed : 0;
  return (
    <div className="news-form">
      <FormField label="CSV or JSON file" type="file" accept=".csv,.json" onInput={(e) => {
        setFile((e.target as HTMLInputElement).files?.[0] ?? null);
        setChecked(null);
        setError("");
        setProblems([]);
      }} />
      <details>
        <summary>How the file should look</summary>
        <p className="ui-field-hint">Needed: title, category, and scheduled_at or occurred_at. A time needs its zone (+05:30 or Z); a date alone is fine. Rows with the same ref update that event.</p>
        <pre className="news-example">{EXAMPLE}</pre>
      </details>
      <Button onClick={() => void send(true)} disabled={file === null} busy={busy && checked === null} busyLabel="Checking...">Check file</Button>
      {error !== "" && <InlineNote tone="danger" text={error} />}
      {problems.length > 0 && <ul className="news-problems" aria-label="Rows that cannot be read">{problems.map((p) => <li key={p.line}>Line {p.line}: {p.message}</li>)}</ul>}
      {checked && (
        <>
          <p role="status">
            {checked.already_imported ? "This file was already imported. Nothing would change."
              : `${checked.rows} rows: ${checked.created} new, ${checked.changed} corrected, ${checked.unchanged} unchanged.`}
          </p>
          {writes > 0 && <Button variant="primary" busy={busy} busyLabel="Importing..." onClick={() => void send(false)}>Import {writes} {writes === 1 ? "event" : "events"}</Button>}
        </>
      )}
    </div>
  );
}
