// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import * as api from "../../api/telegram";
import type { TelegramLogin, TelegramReader } from "../../api/telegram";
import { AccountLogin } from "./AccountLogin";

vi.mock("../../api/telegram", () => ({
  getTelegramLogin: vi.fn(), startTelegramLogin: vi.fn(), submitTelegramLoginCode: vi.fn(), submitTelegramLoginPassword: vi.fn(), cancelTelegramLogin: vi.fn(),
}));

const WARNING = "This logs the app in as your own Telegram account and stores the session (encrypted). The session gives access to your whole account: every chat, not only the ones you link. Automated reading with a personal account may breach Telegram's terms of service and can get the account limited or banned. Reading or acting on someone else's paid signal channel may breach that channel's terms. Use the bot reader where it is enough, and use a separate Telegram account for this one, not your main account.";
const API_ID = "12345678";
const API_HASH = "0123456789abcdef0123456789abcdef";
const PHONE = "+911234567890";
const CODE = "48213";
const PASSWORD = "hunter2-two-step";
const SECRETS = [API_ID, API_HASH, PHONE, CODE, PASSWORD];

const reader: TelegramReader = {
  id: "user_account", name: "Telegram account (your own login)", reads: "Groups and channels your account can read.", notes: "You log in yourself.", interactive_login: true,
  docs_url: "https://my.telegram.org", linked_chats_only: true, max_linked_chats: 10, min_poll_seconds: 30, warning: WARNING,
  fields: [
    { name: "api_id", label: "API id", secret: true, required: true, help: "A number from my.telegram.org." },
    { name: "api_hash", label: "API hash", secret: true, required: true, help: "32 characters from my.telegram.org." },
    { name: "phone", label: "Phone number", secret: true, required: true, help: "With the country code." },
  ],
};
const idle: TelegramLogin = { enabled: true, pending: false, step: null, expires_in_seconds: 0, tries_left: 0, next_code_request_in_seconds: 0 };
const waiting = (step: "code" | "password", over: Partial<TelegramLogin> = {}): TelegramLogin => ({ enabled: true, pending: true, step, expires_in_seconds: 300, tries_left: 3, next_code_request_in_seconds: 0, ...over });
const connection = { id: "c1", reader_id: "user_account", reader_name: "Telegram account", account_key: "u:1", account_name: "Spare account", secrets_set: ["api_hash", "api_id"], secrets_readable: true, state: "ok", last_error: null, last_poll_at: null, last_ok_at: null, retry_at: null, created_at: "", updated_at: "" };

const onLoggedIn = vi.fn();
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const button = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

/** One whole second at a time: each tick is scheduled after the render that follows the last one. */
async function tick(seconds: number) {
  for (let i = 0; i < seconds; i += 1) await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
}

/** No secret is in the markup, in any input, in browser storage or in the URL. */
function expectNoSecrets() {
  for (const secret of SECRETS) {
    expect(document.body.innerHTML).not.toContain(secret);
    expect(JSON.stringify({ ...window.localStorage })).not.toContain(secret);
    expect(JSON.stringify({ ...window.sessionStorage })).not.toContain(secret);
    expect(window.location.href).not.toContain(secret);
  }
  for (const input of Array.from(document.querySelectorAll("input"))) {
    if (input.type !== "checkbox") expect(input.value).toBe("");
  }
}

async function open(login: TelegramLogin = idle) {
  vi.mocked(api.getTelegramLogin).mockResolvedValue(login);
  render(<AccountLogin reader={reader} onLoggedIn={onLoggedIn} />);
  await waitFor(() => expect(screen.queryByText(/Checking where your login stands/)).toBeNull());
}
async function startToCode() {
  vi.mocked(api.startTelegramLogin).mockResolvedValue(waiting("code"));
  fireEvent.click(screen.getByLabelText(/I have read this and I am using an account I can afford to lose/));
  type("API id", API_ID); type("API hash", API_HASH); type("Phone number", PHONE);
  click("Send code");
  await screen.findByRole("form", { name: "Confirm the Telegram code" });
}

