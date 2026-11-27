import { apiRequest } from "./client";
import type { AlertStatus, AlertTestResponse } from "./types";

const BASE = "/api/v1/alerts";

export function getAlertStatus(): Promise<AlertStatus> {
  return apiRequest<AlertStatus>(`${BASE}/status`);
}

/** Sends one test alert on every configured channel and reports each result. */
export function sendTestAlert(): Promise<AlertTestResponse> {
  return apiRequest<AlertTestResponse>(`${BASE}/test`, { method: "POST" });
}
