// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as ai from "../../api/ai";
import { ApiError } from "../../api/client";
import * as paper from "../../api/paper";
import * as api from "../../api/telegram";
import type { TelegramConnection, TelegramReader, TelegramStatus } from "../../api/telegram";
import { TelegramSection } from "./TelegramSection";

vi.mock("../../api/telegram", () => ({
  listTelegramReaders: vi.fn(), getTelegramStatus: vi.fn(), saveTelegramConnection: vi.fn(), deleteTelegramConnection: vi.fn(), checkTelegramConnection: vi.fn(),
  listTelegramChats: vi.fn(), listTelegramLinks: vi.fn(), createTelegramLink: vi.fn(), updateTelegramLink: vi.fn(), deleteTelegramLink: vi.fn(),
  listTelegramMessages: vi.fn(), testTelegramParse: vi.fn(), getTelegramLogin: vi.fn(), startTelegramLogin: vi.fn(), submitTelegramLoginCode: vi.fn(),
  submitTelegramLoginPassword: vi.fn(), cancelTelegramLogin: vi.fn(), loadTelegramAccountChats: vi.fn(),
}));
vi.mock("../../api/paper", () => ({ listAccounts: vi.fn(), listDeployments: vi.fn() }));
vi.mock("../../api/ai", () => ({ getAiUsage: vi.fn() }));

const WARNING = "This logs the app in as your own Telegram account and stores the session (encrypted).";
const bot: TelegramReader = {
  id: "bot_api", name: "Telegram bot", reads: "Groups and channels the bot was added to.", notes: "It cannot read a channel you only follow.", interactive_login: false, docs_url: null,
  fields: [{ name: "bot_token", label: "Bot token", secret: true, required: true, help: "From @BotFather." }],
};
const account: TelegramReader = {
  id: "user_account", name: "Telegram account (your own login)", reads: "Groups and channels your account can read.", notes: "You log in yourself.", interactive_login: true,
  docs_url: "https://my.telegram.org", linked_chats_only: true, max_linked_chats: 10, min_poll_seconds: 30, warning: WARNING,
  fields: [{ name: "api_id", label: "API id", secret: true, required: true, help: "A number." }, { name: "api_hash", label: "API hash", secret: true, required: true, help: "32 characters." }, { name: "phone", label: "Phone number", secret: true, required: true, help: "With the country code." }],
};
const idle = { enabled: true, pending: false, step: null, expires_in_seconds: 0, tries_left: 0, next_code_request_in_seconds: 0 };
const accountConnection: TelegramConnection = {
  id: "c1", reader_id: "user_account", reader_name: "Telegram account (your own login)", account_key: "u:1", account_name: "Spare account", secrets_set: ["api_hash", "api_id"], secrets_readable: true,
  state: "ok", last_error: null, last_poll_at: null, last_ok_at: null, retry_at: null, created_at: "", updated_at: "", interactive_login: true, reader_enabled: true,
};
const botConnection: TelegramConnection = { ...accountConnection, id: "c2", reader_id: "bot_api", reader_name: "Telegram bot", account_name: "@signals_bot", secrets_set: ["bot_token"], interactive_login: false };
const status = (over: Partial<TelegramStatus> = {}): TelegramStatus => ({
  enabled: true, poll_seconds: 5, max_message_age_seconds: 120, poller: { running: true, owns_lock: true, last_run_at: null, last_error: null },
  connection: null, links: { total: 0, enabled: 0 }, log_retention: { days: 14, rows: 5000 }, user_reader_enabled: true, user_poll_seconds: 30, login: idle, ...over,
});

function setup(over: { readers?: TelegramReader[]; status?: TelegramStatus } = {}) {
  vi.mocked(api.getTelegramStatus).mockResolvedValue(over.status ?? status());
  vi.mocked(api.listTelegramReaders).mockResolvedValue({ items: over.readers ?? [bot, account] });
  vi.mocked(api.listTelegramLinks).mockResolvedValue({ items: [] });
  vi.mocked(api.listTelegramChats).mockResolvedValue({ items: [] });
  vi.mocked(api.getTelegramLogin).mockResolvedValue(idle);
  vi.mocked(ai.getAiUsage).mockResolvedValue({ configured: false } as never);
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Paper 1" }] as never);
  vi.mocked(paper.listDeployments).mockResolvedValue([{ id: "d1", mode: "paper", signal_source: "external", instrument: { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null } }] as never);
}

beforeEach(() => setup());
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); window.localStorage.clear(); window.sessionStorage.clear(); });