beforeEach(() => { onLoggedIn.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); window.sessionStorage.clear(); });

describe("Telegram account login: the warning", () => {
  it("shows the warning word for word before anything else, and keeps the form off until it is ticked", async () => {
    await open();
    const group = screen.getByRole("group", { name: "Telegram account login" });
    expect(group.firstElementChild?.textContent).toBe(WARNING);
    expect(within(group).getByText(WARNING).closest(".banner-danger")).toBeTruthy();
    expect(within(group).getByText(/docs\/27_TELEGRAM_SIGNALS\.md, section 9\.3/)).toBeTruthy();
    const link = within(group).getByRole("link", { name: "my.telegram.org" }) as HTMLAnchorElement;
    expect(link.href).toBe("https://my.telegram.org/");
    expect(link.rel).toContain("noopener");
    for (const label of ["API id", "API hash", "Phone number"]) expect((screen.getByLabelText(label) as HTMLInputElement).disabled).toBe(true);
    expect(button("Send code").disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/I have read this/));
    for (const label of ["API id", "API hash", "Phone number"]) expect((screen.getByLabelText(label) as HTMLInputElement).disabled).toBe(false);
    expect(button("Send code").disabled).toBe(false);
  });

  it("hides the key fields as password inputs", async () => {
    await open();
    for (const label of ["API id", "API hash", "Phone number"]) expect((screen.getByLabelText(label) as HTMLInputElement).type).toBe("password");
  });

  it("offers no link when the API gives no https address", async () => {
    vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
    render(<AccountLogin reader={{ ...reader, docs_url: "javascript:alert(1)" }} onLoggedIn={onLoggedIn} />);
    await screen.findByRole("form", { name: "Start the Telegram login" });
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("Telegram account login: step 1, API id, hash and phone", () => {
  it("asks for each value before sending, and sends nothing when one is empty", async () => {
    await open();
    fireEvent.click(screen.getByLabelText(/I have read this/));
    type("API id", API_ID);
    click("Send code");
    expect(await screen.findByText("API hash is required.")).toBeTruthy();
    expect(api.startTelegramLogin).not.toHaveBeenCalled();
  });

  it("sends the three values as trimmed strings, clears every field, and moves to the code step", async () => {
    await open();
    vi.mocked(api.startTelegramLogin).mockResolvedValue(waiting("code"));
    fireEvent.click(screen.getByLabelText(/I have read this/));
    type("API id", ` ${API_ID} `); type("API hash", API_HASH); type("Phone number", PHONE);
    click("Send code");
    const form = await screen.findByRole("form", { name: "Confirm the Telegram code" });
    expect(api.startTelegramLogin).toHaveBeenCalledWith({ api_id: API_ID, api_hash: API_HASH, phone: PHONE });
    expect(within(form).getByText("Telegram sent a code to your Telegram app. Type it here.")).toBeTruthy();
    expect(within(form).getByText(/Expires in 5:00 · tries left 3/)).toBeTruthy();
    expect(screen.queryByLabelText("API hash")).toBeNull();
    expectNoSecrets();
  });

  it("clears every field when the server refuses, and shows its message as sent", async () => {
    await open();
    vi.mocked(api.startTelegramLogin).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "API hash is 32 letters and digits from my.telegram.org"));
    fireEvent.click(screen.getByLabelText(/I have read this/));
    type("API id", API_ID); type("API hash", "short"); type("Phone number", PHONE);
    click("Send code");
    expect(await screen.findByText("API hash is 32 letters and digits from my.telegram.org")).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText("API id") as HTMLInputElement).value).toBe(""));
    expectNoSecrets();
  });
});

