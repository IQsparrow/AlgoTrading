import { ApiError } from "../api/client";

export type SignInFailure = "credentials" | "network";

export const SESSION_ENDED_NOTICE = "Your session ended. Sign in again.";

const MESSAGES: Record<SignInFailure, string> = {
  credentials: "Could not sign in. Check the email and password.",
  network: "The server cannot be reached.",
};

/** A reply from the server below 500 means it answered and refused; anything else is unreachable. */
export function classifySignInError(err: unknown): SignInFailure {
  return err instanceof ApiError && err.status < 500 ? "credentials" : "network";
}

/** Never says whether the email or the password was wrong. */
export function signInMessage(failure: SignInFailure): string {
  return MESSAGES[failure];
}

export type ServerState = "checking" | "ok" | "unreachable";

export function serverLine(state: ServerState): string {
  switch (state) {
    case "ok":
      return "Server reachable";
    case "unreachable":
      return "Server not reachable";
    default:
      return "Checking server...";
  }
}

export function canSubmit(email: string, password: string, busy: boolean): boolean {
  return !busy && email.trim() !== "" && password !== "";
}