const btn = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("Telegram account reader: when it is offered", () => {
  it("is not offered, and nothing about it is shown, when the API lists only the bot reader (server switch off)", async () => {
    setup({ readers: [bot], status: status({ user_reader_enabled: false }) });
    render(<TelegramSection />);
    await screen.findByLabelText("Bot token");
    expect(screen.queryByLabelText("Reader")).toBeNull();
    expect(screen.queryByText(/Recommended/)).toBeNull();
    expect(screen.queryByRole("group", { name: "Telegram account login" })).toBeNull();
    expect(screen.queryByText(/Telegram account \(your own login\)/)).toBeNull();
    expect(screen.getByRole("heading", { name: "Connect a bot" })).toBeTruthy();
    expect(api.getTelegramLogin).not.toHaveBeenCalled();
  });

  it("offers a choice when both are listed, with the bot reader the default and labelled Recommended", async () => {
    render(<TelegramSection />);
    const select = (await screen.findByLabelText("Reader")) as HTMLSelectElement;
    expect([...select.options].map((o) => o.textContent)).toEqual(["Telegram bot (Recommended)", "Telegram account (your own login)"]);
    expect(select.value).toBe("bot_api");
    expect(screen.getByLabelText("Bot token")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Telegram account login" })).toBeNull();
    expect(api.getTelegramLogin).not.toHaveBeenCalled();
  });

  it("shows the warning first when the account reader is chosen, and the login form stays off until the tick", async () => {
    render(<TelegramSection />);
    fireEvent.change(await screen.findByLabelText("Reader"), { target: { value: "user_account" } });
    const group = await screen.findByRole("group", { name: "Telegram account login" });
    expect(within(group).getByText(WARNING)).toBeTruthy();
    expect(screen.queryByLabelText("Bot token")).toBeNull();
    await waitFor(() => expect(api.getTelegramLogin).toHaveBeenCalledTimes(1));
    expect(btn("Send code").disabled).toBe(true);
  });
});

describe("Telegram account reader: the connection", () => {
  it("shows a logged-in account with Check, Log in again and Delete, and no token wording", async () => {
    setup({ status: status({ connection: accountConnection }) });
    render(<TelegramSection />);
    await screen.findByText("Logged in");
    expect(screen.getByText("Spare account")).toBeTruthy();
    expect(screen.queryByText("Token saved")).toBeNull();
    expect(screen.queryByLabelText("Reader")).toBeNull();
    fireEvent.click(btn("Log in again"));
    expect(await screen.findByRole("group", { name: "Telegram account login" })).toBeTruthy();
    fireEvent.click(btn("Cancel"));
    expect(await screen.findByText("Logged in")).toBeTruthy();
  });

  it("shows last_error as plain text with a Log in again button when the session was revoked, and keeps the links", async () => {
    setup({ status: status({ connection: { ...accountConnection, state: "unauthorized", last_error: "Session <b>revoked</b> by Telegram" } }) });
    render(<TelegramSection />);
    const banner = await screen.findByText(/Telegram ended this login/);
    expect(banner.textContent).toContain("Session <b>revoked</b> by Telegram");
    expect(banner.textContent).toContain("your links are kept");
    expect(document.querySelector("b")).toBeNull();
    expect(btn("Log in again")).toBeTruthy();
  });

  it("says Switched off by the owner, and offers no login and no Log in again, when the reader is off", async () => {
    setup({ readers: [bot], status: status({ connection: { ...accountConnection, reader_enabled: false }, user_reader_enabled: false }) });
    render(<TelegramSection />);
    expect(await screen.findByText("Switched off by the owner")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Log in again" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Telegram account login" })).toBeNull();
    expect((btn("Check")).disabled).toBe(true);
    expect(btn("Delete connection").disabled).toBe(false);
  });

  it("adds the Devices sentence to the delete confirm for an account login, and not for a bot", async () => {
    vi.mocked(api.deleteTelegramConnection).mockResolvedValue(null);
    setup({ status: status({ connection: accountConnection }) });
    const first = render(<TelegramSection />);
    await screen.findByText("Logged in");
    fireEvent.click(btn("Delete connection"));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/This also logs the app out of your Telegram account\. Check Telegram → Settings → Devices afterwards\./)).toBeTruthy();
    expect(dialog.getByText(/links, the chats seen and the message log are deleted too/)).toBeTruthy();
    fireEvent.click(dialog.getByRole("button", { name: "Delete connection" }));
    await waitFor(() => expect(api.deleteTelegramConnection).toHaveBeenCalledTimes(1));
    first.unmount();
    cleanup();

    setup({ status: status({ connection: botConnection }) });
    render(<TelegramSection />);
    await screen.findByText("Token saved");
    fireEvent.click(btn("Delete connection"));
    expect(within(await screen.findByRole("dialog")).queryByText(/Devices/)).toBeNull();
  });

  it("finishes a login by refreshing the connection and saying so", async () => {
    vi.mocked(api.startTelegramLogin).mockResolvedValue({ ...idle, pending: true, step: "code", expires_in_seconds: 300, tries_left: 3 });
    vi.mocked(api.submitTelegramLoginCode).mockResolvedValue({ ...idle, step: "done", connection: accountConnection });
    render(<TelegramSection />);
    fireEvent.change(await screen.findByLabelText("Reader"), { target: { value: "user_account" } });
    await screen.findByRole("form", { name: "Start the Telegram login" });
    fireEvent.click(screen.getByLabelText(/I have read this/));
    fireEvent.change(screen.getByLabelText("API id"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("API hash"), { target: { value: "a".repeat(32) } });
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "+911234567890" } });
    vi.mocked(api.getTelegramStatus).mockResolvedValue(status({ connection: accountConnection }));
    fireEvent.click(btn("Send code"));
    await screen.findByRole("form", { name: "Confirm the Telegram code" });
    fireEvent.change(screen.getByLabelText("Login code"), { target: { value: "12345" } });
    fireEvent.click(btn("Confirm"));
    expect(await screen.findByText("Logged in.")).toBeTruthy();
    expect(await screen.findByText("Spare account")).toBeTruthy();
    expect(screen.queryByRole("group", { name: "Telegram account login" })).toBeNull();
  });
});

