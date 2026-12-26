import { useEffect, useMemo, useRef, useState } from "react";
import ReactFlow, { Background, Controls } from "reactflow";
import type { Edge, Node } from "reactflow";
import "reactflow/dist/style.css";
import { errorMessage } from "../api/client";
import { getFlowConditions, type FlowMetric } from "../api/orderflowStrategy";
import { createStrategy, listStrategies, listTemplates, listVersions, saveVersion, validateDsl } from "../api/strategies";
import type { StrategyDsl, StrategySummary, StrategyTemplate, StrategyVersion, ValidationIssue } from "../api/types";
import { dslToGraph, parseDsl } from "../lib/strategyDsl";
import type { StrategyGraph } from "../lib/strategyDsl";
import { addOptionSelector, focusTarget, setIn } from "../lib/strategyForm";
import { blankDsl } from "../lib/strategyBuilder";
import { usesOrderFlow } from "../lib/orderflowRules";
import { formatIstDate, formatIstTime } from "../lib/format";
import { forSide } from "../lib/strategyMarket";
import { AiDraftPanel } from "./AiDraftPanel";
import { Mt5StudioTarget } from "./mt5/Mt5StudioTarget";
import { StrategyImportDrawer } from "./StrategyImportDrawer";
import { StrategyForm } from "./StrategyForm";
import { GuidedBuilder } from "./GuidedBuilder";
import { Badge } from "./ui/Badge";
import { Banner } from "./ui/Banner";
import { Button } from "./ui/Button";
import { EmptyState } from "./ui/EmptyState";
import { FormField } from "./ui/FormField";
import { Tabs } from "./ui/Tabs";
import { Toast } from "./ui/Toast";

const VALIDATE_DELAY_MS = 700;

