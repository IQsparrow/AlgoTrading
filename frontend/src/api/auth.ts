import { apiRequest } from "./client";

export interface AuthUser {
  id: string;
  email: string;
  role: string;
}

export function getMe(): Promise<AuthUser> {
  return apiRequest<AuthUser>("/api/v1/auth/me");
}

/** 204 on success; a wrong current password or a weak new one comes back as an ApiError. */
export function changePassword(currentPassword: string, newPassword: string): Promise<null> {
  return apiRequest<null>("/api/v1/auth/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}
