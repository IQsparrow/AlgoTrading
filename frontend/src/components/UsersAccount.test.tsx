// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as authApi from "../api/auth";
import { ApiError } from "../api/client";
import * as usersApi from "../api/users";
import type { UserRow } from "../api/users";
import { AccountScreen } from "./AccountScreen";
import { UsersScreen } from "./UsersScreen";

vi.mock("../api/users", () => ({ listUsers: vi.fn(), createUser: vi.fn(), updateUser: vi.fn() }));
vi.mock("../api/auth", () => ({ changePassword: vi.fn(), getMe: vi.fn() }));

const owner: UserRow = { id: "u1", email: "owner@local", role: "owner", is_active: true, created_at: "2026-01-01T00:00:00Z" };
const member: UserRow = { id: "u2", email: "m@local", role: "member", is_active: true, created_at: "2026-02-01T00:00:00Z" };

beforeEach(() => {
  vi.mocked(usersApi.listUsers).mockResolvedValue({ items: [member, owner] });
  window.localStorage.clear();
});
afterEach(() => { cleanup(); vi.resetAllMocks(); document.documentElement.removeAttribute("data-theme"); });

describe("Users", () => {
  it("lists users oldest first, marks you, and locks your own role and switch", async () => {
    render(<UsersScreen role="owner" meId="u1" />);
    const table = await screen.findByRole("region", { name: "Users" });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]!.textContent).toContain("owner@local");
    expect(within(table).getByText("You")).toBeTruthy();
    expect((screen.getByLabelText("Role for owner@local") as HTMLSelectElement).disabled).toBe(true);
    expect((screen.getByLabelText("Active owner@local") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Role for m@local") as HTMLSelectElement).disabled).toBe(false);
  });

  it("changes a role and the active switch, and shows a server refusal", async () => {
    vi.mocked(usersApi.updateUser).mockResolvedValueOnce({ ...member, role: "owner" }).mockResolvedValueOnce({ ...member, role: "owner", is_active: false });
    render(<UsersScreen role="owner" meId="u1" />);
    await screen.findByText("m@local");
    fireEvent.change(screen.getByLabelText("Role for m@local"), { target: { value: "owner" } });
    await waitFor(() => expect(usersApi.updateUser).toHaveBeenCalledWith("u2", { role: "owner" }));
    fireEvent.click(screen.getByLabelText("Active m@local"));
    await waitFor(() => expect(usersApi.updateUser).toHaveBeenLastCalledWith("u2", { is_active: false }));
    expect(await screen.findByText(/m@local is switched off/)).toBeTruthy();
    vi.mocked(usersApi.updateUser).mockRejectedValueOnce(new ApiError(422, "VALIDATION_ERROR", "the last active owner cannot be demoted or switched off"));
    fireEvent.click(screen.getByLabelText("Active m@local"));
    expect(await screen.findByText(/last active owner cannot be demoted/)).toBeTruthy();
  });

  it("adds a user only with a valid email and a 12-character password", async () => {
    vi.mocked(usersApi.createUser).mockResolvedValue({ ...member, id: "u3", email: "new@local" });
    render(<UsersScreen role="owner" meId="u1" />);
    await screen.findByText("m@local");
    fireEvent.click(screen.getByRole("button", { name: "Add user" }));
    const form = await screen.findByRole("form", { name: "Add user" });
    fireEvent.change(within(form).getByLabelText("Email"), { target: { value: "bad" } });
    fireEvent.change(within(form).getByLabelText("Password"), { target: { value: "short" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add user" }));
    expect(await within(form).findByText("Use at least 12 characters.")).toBeTruthy();
    expect(usersApi.createUser).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText("Email"), { target: { value: "new@local" } });
    fireEvent.change(within(form).getByLabelText("Password"), { target: { value: "a-long-password-1" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add user" }));
    await waitFor(() => expect(usersApi.createUser).toHaveBeenCalledWith({ email: "new@local", password: "a-long-password-1", role: "member" }));
  });

  it("says Owner only to a member and never calls the API, also on a 403", async () => {
    render(<UsersScreen role="member" meId="u2" />);
    expect(screen.getByText(/Owner only/)).toBeTruthy();
    expect(usersApi.listUsers).not.toHaveBeenCalled();
    cleanup();
    vi.mocked(usersApi.listUsers).mockRejectedValue(new ApiError(403, "FORBIDDEN", "owner only"));
    render(<UsersScreen role="owner" meId="u1" />);
    expect(await screen.findByText(/Owner only. The server refused/)).toBeTruthy();
  });

  it("shows an error with Retry", async () => {
    vi.mocked(usersApi.listUsers).mockRejectedValueOnce(new Error("users down"));
    render(<UsersScreen role="owner" meId="u1" />);
    expect(await screen.findByText("users down")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("m@local")).toBeTruthy();
  });
});

describe("Reset password", () => {
  it("disables it on your own row, asks in a dialog, and sends only the password on confirm", async () => {
    vi.mocked(usersApi.updateUser).mockResolvedValue(member);
    render(<UsersScreen role="owner" meId="u1" />);
    await screen.findByText("m@local");
    const buttons = screen.getAllByRole("button", { name: "Reset password" }) as HTMLButtonElement[];
    expect(buttons[0]!.disabled).toBe(true); // owner@local is the first row (oldest first)
    fireEvent.click(buttons[1]!);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Reset password for m@local")).toBeTruthy();
    expect(within(dialog).getByText(/current password stops working at once/)).toBeTruthy();
    const confirm = within(dialog).getAllByRole("button", { name: "Reset password" })[0] as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(dialog).getByLabelText("New password"), { target: { value: "short" } });
    expect(within(dialog).getByText("Use at least 12 characters.")).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText("New password"), { target: { value: "a-new-password-12" } });
    fireEvent.change(within(dialog).getByLabelText("Repeat new password"), { target: { value: "different-12345" } });
    expect(within(dialog).getByText("The two passwords do not match.")).toBeTruthy();
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(dialog).getByLabelText("Repeat new password"), { target: { value: "a-new-password-12" } });
    expect(confirm.disabled).toBe(false);
    expect(usersApi.updateUser).not.toHaveBeenCalled();
    fireEvent.click(confirm);
    await waitFor(() => expect(usersApi.updateUser).toHaveBeenCalledWith("u2", { password: "a-new-password-12" }));
    expect(await screen.findByText("Password reset for m@local.")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("cancel sends nothing, and a server refusal keeps the dialog open", async () => {
    vi.mocked(usersApi.updateUser).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "the password must be at least 12 characters"));
    render(<UsersScreen role="owner" meId="u1" />);
    await screen.findByText("m@local");
    fireEvent.click(screen.getAllByRole("button", { name: "Reset password" })[1]!);
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(usersApi.updateUser).not.toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Reset password" })[1]!);
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("New password"), { target: { value: "a-new-password-12" } });
    fireEvent.change(within(dialog).getByLabelText("Repeat new password"), { target: { value: "a-new-password-12" } });
    fireEvent.click(within(dialog).getAllByRole("button", { name: "Reset password" })[0]!);
    expect(await screen.findByText(/at least 12 characters/, { selector: "[role=alert], .ui-toast span" })).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("Account", () => {
  const me = { id: "u1", email: "owner@local", role: "owner" };

  it("changes the password only when valid, then clears the fields", async () => {
    vi.mocked(authApi.changePassword).mockResolvedValue(null);
    render(<AccountScreen user={me} />);
    expect(screen.getByText("owner@local")).toBeTruthy();
    const form = screen.getByRole("form", { name: "Change password" });
    fireEvent.change(within(form).getByLabelText("Current password"), { target: { value: "old-password-1" } });
    fireEvent.change(within(form).getByLabelText("New password"), { target: { value: "short" } });
    fireEvent.change(within(form).getByLabelText("Repeat new password"), { target: { value: "different" } });
    fireEvent.click(within(form).getByRole("button", { name: "Change password" }));
    expect(await within(form).findByText("Use at least 12 characters.")).toBeTruthy();
    expect(within(form).getByText("The two passwords do not match.")).toBeTruthy();
    expect(authApi.changePassword).not.toHaveBeenCalled();
    fireEvent.change(within(form).getByLabelText("New password"), { target: { value: "new-password-123" } });
    fireEvent.change(within(form).getByLabelText("Repeat new password"), { target: { value: "new-password-123" } });
    fireEvent.click(within(form).getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(authApi.changePassword).toHaveBeenCalledWith("old-password-1", "new-password-123"));
    expect(await screen.findByText("Password changed.")).toBeTruthy();
    expect((within(screen.getByRole("form", { name: "Change password" })).getByLabelText("Current password") as HTMLInputElement).value).toBe("");
  });

  it("shows the server's reason when the current password is wrong", async () => {
    vi.mocked(authApi.changePassword).mockRejectedValue(new ApiError(401, "UNAUTHORIZED", "current password is wrong"));
    render(<AccountScreen user={me} />);
    const form = screen.getByRole("form", { name: "Change password" });
    fireEvent.change(within(form).getByLabelText("Current password"), { target: { value: "wrong" } });
    fireEvent.change(within(form).getByLabelText("New password"), { target: { value: "new-password-123" } });
    fireEvent.change(within(form).getByLabelText("Repeat new password"), { target: { value: "new-password-123" } });
    fireEvent.click(within(form).getByRole("button", { name: "Change password" }));
    expect(await within(form).findByText("current password is wrong")).toBeTruthy();
  });

  it("toggles the theme, applies it and remembers it", () => {
    render(<AccountScreen user={null} />);
    expect(screen.getByText("Loading your profile...")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "light" } });
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem("algo.theme")).toBe("light");
    fireEvent.change(screen.getByLabelText("Theme"), { target: { value: "dark" } });
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });
});
