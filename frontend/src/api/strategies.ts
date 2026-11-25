import { apiRequest } from "./client";
import type {
  SignalsResponse,
  StrategySummary,
  StrategyTemplate,
  StrategyVersion,
  ValidationResult,
} from "./types";

export function listTemplates(): Promise<StrategyTemplate[]> {
  return apiRequest<StrategyTemplate[]>("/api/v1/strategy-templates");
}

export function listStrategies(): Promise<StrategySummary[]> {
  return apiRequest<StrategySummary[]>("/api/v1/strategies");
}

export function createStrategy(name: string, description = ""): Promise<StrategySummary> {
  return apiRequest<StrategySummary>("/api/v1/strategies", {
    method: "POST",
    body: JSON.stringify({ name, description }),
  });
}

/** Validates a DSL without saving it. Returns path-addressed errors. */
export function validateDsl(dslJson: unknown): Promise<ValidationResult> {
  return apiRequest<ValidationResult>("/api/v1/strategies/validate", {
    method: "POST",
    body: JSON.stringify({ dsl_json: dslJson }),
  });
}

export function listVersions(strategyId: string): Promise<StrategyVersion[]> {
  return apiRequest<StrategyVersion[]>(`/api/v1/strategies/${strategyId}/versions`);
}

/** Saves an immutable version. The server rejects invalid DSL with 422 and path details. */
export function saveVersion(strategyId: string, dslJson: unknown): Promise<StrategyVersion> {
  return apiRequest<StrategyVersion>(`/api/v1/strategies/${strategyId}/versions`, {
    method: "POST",
    body: JSON.stringify({ dsl_json: dslJson }),
  });
}

/**
 * Signals for one version on one instrument. `toIso` is the replay cursor (last bar included),
 * so the server never evaluates bars after it.
 */
export function fetchSignals(
  strategyId: string,
  versionInt: number,
  instrumentId: string,
  toIso?: string,
): Promise<SignalsResponse> {
  const params = new URLSearchParams({ instrument_id: instrumentId });
  if (toIso) {
    params.set("to", toIso);
  }
  return apiRequest<SignalsResponse>(
    `/api/v1/strategies/${strategyId}/versions/${versionInt}/signals?${params.toString()}`,
  );
}
