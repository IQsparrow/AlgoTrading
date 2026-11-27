import { apiRequest } from "./client";

export interface AuthUser {
  id: string;
  email: string;
  role: string;
}

export function getMe(): Promise<AuthUser> {
  return apiRequest<AuthUser>("/api/v1/auth/me");
}