describe("Telegram account login: step 2, the code", () => {
  it("sends the code, clears it, and finishes when no two-step password is needed", async () => {
    await open();
    await startToCode();
    vi.mocked(api.submitTelegramLoginCode).mockResolvedValue({ ...idle, step: "done", connection });
    type("Login code", CODE);
    click("Confirm");
    await waitFor(() => expect(onLoggedIn).toHaveBeenCalledTimes(1));
    expect(api.submitTelegramLoginCode).toHaveBeenCalledWith(CODE);
    expect(screen.queryByRole("form", { name: "Confirm the Telegram code" })).toBeNull();
    expectNoSecrets();
  });

  it("moves to the password step when two-step is on, and says the password is not stored", async () => {
    await open();
    await startToCode();
    vi.mocked(api.submitTelegramLoginCode).mockResolvedValue(waiting("password", { tries_left: 3 }));
    type("Login code", CODE);
    click("Confirm");
    const form = await screen.findByRole("form", { name: "Confirm the two-step password" });
    expect(within(form).getByText("Used once for this login. It is not stored.")).toBeTruthy();
    expect((within(form).getByLabelText("Two-step verification password") as HTMLInputElement).type).toBe("password");
    expectNoSecrets();
  });

  it("shows a wrong code as sent with the tries left, clears the field, and stays on the step", async () => {
    await open();
    await startToCode();
    vi.mocked(api.submitTelegramLoginCode).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "That code is not right.", { tries_left: 2 }));
    vi.mocked(api.getTelegramLogin).mockResolvedValue(waiting("code", { tries_left: 2 }));
    type("Login code", CODE);
    click("Confirm");
    expect(await screen.findByText("That code is not right. Tries left: 2.")).toBeTruthy();
    await waitFor(() => expect(screen.getByText(/tries left 2/)).toBeTruthy());
    expect((screen.getByLabelText("Login code") as HTMLInputElement).value).toBe("");
    expectNoSecrets();
  });

  it("says when the login expired on the server and goes back to the first step", async () => {
    await open();
    await startToCode();
    vi.mocked(api.submitTelegramLoginCode).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "The login expired or was not started. Start the login again."));
    vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
    type("Login code", CODE);
    click("Confirm");
    expect(await screen.findByText("The login expired or was not started. Start the login again.")).toBeTruthy();
    expect(await screen.findByRole("form", { name: "Start the Telegram login" })).toBeTruthy();
    expectNoSecrets();
  });

  it("counts down the 5 minutes and, at zero, asks to start again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.getTelegramLogin).mockResolvedValue(waiting("code", { expires_in_seconds: 3 }));
    render(<AccountLogin reader={reader} onLoggedIn={onLoggedIn} />);
    await screen.findByRole("form", { name: "Confirm the Telegram code" });
    expect(screen.getByText(/Expires in 0:03/)).toBeTruthy();
    await tick(4);
    expect(await screen.findByText("The login expired. Start again.")).toBeTruthy();
    expect(screen.getByRole("form", { name: "Start the Telegram login" })).toBeTruthy();
  });
});

describe("Telegram account login: step 3, the two-step password", () => {
  async function toPassword() {
    await open();
    await startToCode();
    vi.mocked(api.submitTelegramLoginCode).mockResolvedValue(waiting("password"));
    type("Login code", CODE);
    click("Confirm");
    await screen.findByRole("form", { name: "Confirm the two-step password" });
  }

  it("sends the password once, clears it, and finishes", async () => {
    await toPassword();
    vi.mocked(api.submitTelegramLoginPassword).mockResolvedValue({ ...idle, step: "done", connection });
    type("Two-step verification password", PASSWORD);
    click("Confirm");
    await waitFor(() => expect(onLoggedIn).toHaveBeenCalledTimes(1));
    expect(api.submitTelegramLoginPassword).toHaveBeenCalledWith(PASSWORD);
    expectNoSecrets();
  });

  it("shows a wrong password as sent and clears the field", async () => {
    await toPassword();
    vi.mocked(api.submitTelegramLoginPassword).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "That password is not right.", { tries_left: 1 }));
    vi.mocked(api.getTelegramLogin).mockResolvedValue(waiting("password", { tries_left: 1 }));
    type("Two-step verification password", PASSWORD);
    click("Confirm");
    expect(await screen.findByText("That password is not right. Tries left: 1.")).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText("Two-step verification password") as HTMLInputElement).value).toBe(""));
    expectNoSecrets();
  });
});

