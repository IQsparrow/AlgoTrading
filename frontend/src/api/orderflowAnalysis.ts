import type { AiCallUsage } from "./ai";
import { apiRequest } from "./client";
import { figures } from "./orderflowFeed";

/** The AI analyst (docs/orderflow/API_DESIGN.md). */
export const ANALYSIS_BARS = ["1m", "5m", "15m", "60m"] as const;
export type AnalysisBar = (typeof ANALYSIS_BARS)[number];

/** One counted figure. Without a value, `why` says what is missing. */
export interface FlowFact { id: string; group: string; label: string; value: string | null; why: string }

export interface FlowFigures {
  mode: "LIVE" | "REPLAY";
  simulated: boolean;
  timeframe: AnalysisBar;
  /** End of the last finished bar. */
  as_of: string;
  strategy: { version_id: string; version: number; name: string } | null;
  data_source: string;
  data_quality: string[];
  facts: FlowFact[];
}

export interface Evidence { text: string; facts: string[] }

export interface FlowAnalysis extends FlowFigures {
  /** `refused` by the AI provider; `rejected` by the app's own check, so the text is not given. */
  outcome: "shown" | "refused" | "rejected";
  answer: {
    observation: string;
    supporting_evidence: Evidence[];
    conflicting_evidence: Evidence[];
    uncertainty: string;
    possible_interpretation: string;
    research_ideas: string[];
  } | null;
  problems: string[];
  attempts: number;
  usage: AiCallUsage;
}

export interface AnalysisChoice { timeframe: AnalysisBar; versionId: string | null }

/** The figures the AI would read now. Calls no AI and costs nothing. */
export function getFlowFigures(instrumentId: string, choice: AnalysisChoice, signal?: AbortSignal, replay?: string) {
  const query = new URLSearchParams({ timeframe: choice.timeframe });
  if (choice.versionId !== null) query.set("version_id", choice.versionId);
  return apiRequest<FlowFigures>(`${figures(instrumentId, replay)}/analysis?${query.toString()}`, { signal });
}

/** Calls the AI provider and spends tokens. Nothing is stored. */
export const askAnalyst = (instrumentId: string, choice: AnalysisChoice, question: string, replay?: string) =>
  apiRequest<FlowAnalysis>(`${figures(instrumentId, replay)}/analysis`, {
    method: "POST", body: JSON.stringify({ timeframe: choice.timeframe, version_id: choice.versionId, question }),
  });
