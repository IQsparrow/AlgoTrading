import { apiRequest } from "./client";

export type UserRole = "owner" | "member";

export interface UserRow {
  id: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

const BASE = "/api/v1/users";

export const listUsers = (): Promise<{ items: UserRow[] }> => apiRequest(BASE);

export const createUser = (body: { email: string; password: string; role: UserRole }): Promise<UserRow> =>
  apiRequest(BASE, { method: "POST", body: JSON.stringify(body) });

export const updateUser = (id: string, body: { role?: UserRole; is_active?: boolean; password?: string }): Promise<UserRow> =>
  apiRequest(`${BASE}/${id}`, { method: "PATCH", body: JSON.stringify(body) });