describe("Telegram account login: waits, switch and resuming", () => {
  it("shows Telegram's wait, disables the button until it passes, and never retries by itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
    render(<AccountLogin reader={reader} onLoggedIn={onLoggedIn} />);
    await screen.findByRole("form", { name: "Start the Telegram login" });
    vi.mocked(api.startTelegramLogin).mockRejectedValue(new ApiError(429, "TELEGRAM_WAIT", "Telegram asked you to wait 3 seconds.", { retry_after_seconds: 3 }));
    fireEvent.click(screen.getByLabelText(/I have read this/));
    type("API id", API_ID); type("API hash", API_HASH); type("Phone number", PHONE);
    click("Send code");
    expect(await screen.findByText("Telegram asked you to wait 3 seconds.")).toBeTruthy();
    expect(await screen.findByText(/You can ask for a code again in 0:03/)).toBeTruthy();
    expect(button("Send code").disabled).toBe(true);
    expectNoSecrets();
    await tick(4);
    await waitFor(() => expect(button("Send code").disabled).toBe(false));
    expect(api.startTelegramLogin).toHaveBeenCalledTimes(1);
  });

  it("shows the reader-off refusal as sent and clears the fields", async () => {
    await open();
    vi.mocked(api.startTelegramLogin).mockRejectedValue(new ApiError(409, "TELEGRAM_USER_READER_OFF", "The Telegram account reader is switched off on this server."));
    vi.mocked(api.getTelegramLogin).mockResolvedValue({ ...idle, enabled: false });
    fireEvent.click(screen.getByLabelText(/I have read this/));
    type("API id", API_ID); type("API hash", API_HASH); type("Phone number", PHONE);
    click("Send code");
    expect((await screen.findAllByText("The Telegram account reader is switched off on this server.")).length).toBeGreaterThan(0);
    expect(await screen.findByText(/switched off on the server, so a login cannot start/)).toBeTruthy();
    expect(screen.queryByRole("form", { name: "Start the Telegram login" })).toBeNull();
    expectNoSecrets();
  });

  it("shows no form at all when the login says the reader is off", async () => {
    await open({ ...idle, enabled: false });
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.getByText(/switched off on the server/)).toBeTruthy();
  });

  it("resumes at the waiting step on load, with no tick needed", async () => {
    await open(waiting("password", { expires_in_seconds: 120, tries_left: 2 }));
    expect(screen.getByRole("form", { name: "Confirm the two-step password" })).toBeTruthy();
    expect(screen.getByText(/Expires in 2:00 · tries left 2/)).toBeTruthy();
    expect(screen.queryByLabelText(/I have read this/)).toBeNull();
  });

  it("cancels a half-finished login and returns to the first step", async () => {
    await open();
    await startToCode();
    vi.mocked(api.cancelTelegramLogin).mockResolvedValue(null);
    vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
    click("Cancel login");
    expect(await screen.findByRole("form", { name: "Start the Telegram login" })).toBeTruthy();
    expect(api.cancelTelegramLogin).toHaveBeenCalledTimes(1);
    expectNoSecrets();
  });

  it("disables the first step while Telegram says a second code cannot be asked for yet", async () => {
    await open({ ...idle, next_code_request_in_seconds: 45 });
    fireEvent.click(screen.getByLabelText(/I have read this/));
    expect(screen.getByText(/You can ask for a code again in 0:45/)).toBeTruthy();
    expect(button("Send code").disabled).toBe(true);
  });

  it("lets a replacing user leave without logging in again", async () => {
    const onLeave = vi.fn();
    vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
    render(<AccountLogin reader={reader} onLoggedIn={onLoggedIn} onLeave={onLeave} />);
    await screen.findByRole("form", { name: "Start the Telegram login" });
    click("Cancel");
    expect(onLeave).toHaveBeenCalledTimes(1);
  });
});