describe("Telegram account reader: Load my chats", () => {
  const chats = [
    { chat_id: -1001, title: "Nifty calls", kind: "channel", linked: false },
    { chat_id: -1002, title: "Already here", kind: "group", linked: true },
    { chat_id: -1003, title: "<b>Bold</b> signals", kind: "channel", linked: false },
  ];

  async function openLinkForm() {
    setup({ status: status({ connection: accountConnection }) });
    render(<TelegramSection />);
    await screen.findByText("Logged in");
    await waitFor(() => expect(btn("Link a chat").disabled).toBe(false));
    fireEvent.click(btn("Link a chat"));
    return within(await screen.findByRole("form", { name: "Link settings" }));
  }

  it("loads nothing by itself, says only linked chats are read, and loads the list when asked", async () => {
    vi.mocked(api.loadTelegramAccountChats).mockResolvedValue({ items: chats });
    const form = await openLinkForm();
    expect(api.loadTelegramAccountChats).not.toHaveBeenCalled();
    expect(form.getByText(/Only the chats you link are read\. The app never sends, joins, leaves or marks anything read\. At most 10 chats\./)).toBeTruthy();
    expect((form.getByLabelText("Chat") as HTMLSelectElement).value).toBe("__type__");
    fireEvent.click(form.getByRole("button", { name: "Load my chats" }));
    await waitFor(() => expect(api.loadTelegramAccountChats).toHaveBeenCalledTimes(1));
    const select = (await form.findByLabelText("Chat")) as HTMLSelectElement;
    await waitFor(() => expect([...select.options].map((o) => o.textContent)).toEqual([
      "Nifty calls · channel", "Already here · group · already linked", "<b>Bold</b> signals · channel", "Type a chat id",
    ]));
    expect(select.value).toBe("-1001");
    expect(select.options[1]?.disabled).toBe(true);
    expect(document.querySelector("b")).toBeNull();
    expect(form.getByText(/Private chats are never listed/)).toBeTruthy();
  });

  it("says when the account has no group or channel", async () => {
    vi.mocked(api.loadTelegramAccountChats).mockResolvedValue({ items: [] });
    const form = await openLinkForm();
    fireEvent.click(form.getByRole("button", { name: "Load my chats" }));
    expect(await form.findByText(/No groups or channels were found/)).toBeTruthy();
  });

  it("shows Telegram's wait as sent, disables the button for that time, and does not retry by itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api.loadTelegramAccountChats).mockRejectedValue(new ApiError(429, "TELEGRAM_WAIT", "Wait a few seconds before loading the chats again.", { retry_after_seconds: 2 }));
    setup({ status: status({ connection: accountConnection }) });
    render(<TelegramSection />);
    await screen.findByText("Logged in");
    await waitFor(() => expect(btn("Link a chat").disabled).toBe(false));
    fireEvent.click(btn("Link a chat"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    fireEvent.click(form.getByRole("button", { name: "Load my chats" }));
    expect(await form.findByText("Wait a few seconds before loading the chats again.")).toBeTruthy();
    expect((form.getByRole("button", { name: "Load my chats" }) as HTMLButtonElement).disabled).toBe(true);
    expect(form.getByText(/load the list again in 0:02/)).toBeTruthy();
    for (let i = 0; i < 3; i += 1) await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    await waitFor(() => expect((form.getByRole("button", { name: "Load my chats" }) as HTMLButtonElement).disabled).toBe(false));
    expect(api.loadTelegramAccountChats).toHaveBeenCalledTimes(1);
  });

  it("shows a load failure as sent", async () => {
    vi.mocked(api.loadTelegramAccountChats).mockRejectedValue(new ApiError(502, "TELEGRAM_UNAVAILABLE", "Telegram could not be reached."));
    const form = await openLinkForm();
    fireEvent.click(form.getByRole("button", { name: "Load my chats" }));
    expect(await form.findByText("Telegram could not be reached.")).toBeTruthy();
  });

  it("does not show the load button for a bot connection", async () => {
    setup({ status: status({ connection: botConnection }) });
    render(<TelegramSection />);
    await screen.findByText("Token saved");
    await waitFor(() => expect(btn("Link a chat").disabled).toBe(false));
    fireEvent.click(btn("Link a chat"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    expect(form.queryByRole("button", { name: "Load my chats" })).toBeNull();
  });
});
