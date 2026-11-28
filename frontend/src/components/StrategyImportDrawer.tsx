import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../api/client";
import { listImporters, runImporter, type ImportKind, type ImportMarket, type ImportResult, type ImporterInfo, type ImporterList } from "../api/strategyImport";
import { CONFIDENCE, MARKET_LABEL, acceptFor, byteLength, defaultKind, defaultMarket, fileProblem, kindLabel, sizeText, summaryRows } from "../lib/strategyImport";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { DataTable } from "./ui/DataTable";
import { Drawer } from "./ui/Drawer";
import { EmptyState } from "./ui/EmptyState";
import { SelectField } from "./ui/SelectField";
import { TextAreaField } from "./ui/TextAreaField";

interface Props {
  open: boolean;
  onClose: () => void;
  /** Puts the draft in the editor, unsaved. */
  onLoad: (dsl: Record<string, unknown>) => void;
}

/** Strategy import (B-26): pick an importer, give it text or a small file, review what it made. Nothing here saves. */
export function StrategyImportDrawer({ open, onClose, onLoad }: Props) {
  return (
    <Drawer open={open} title="Import a strategy" onClose={onClose}>
      <ImportPanel onLoad={(dsl) => { onLoad(dsl); onClose(); }} />
    </Drawer>
  );
}

function ImportPanel({ onLoad }: { onLoad: (dsl: Record<string, unknown>) => void }) {
  const [list, setList] = useState<ImporterList | null>(null);
  const [loadError, setLoadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [importerId, setImporterId] = useState("");
  const [market, setMarket] = useState<ImportMarket>("india");
  const [kind, setKind] = useState<ImportKind>("json");
  const [text, setText] = useState("");
  const [filename, setFilename] = useState("");
  const [fileError, setFileError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);

  useEffect(() => {
    let active = true;
    setLoadError("");
    listImporters()
      .then((next) => {
        if (!active) return;
        setList(next);
        const first = next.items[0];
        if (first) pick(first);
      })
      .catch((err: unknown) => active && setLoadError(errorMessage(err)));
    return () => {
      active = false;
    };
  }, [retry]);

  function pick(importer: ImporterInfo) {
    setImporterId(importer.id);
    setKind(defaultKind(importer));
    setMarket(defaultMarket(importer));
    setResult(null);
    setRefusal("");
    setFileError("");
  }

  const importer = list?.items.find((i) => i.id === importerId) ?? null;
  const size = byteLength(text);
  const tooBig = importer !== null && size > importer.max_bytes;

  const readFile = useCallback(async (file: File | undefined) => {
    setFileError("");
    if (!file || !importer) return;
    const problem = fileProblem(file, importer, kind);
    if (problem) {
      setFileError(problem);
      return;
    }
    setText(await file.text());
    setFilename(file.name);
    setResult(null);
    setRefusal("");
  }, [importer, kind]);

  async function run() {
    if (!importer) return;
    setBusy(true);
    setRefusal("");
    setResult(null);
    try {
      setResult(await runImporter(importer.id, { kind, content: text, ...(filename ? { filename } : {}), market }));
    } catch (err) {
      setRefusal(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (loadError) return <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />;
  if (list === null) return <p className="ui-field-hint" role="status">Loading importers...</p>;
  if (list.items.length === 0) return <EmptyState message="No importers are available." />;

  return (
    <div className="import-panel">
      <p className="ui-field-hint">The file is read as data. It is never run, and it is not stored.</p>

      <div className="import-cards" role="group" aria-label="Importer">
        {list.items.map((i) => (
          <button key={i.id} type="button" className="import-card" aria-pressed={i.id === importerId} onClick={() => pick(i)}>
            <span className="import-card-name">{i.name} {i.uses_ai && <Badge variant="ai">AI</Badge>}</span>
            <span className="ui-field-hint">{i.help}</span>
          </button>
        ))}
      </div>

      {importer && (
        <>
          {importer.markets.length > 1 && (
            <SelectField label="Market" value={market} onValueChange={(v) => setMarket(v as ImportMarket)}
              options={importer.markets.map((m) => ({ value: m, label: MARKET_LABEL[m] }))} />
          )}
          {importer.kinds.length > 1 && (
            <SelectField label="Content type" value={kind} onValueChange={(v) => setKind(v as ImportKind)}
              options={importer.kinds.map((k) => ({ value: k, label: kindLabel(k) }))} />
          )}
          <TextAreaField label="Paste the source" value={text} onValueChange={(v) => { setText(v); setFilename(""); }} rows={8}
            placeholder={importer.example} spellCheck={false}
            hint={`${sizeText(size)} of ${sizeText(importer.max_bytes)}. ${kindLabel(kind)} content.`}
            error={tooBig ? `This is over the limit of ${sizeText(importer.max_bytes)}.` : undefined} />
          <div className="ui-field">
            <label htmlFor="import-file">Or choose a file</label>
            <input id="import-file" type="file" accept={acceptFor(kind)} onChange={(e) => void readFile(e.target.files?.[0])} />
            {filename && <span className="ui-field-hint">Read {filename}</span>}
            {fileError && <span className="ui-field-error" role="alert">{fileError}</span>}
          </div>
          <Button variant="primary" onClick={() => void run()} busy={busy} busyLabel="Reading..." disabled={text.trim() === "" || tooBig}>Run import</Button>
        </>
      )}

      {refusal && <Banner tone="danger" text={refusal} />}
      {result && <ImportReview result={result} onLoad={onLoad} />}
    </div>
  );
}

function ImportReview({ result, onLoad }: { result: ImportResult; onLoad: (dsl: Record<string, unknown>) => void }) {
  const [loaded, setLoaded] = useState(false);
  const confidence = CONFIDENCE[result.confidence];
  const rows = summaryRows(result.summary);
  return (
    <section className="import-review" aria-label="Import result">
      <p>
        <Badge variant={confidence.variant}>{confidence.label}</Badge>{" "}
        {result.dsl_json !== null && <Badge variant="status">{result.valid ? "Valid draft" : "Draft has issues"}</Badge>}
      </p>
      {result.dsl_json === null && <Banner tone="info" text="Nothing usable was found in the source, so there is no draft." />}

      {result.notes.length > 0 && (
        <div>
          <h3>What was understood</h3>
          <ul aria-label="What was understood">{result.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </div>
      )}
      {result.unmapped.length > 0 && (
        <div>
          <Banner tone="warn" text="Not carried into the draft" />
          <ul aria-label="Not carried into the draft">{result.unmapped.map((u) => <li key={u}>{u}</li>)}</ul>
        </div>
      )}
      {result.errors.length > 0 && (
        <div>
          <h3>Problems</h3>
          <ul aria-label="Import problems">
            {result.errors.map((e) => <li key={`${e.path}:${e.message}`}>{e.path !== "" && <><code>{e.path}</code> </>}{e.message}</li>)}
          </ul>
        </div>
      )}
      {rows.length > 0 && (
        <DataTable label="Source summary" dense rows={rows} rowKey={(r) => r.label} columns={[
          { key: "label", label: "Item", render: (r) => r.label }, { key: "value", label: "Value", render: (r) => r.value },
        ]} />
      )}

      <Button variant="primary" disabled={result.dsl_json === null || loaded}
        onClick={() => { if (result.dsl_json !== null) { onLoad(result.dsl_json); setLoaded(true); } }}>
        {loaded ? "Loaded into the editor" : "Load into editor"}
      </Button>
      <p className="ui-field-hint">Nothing is saved. The draft opens in the editor for you to review.</p>
    </section>
  );
}
