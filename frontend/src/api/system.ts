import { apiRequest } from "./client";

const BASE = "/api/v1/system";

export interface GlobalKillSwitch {
  enabled: boolean;
}

/** One switch for every paper account of the user (D79). Exits still run. */
export function getGlobalKillSwitch(): Promise<GlobalKillSwitch> {
  return apiRequest<GlobalKillSwitch>(`${BASE}/kill-switch`);
}

export function setGlobalKillSwitch(enabled: boolean): Promise<GlobalKillSwitch> {
  return apiRequest<GlobalKillSwitch>(`${BASE}/kill-switch`, {
    method: "PUT",
    body: JSON.stringify({ enabled }),
  });
}
