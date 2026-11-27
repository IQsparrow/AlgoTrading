import type { UserRow } from "../api/users";

/** The server's minimum (docs/22 B-25); the server is still the judge. */
export const MIN_PASSWORD_LENGTH = 12;

export function emailProblem(email: string): string | null {
  const value = email.trim();
  if (value.length < 3 || !value.includes("@") || /\s/.test(value)) return "Enter an email such as name@example.com.";
  return null;
}

export function newPasswordProblem(password: string): string | null {
  return password.length < MIN_PASSWORD_LENGTH ? `Use at least ${MIN_PASSWORD_LENGTH} characters.` : null;
}

export interface PasswordForm {
  current: string;
  next: string;
  confirm: string;
}

export function passwordFormProblems(form: PasswordForm): Partial<Record<keyof PasswordForm, string>> {
  const problems: Partial<Record<keyof PasswordForm, string>> = {};
  if (form.current === "") problems.current = "Enter your current password.";
  const weak = newPasswordProblem(form.next);
  if (weak) problems.next = weak;
  else if (form.next === form.current) problems.next = "Choose a password different from the current one.";
  if (form.confirm !== form.next) problems.confirm = "The two passwords do not match.";
  return problems;
}

/** Your own row is read-only here so an owner cannot lock themselves out; the server also protects the last active owner. */
export function isSelf(user: Pick<UserRow, "id">, meId: string | null): boolean {
  return meId !== null && user.id === meId;
}

export function sortUsers(users: UserRow[]): UserRow[] {
  return [...users].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.email.localeCompare(b.email));
}