function toText(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

interface Props {
  /** Opens the Backtests screen on a saved version. */
  onOpenBacktests?: (pick: { strategyId: string; versionId: string }) => void;
  /** Set by "Use in strategy" on the option chain; adds an option selector once. */
  optionHint?: "CE" | "PE" | null;
  onOptionHintUsed?: () => void;
  onOpenAiSettings?: () => void;
  /** Values from a parameter sweep row: opens that strategy with the document as an unsaved draft. */
  sweepDraft?: { strategyId: string; dsl: StrategyDsl; label: string } | null;
  onSweepDraftUsed?: () => void;
  /** Opens the Bots screen with a new bot started from a saved version and an MT5 symbol. */
  /** Offers order-flow rules. A document that has them already can be edited anywhere. */
  orderFlow?: boolean;
  /** Opens the OrderFlow check on a saved version. */
  onCheckOrderFlow?: (pick: { strategyId: string; versionId: string }) => void;
  onCreateBot?: (draft: { strategyId: string; versionId: string; symbol: string; timeframe: "M1" | "M5" | "M15" | "M30" | "H1" | "H4" | "D1" }) => void;
}

/** Strategies: list, form and JSON editors kept in sync, validation next to fields, versions. */
export function StrategyStudio({ onOpenBacktests, optionHint = null, onOptionHintUsed, onOpenAiSettings, sweepDraft = null, onSweepDraftUsed, onCreateBot, orderFlow = false, onCheckOrderFlow }: Props) {
  const [templates, setTemplates] = useState<StrategyTemplate[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [strategyId, setStrategyId] = useState("");
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [openedId, setOpenedId] = useState("");
  const [newName, setNewName] = useState("");
  const [dslText, setDslText] = useState("");
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [validated, setValidated] = useState(false);
  const [notice, setNotice] = useState("");
  const [loadError, setLoadError] = useState("");
  const [listLoading, setListLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  // With nothing opened yet the screen starts on the guided builder.
  const [editorTab, setEditorTab] = useState("guided");
  const [railTab, setRailTab] = useState("validation");
  const [retry, setRetry] = useState(0);
  const [aiDraft, setAiDraft] = useState(false);
  const [imported, setImported] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [sweepLabel, setSweepLabel] = useState("");
  const [metrics, setMetrics] = useState<FlowMetric[] | null>(null);

  /** A loaded document is shown in the form; the JSON and Graph tabs stay where they are. */
  const mainRef = useRef<HTMLElement>(null);
  // On a phone the editor sits below the strategy list, so the button also brings it into view.
  const showGuided = () => {
    setEditorTab("guided");
    mainRef.current?.scrollIntoView?.({ block: "start" });
  };
  const leaveGuided = () => setEditorTab((tab) => (tab === "guided" ? "form" : tab));

  const parsed = useMemo(() => parseDsl(dslText), [dslText]);
  const graph: StrategyGraph | null = useMemo(() => {
    if (!parsed.ok) return null;
    try {
      return dslToGraph(parsed.dsl);
    } catch {
      return null;
    }
  }, [parsed]);

  const flowRules = useMemo(() => {
    if (!parsed.ok) return false;
    try {
      return usesOrderFlow(parsed.dsl);
    } catch {
      return false;
    }
  }, [parsed]);

  useEffect(() => {
    if (!orderFlow && !flowRules) return;
    getFlowConditions().then(setMetrics).catch((err: unknown) => setNotice(`Order-flow rules are not offered: ${errorMessage(err)}`));
  }, [orderFlow, flowRules]);

  useEffect(() => {
    setLoadError("");
    setListLoading(true);
    Promise.all([listTemplates(), listStrategies()])
      .then(([ts, list]) => {
        setTemplates(ts);
        setStrategies(list);
        setDslText((current) => current || toText(blankDsl(undefined, orderFlow)));
      })
      .catch((err: unknown) => setLoadError(errorMessage(err)))
      .finally(() => setListLoading(false));
  }, [retry, orderFlow]);

  useEffect(() => {
    if (!strategyId) {
      setVersions([]);
      return;
    }
    listVersions(strategyId).then(setVersions).catch((err: unknown) => setNotice(errorMessage(err)));
  }, [strategyId]);

  useEffect(() => {
    if (optionHint === null || !parsed.ok) return;
    setDslText(toText(addOptionSelector(setIn(parsed.dsl, ["option"], undefined), optionHint)));
    leaveGuided();
    setNotice(`Option selector added (${optionHint}). Check the moneyness and expiry.`);
    onOptionHintUsed?.();
    // The hint is applied once, when it arrives and a DSL is loaded.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [optionHint, parsed.ok]);

  useEffect(() => {
    if (sweepDraft === null) return;
    leaveGuided();
    setStrategyId(sweepDraft.strategyId);
    setDslText(toText(sweepDraft.dsl));
    setOpenedId("");
    setAiDraft(false);
    setImported(false);
    setSweepLabel("");
    setSweepLabel(sweepDraft.label);
    setRailTab("validation");
    setNotice(`${sweepDraft.label} loaded. It is not saved; review it, then Save version.`);
    onSweepDraftUsed?.();
    // The draft is applied once, when it arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sweepDraft]);

  // Validation runs a moment after the last edit so errors appear next to their fields.
  useEffect(() => {
    if (!parsed.ok) {
      setIssues([]);
      setValidated(false);
      return;
    }
    let cancelled = false;
    setValidated(false);
    const timer = window.setTimeout(() => {
      validateDsl(parsed.dsl)
        .then((result) => {
          if (!cancelled) {
            setIssues(result.errors);
            setValidated(true);
          }
        })
        .catch((err: unknown) => !cancelled && setNotice(errorMessage(err)));
    }, VALIDATE_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [parsed]);

  const loadTemplate = (t: StrategyTemplate) => {
    leaveGuided();
    setDslText(toText(t.dsl_json));
    setAiDraft(false);
    setImported(false);
    setSweepLabel("");
    setOpenedId("");
    setNotice(`Loaded template: ${t.name}`);
  };

  const startBlank = (name?: string) => {
    leaveGuided();
    setDslText(toText(blankDsl(name, orderFlow)));
    setAiDraft(false);
    setImported(false);
    setSweepLabel("");
    setOpenedId("");
  };

  /** Picking a strategy opens its latest version, so the editor shows what was saved. */
  const selectStrategy = (id: string) => {
    setStrategyId(id);
    listVersions(id)
      .then((list) => {
        const latest = list[list.length - 1];
        if (latest) openVersion(latest);
      })
      .catch((err: unknown) => setNotice(errorMessage(err)));
  };

  const openVersion = (v: StrategyVersion) => {
    leaveGuided();
    setDslText(toText(v.dsl_json));
    setAiDraft(false);
    setImported(false);
    setSweepLabel("");
    setOpenedId(v.id);
    setNotice(`Opened v${v.version_int}. Saving creates a new version.`);
  };

  const runSave = async () => {
    if (!strategyId || !parsed.ok) return;
    setBusy(true);
    try {
      const result = await validateDsl(parsed.dsl);
      setIssues(result.errors);
      setValidated(true);
      if (!result.valid) {
        setNotice(`Not saved: ${result.errors.length} issue(s) found`);
        setRailTab("validation");
        return;
      }
      const saved = await saveVersion(strategyId, parsed.dsl);
      const next = await listVersions(strategyId);
      setVersions(next);
      setOpenedId(saved.id);
      setAiDraft(false);
    setImported(false);
    setSweepLabel("");
      setNotice(`Saved version v${saved.version_int}`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const runCreate = async () => {
    const name = newName.trim();
    if (!name) return;
    setBusy(true);
    try {
      const created = await createStrategy(name);
      setStrategies(await listStrategies());
      setStrategyId(created.id);
      setNewName("");
      startBlank(created.name);
      setNotice(`Created strategy: ${created.name}`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  /** The guided builder's document: checked first, then a new strategy with it as version 1. */
  const runGuided = async (name: string, dsl: StrategyDsl) => {
    setBusy(true);
    try {
      const result = await validateDsl(dsl);
      if (!result.valid) {
        openGuided(dsl);
        setNotice(`Not saved: ${result.errors.length} issue(s) found. Fix them in the form.`);
        return;
      }
      const created = await createStrategy(name);
      const saved = await saveVersion(created.id, dsl);
      setStrategies(await listStrategies());
      setStrategyId(created.id);
      setVersions(await listVersions(created.id));
      openGuided(dsl);
      setOpenedId(saved.id);
      setNotice(`Created ${created.name} and saved v${saved.version_int}. Next: Backtest this version.`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const openGuided = (dsl: StrategyDsl) => {
    setDslText(toText(dsl));
    setAiDraft(false);
    setImported(false);
    setSweepLabel("");
    setOpenedId("");
    setEditorTab("form");
    setRailTab("validation");
  };

  const focusIssue = (path: string) => {
    setEditorTab("form");
    window.setTimeout(() => {
      const ids = Array.from(document.querySelectorAll<HTMLElement>('[id^="f-"]')).map((e) => e.id);
      const target = focusTarget(ids, path);
      if (target) document.getElementById(target)?.focus();
    }, 0);
  };

  const flowNodes: Node[] = graph
    ? graph.nodes.map((n) => ({
        id: n.id,
        position: { x: n.x, y: n.y },
        data: { label: n.label },
        className: `studio-node studio-node-${n.kind}`,
        draggable: false,
        selectable: false,
      }))
    : [];
  const flowEdges: Edge[] = graph ? graph.edges.map((e) => ({ id: e.id, source: e.source, target: e.target })) : [];

  const side = orderFlow ? "forex" : "india";
  const listed = forSide(strategies, side, strategyId);
  const selected = strategies.find((s) => s.id === strategyId);
  const target = versions.find((v) => v.id === openedId) ?? versions[versions.length - 1];
  const invalid = !parsed.ok || issues.length > 0;

  return (
    <div className="studio studio-grid">
      <aside className="panel studio-side" aria-label="Strategies">
        <h2>Strategies</h2>
        <Button variant="primary" aria-pressed={editorTab === "guided"} onClick={showGuided}
          title="Answer a few short questions; the rules are written for you">
          Guided builder
        </Button>
        {loadError && <Banner tone="danger" text={loadError} action={{ label: "Retry", onClick: () => setRetry((n) => n + 1) }} />}
        {listLoading && !loadError && <p className="ui-field-hint" role="status">Loading strategies...</p>}
        {listed.length === 0 && !loadError && !listLoading && <EmptyState message="No strategies yet. Create one to save versions." />}
        <ul className="studio-list">
          {listed.map((s) => (
            <li key={s.id}>
              <Button className="studio-list-item" aria-pressed={s.id === strategyId} onClick={() => selectStrategy(s.id)}>
                {s.name}
              </Button>
            </li>
          ))}
        </ul>
        <FormField label="New strategy name" value={newName} onValueChange={setNewName} disabled={busy} />
        <Button onClick={() => void runCreate()} disabled={busy || !newName.trim()}>Create strategy</Button>
        <Button onClick={() => setImportOpen(true)} disabled={busy}>Import</Button>
        <h3>New from template</h3>
        <ul className="studio-list">
          <li>
            <Button className="studio-list-item" onClick={() => { startBlank(); setNotice("Blank strategy: add only the indicators your rules need."); }}
              title="No indicators; one entry and one exit rule to fill in">
              Blank strategy
            </Button>
          </li>
          {forSide(templates, side).map((t) => (
            <li key={t.id}>
              <Button className="studio-list-item" onClick={() => loadTemplate(t)} title={t.description}>
                {t.name} {t.category === "signals" && <Badge variant="status">signals</Badge>}
              </Button>
            </li>
          ))}
        </ul>
      </aside>

      <section ref={mainRef} className="panel studio-main" aria-label="Strategy editor">
        <div className="studio-head">
          <div>
            <h2>{selected?.name ?? "No strategy selected"}</h2>
            <p className="ui-field-hint">{parsed.ok ? parsed.dsl.meta.name : "Invalid JSON"}</p>
            {aiDraft && <Badge variant="ai">AI draft — review before saving</Badge>}
            {imported && <Badge variant="review">Imported draft — review before saving</Badge>}
            {sweepLabel !== "" && <Badge variant="review">Sweep values — review before saving</Badge>}
          </div>
          <div className="studio-actions">
            <Button variant="primary" onClick={() => void runSave()} busy={busy} disabled={!strategyId || invalid || !validated}
              title={!strategyId ? "Create or select a strategy first" : invalid ? "Fix the issues first" : undefined}>
              Save version
            </Button>
            {onCheckOrderFlow && (orderFlow || flowRules) && (
              <Button onClick={() => target && selected && onCheckOrderFlow({ strategyId: selected.id, versionId: target.id })} disabled={!target || !selected}>
                Check on order flow
              </Button>
            )}
            <Button onClick={() => target && selected && onOpenBacktests?.({ strategyId: selected.id, versionId: target.id })}
              disabled={!target || !selected || !onOpenBacktests || flowRules}
              title={flowRules ? "A backtest has no order-flow data, so it refuses these rules" : undefined}>
              Backtest this version
            </Button>
          </div>
        </div>
        {!parsed.ok && <Banner tone="danger" text="The DSL is not valid JSON. Fix it in the JSON tab; the form returns when it parses." />}
        <Tabs label="Editor" value={editorTab} onChange={setEditorTab} items={[
          { id: "guided", label: "Guided" }, { id: "form", label: "Form" }, { id: "json", label: "JSON" }, { id: "graph", label: "Graph" },
        ]} />
        <div role="tabpanel">
          {editorTab === "guided" && (
            <GuidedBuilder forex={orderFlow} busy={busy} onCreate={(name, dsl) => void runGuided(name, dsl)}
              onOpenInForm={(dsl) => { setStrategyId(""); openGuided(dsl); setNotice("Loaded in the form. It is not saved: create or pick a strategy, then Save version."); }} />
          )}
          {editorTab === "form" && (parsed.ok ? (
            <StrategyForm dsl={parsed.dsl} issues={issues} onChange={(next) => setDslText(toText(next))} metrics={metrics} offerFlow={orderFlow || flowRules} forex={orderFlow} />
          ) : <EmptyState message="Form unavailable while the JSON is invalid." />)}
          {editorTab === "json" && (
            <label className="studio-editor-label">
              Strategy DSL (JSON). The form edits this same document.
              <textarea className="studio-editor" spellCheck={false} value={dslText}
                onChange={(e) => setDslText(e.target.value)} aria-label="Strategy DSL" />
            </label>
          )}
          {editorTab === "graph" && (graph ? (
            <div className="flow-wrap">
              <ReactFlow nodes={flowNodes} edges={flowEdges} fitView nodesConnectable={false} elementsSelectable={false}>
                <Background />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          ) : <EmptyState message="Graph unavailable until the DSL is valid JSON with the DSL structure." />)}
        </div>
      </section>

      <aside className="panel studio-rail" aria-label="Strategy details">
        <Tabs label="Strategy details" value={railTab} onChange={setRailTab} items={[
          { id: "validation", label: "Validation" }, { id: "ai", label: "AI draft" }, { id: "versions", label: "Versions" },
          ...(onCreateBot ? [{ id: "mt5", label: "MT5" }] : []),
        ]} />
        <div role="tabpanel">
          {railTab === "validation" && (editorTab === "guided" ? <p className="ui-field-hint">The builder checks the strategy when you create it. Any problem it finds is listed here.</p> : !parsed.ok ? <Banner tone="danger" text="The DSL is not valid JSON." />
            : !validated ? <p className="ui-field-hint" role="status">Checking...</p>
            : issues.length === 0 ? <p role="status">DSL is valid.</p> : (
              <ul className="studio-issues" aria-label="Validation issues">
                {issues.map((i) => (
                  <li key={`${i.path}:${i.message}`}>
                    <button type="button" className="ui-button ui-button-ghost" onClick={() => focusIssue(i.path)}>
                      <code>{i.path}</code> {i.message.replace(/^Value error, /, "")}
                    </button>
                  </li>
                ))}
              </ul>
            ))}
          {railTab === "ai" && (
            <AiDraftPanel onOpenAiSettings={onOpenAiSettings} onLoad={(dsl) => {
              leaveGuided();
              setDslText(toText(dsl));
              setAiDraft(true);
              setImported(false);
    setSweepLabel("");
              setOpenedId("");
              setRailTab("validation");
              setNotice("AI draft loaded. It is not saved; review it, then Save version.");
            }} />
          )}
          {railTab === "mt5" && onCreateBot && (<Mt5StudioTarget dsl={parsed.ok ? parsed.dsl : null} strategyId={strategyId} versionId={openedId} onCreateBot={onCreateBot} refused={flowRules} />)}
          {railTab === "versions" && (strategyId === "" ? <EmptyState message="Select a strategy to see its versions." />
            : versions.length === 0 ? <EmptyState message="No saved versions yet." /> : (
              <ul className="studio-versions">
                {versions.map((v) => (
                  <li key={v.id}>
                    <Button aria-pressed={v.id === openedId} onClick={() => openVersion(v)}>v{v.version_int}</Button>{" "}
                    <span className="ui-field-hint">DSL {v.dsl_schema_version} · {formatIstDate(v.created_at)} {formatIstTime(v.created_at)} IST</span>
                  </li>
                ))}
              </ul>
            ))}
        </div>
      </aside>
      <StrategyImportDrawer open={importOpen} onClose={() => setImportOpen(false)} onOpenAiSettings={onOpenAiSettings} onLoad={(dsl) => {
        leaveGuided();
        setDslText(toText(dsl));
        setImported(true);
        setSweepLabel("");
        setAiDraft(false);
        setOpenedId("");
        setRailTab("validation");
        setNotice("Imported draft loaded. It is not saved; review it, then Save version.");
      }} />
      {notice && <Toast message={notice} onDismiss={() => setNotice("")} />}
    </div>
  );
}
