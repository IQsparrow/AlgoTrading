import { useEffect, useMemo, useState } from "react";
import ReactFlow, { Background, Controls } from "reactflow";
import type { Edge, Node } from "reactflow";
import "reactflow/dist/style.css";
import { errorMessage } from "../api/client";
import { BacktestPanel } from "./BacktestPanel";
import {
  createStrategy,
  listStrategies,
  listTemplates,
  listVersions,
  saveVersion,
  validateDsl,
} from "../api/strategies";
import { TIMEFRAMES } from "../api/types";
import type {
  StrategySummary,
  StrategyTemplate,
  StrategyVersion,
  Timeframe,
  ValidationIssue,
} from "../api/types";
import {
  EMA_RSI_DEFAULTS,
  applyEmaRsiParams,
  dslToGraph,
  parseDsl,
} from "../lib/strategyDsl";
import type { EmaRsiParams, StrategyGraph } from "../lib/strategyDsl";

function toText(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

/** Strategy Studio: build (form or JSON), validate, save immutable versions, and inspect the graph. */
export function StrategyStudio() {
  const [templates, setTemplates] = useState<StrategyTemplate[]>([]);
  const [strategies, setStrategies] = useState<StrategySummary[]>([]);
  const [strategyId, setStrategyId] = useState("");
  const [versions, setVersions] = useState<StrategyVersion[]>([]);
  const [newName, setNewName] = useState("");
  const [params, setParams] = useState<EmaRsiParams>(EMA_RSI_DEFAULTS);
  const [dslText, setDslText] = useState("");
  const [issues, setIssues] = useState<ValidationIssue[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const parsed = useMemo(() => parseDsl(dslText), [dslText]);

  const graph: StrategyGraph | null = useMemo(() => {
    if (!parsed.ok) {
      return null;
    }
    try {
      return dslToGraph(parsed.dsl);
    } catch {
      return null;
    }
  }, [parsed]);

  useEffect(() => {
    listTemplates()
      .then((ts) => {
        setTemplates(ts);
        if (ts[0]) {
          setDslText(toText(ts[0].dsl_json));
        }
      })
      .catch((err: unknown) => setNotice(errorMessage(err)));
    listStrategies()
      .then(setStrategies)
      .catch((err: unknown) => setNotice(errorMessage(err)));
  }, []);

  useEffect(() => {
    if (!strategyId) {
      setVersions([]);
      return;
    }
    listVersions(strategyId)
      .then(setVersions)
      .catch((err: unknown) => setNotice(errorMessage(err)));
  }, [strategyId]);

  const updateParam = <K extends keyof EmaRsiParams>(key: K, value: EmaRsiParams[K]) =>
    setParams((p) => ({ ...p, [key]: value }));

  const loadTemplate = (t: StrategyTemplate) => {
    setDslText(toText(t.dsl_json));
    setParams(EMA_RSI_DEFAULTS);
    setIssues([]);
    setNotice(`Loaded template: ${t.name}`);
  };

  const applyFields = () => {
    if (!parsed.ok) {
      setNotice(parsed.error);
      return;
    }
    try {
      setDslText(toText(applyEmaRsiParams(parsed.dsl, params)));
      setIssues([]);
      setNotice("Form fields applied to the DSL");
    } catch {
      setNotice("Form fields need a DSL with the EMA + RSI template ids");
    }
  };

  const runValidate = async () => {
    if (!parsed.ok) {
      setIssues([]);
      setNotice(parsed.error);
      return;
    }
    setBusy(true);
    try {
      const result = await validateDsl(parsed.dsl);
      setIssues(result.errors);
      setNotice(result.valid ? "DSL is valid" : `${result.errors.length} issue(s) found`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const runSave = async () => {
    if (!strategyId) {
      setNotice("Create or select a strategy first");
      return;
    }
    if (!parsed.ok) {
      setNotice(parsed.error);
      return;
    }
    setBusy(true);
    try {
      const result = await validateDsl(parsed.dsl);
      setIssues(result.errors);
      if (!result.valid) {
        setNotice(`Not saved: ${result.errors.length} issue(s) found`);
        return;
      }
      const saved = await saveVersion(strategyId, parsed.dsl);
      setVersions(await listVersions(strategyId));
      setNotice(`Saved version v${saved.version_int}`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const runCreate = async () => {
    const name = newName.trim();
    if (!name) {
      return;
    }
    setBusy(true);
    try {
      const created = await createStrategy(name);
      setStrategies(await listStrategies());
      setStrategyId(created.id);
      setNewName("");
      setNotice(`Created strategy: ${created.name}`);
    } catch (err) {
      setNotice(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const openVersion = (v: StrategyVersion) => {
    setDslText(toText(v.dsl_json));
    setIssues([]);
    setNotice(`Opened version v${v.version_int} (saving creates a new version)`);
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
  const flowEdges: Edge[] = graph
    ? graph.edges.map((e) => ({ id: e.id, source: e.source, target: e.target }))
    : [];

  return (
    <div className="studio">
      <section className="panel studio-side">
        <h2>Strategy</h2>
        <label>
          Strategy
          <select value={strategyId} onChange={(e) => setStrategyId(e.target.value)} aria-label="Strategy">
            <option value="">(none)</option>
            {strategies.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <div className="studio-row">
          <input
            aria-label="New strategy name"
            placeholder="New strategy name"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
          <button type="button" onClick={runCreate} disabled={busy || !newName.trim()}>
            Create
          </button>
        </div>

        <h3>Template</h3>
        <div className="studio-row">
          {templates.map((t) => (
            <button key={t.id} type="button" onClick={() => loadTemplate(t)}>
              {t.name}
            </button>
          ))}
        </div>

        <h3>Fields (EMA + RSI)</h3>
        <div className="studio-fields">
          <label>
            Fast EMA
            <input
              type="number"
              min={2}
              value={params.fastPeriod}
              onChange={(e) => updateParam("fastPeriod", Number(e.target.value))}
            />
          </label>
          <label>
            Slow EMA
            <input
              type="number"
              min={2}
              value={params.slowPeriod}
              onChange={(e) => updateParam("slowPeriod", Number(e.target.value))}
            />
          </label>
          <label>
            RSI above
            <input value={params.rsiThreshold} onChange={(e) => updateParam("rsiThreshold", e.target.value)} />
          </label>
          <label>
            Timeframe
            <select
              value={params.timeframe}
              onChange={(e) => updateParam("timeframe", e.target.value as Timeframe)}
            >
              {TIMEFRAMES.map((tf) => (
                <option key={tf} value={tf}>
                  {tf}
                </option>
              ))}
            </select>
          </label>
          <label>
            Session start
            <input value={params.sessionStart} onChange={(e) => updateParam("sessionStart", e.target.value)} />
          </label>
          <label>
            Session end
            <input value={params.sessionEnd} onChange={(e) => updateParam("sessionEnd", e.target.value)} />
          </label>
          <label>
            Stop loss %
            <input value={params.stopPercent} onChange={(e) => updateParam("stopPercent", e.target.value)} />
          </label>
          <label>
            Target R:R
            <input value={params.targetRr} onChange={(e) => updateParam("targetRr", e.target.value)} />
          </label>
          <label>
            Position size %
            <input value={params.sizingPercent} onChange={(e) => updateParam("sizingPercent", e.target.value)} />
          </label>
        </div>
        <button type="button" onClick={applyFields}>
          Apply fields to DSL
        </button>

        <h3>Versions</h3>
        {strategyId === "" ? (
          <p className="muted">Select a strategy to see its versions.</p>
        ) : versions.length === 0 ? (
          <p className="muted">No saved versions yet.</p>
        ) : (
          <ul className="studio-versions">
            {versions.map((v) => (
              <li key={v.id}>
                <button type="button" onClick={() => openVersion(v)}>
                  v{v.version_int}
                </button>{" "}
                <span className="muted">{new Date(v.created_at).toLocaleString()}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel studio-main">
        <div className="studio-row">
          <button type="button" onClick={runValidate} disabled={busy}>
            Validate
          </button>
          <button type="button" onClick={runSave} disabled={busy || !strategyId}>
            Save version
          </button>
          <span className="studio-notice">{notice}</span>
        </div>

        {issues.length > 0 && (
          <ul className="studio-issues" aria-label="Validation issues">
            {issues.map((i) => (
              <li key={`${i.path}:${i.message}`}>
                <code>{i.path}</code> {i.message}
              </li>
            ))}
          </ul>
        )}

        <label className="studio-editor-label">
          Strategy DSL (JSON, source of truth)
          <textarea
            className="studio-editor"
            spellCheck={false}
            value={dslText}
            onChange={(e) => setDslText(e.target.value)}
            aria-label="Strategy DSL"
          />
        </label>

        <h3>Graph</h3>
        {graph ? (
          <div className="flow-wrap">
            <ReactFlow
              nodes={flowNodes}
              edges={flowEdges}
              fitView
              nodesConnectable={false}
              elementsSelectable={false}
            >
              <Background />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        ) : (
          <p className="muted">Graph unavailable until the DSL is valid JSON with the DSL structure.</p>
        )}

        <h3>Backtest</h3>
        <BacktestPanel key={strategyId} versions={versions} />
      </section>
    </div>
  );
}
