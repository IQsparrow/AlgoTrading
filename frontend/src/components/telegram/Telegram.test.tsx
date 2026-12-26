// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as ai from "../../api/ai";
import { ApiError } from "../../api/client";
import * as paper from "../../api/paper";
import * as mt5 from "../../api/mt5";
import * as api from "../../api/telegram";
import type { TelegramConnection, TelegramLink, TelegramStatus } from "../../api/telegram";
import { EMPTY_RULES } from "../../lib/telegram";
import { TelegramSection } from "./TelegramSection";

vi.mock("../../api/telegram", () => ({
  listTelegramReaders: vi.fn(), getTelegramStatus: vi.fn(), saveTelegramConnection: vi.fn(), deleteTelegramConnection: vi.fn(), checkTelegramConnection: vi.fn(),
  listTelegramChats: vi.fn(), listTelegramLinks: vi.fn(), createTelegramLink: vi.fn(), updateTelegramLink: vi.fn(), deleteTelegramLink: vi.fn(),
  listTelegramMessages: vi.fn(), testTelegramParse: vi.fn(),
}));
vi.mock("../../api/paper", () => ({ listAccounts: vi.fn(), listDeployments: vi.fn() }));
vi.mock("../../api/mt5", () => ({ listMt5Connections: vi.fn(), listMt5Deployments: vi.fn() }));
vi.mock("../../api/ai", () => ({ getAiUsage: vi.fn() }));

const SECRET = "123456:test-token-value";
const reader = {
  id: "bot_api", name: "Telegram bot", reads: "Groups and channels the bot was added to.", notes: "It cannot read a channel you only follow.", interactive_login: false, docs_url: null,
  fields: [{ name: "bot_token", label: "Bot token", secret: true, required: true, help: "From @BotFather." }],
};
const connection: TelegramConnection = {
  id: "c1", reader_id: "bot_api", reader_name: "Telegram bot", account_key: "bot:1", account_name: "@signals_bot", secrets_set: ["bot_token"], secrets_readable: true,
  state: "ok", last_error: null, last_poll_at: null, last_ok_at: null, retry_at: null, created_at: "", updated_at: "",
};
const status = (over: Partial<TelegramStatus> = {}): TelegramStatus => ({
  enabled: false, poll_seconds: 5, max_message_age_seconds: 120, poller: { running: false, owns_lock: false, last_run_at: null, last_error: null },
  connection: null, links: { total: 0, enabled: 0 }, log_retention: { days: 14, rows: 5000 }, ...over,
});
const link: TelegramLink = {
  id: "l1", chat_id: -1001, chat_title: "Nifty calls", deployment_id: "d1", mt5_deployment_id: null, target: "paper", label: "", enabled: false, status_note: null, created_at: "", updated_at: "",
  rules: { ...EMPTY_RULES, enter_long: ["buy"], exit: ["exit"] },
};

function setup(over: { status?: TelegramStatus; links?: TelegramLink[]; aiConfigured?: boolean; mt5Bots?: unknown[] } = {}) {
  vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: over.mt5Bots ? [{ id: "m1", label: "Demo account" }] : [] } as never);
  vi.mocked(mt5.listMt5Deployments).mockResolvedValue({ items: over.mt5Bots ?? [], bots_enabled: true } as never);
  vi.mocked(api.getTelegramStatus).mockResolvedValue(over.status ?? status());
  vi.mocked(api.listTelegramReaders).mockResolvedValue({ items: [reader] });
  vi.mocked(api.listTelegramLinks).mockResolvedValue({ items: over.links ?? [] });
  vi.mocked(api.listTelegramChats).mockResolvedValue({ items: [{ chat_id: -1001, title: "Nifty calls", kind: "channel", last_seen_at: null, links: 0 }] });
  vi.mocked(ai.getAiUsage).mockResolvedValue({ configured: over.aiConfigured ?? false } as never);
  vi.mocked(paper.listAccounts).mockResolvedValue([{ id: "a1", name: "Paper 1" }] as never);
  vi.mocked(paper.listDeployments).mockResolvedValue([
    { id: "d1", mode: "paper", signal_source: "external", instrument: { symbol: "NIFTY 50", segment: "IDX", expiry: null, strike: null, option_type: null } },
    { id: "d2", mode: "paper", signal_source: "rules", instrument: { symbol: "RELIANCE", segment: "EQ", expiry: null, strike: null, option_type: null } },
  ] as never);
}

beforeEach(() => setup());
afterEach(() => { cleanup(); vi.resetAllMocks(); window.localStorage.clear(); window.sessionStorage.clear(); });

const btn = (name: string | RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("Telegram signals", () => {
  it("says paper only, that the reader is off, and offers the token form when nothing is connected", async () => {
    render(<TelegramSection />);
    expect(await screen.findByText(/The reader is off, so no messages arrive/)).toBeTruthy();
    expect(screen.getByText("PAPER · DEMO")).toBeTruthy();
    expect(screen.getByText(/every risk check still applies/)).toBeTruthy();
    expect(screen.getByText("Reader off — the owner turns it on in .env")).toBeTruthy();
    const field = (await screen.findByLabelText("Bot token")) as HTMLInputElement;
    expect(field.type).toBe("password");
    expect(field.value).toBe("");
    expect(screen.getByText(/It cannot read a channel you only follow/)).toBeTruthy();
    expect(btn("Link a chat").disabled).toBe(true);
    expect(await screen.findByText("No chats linked yet.")).toBeTruthy();
  });

  it("saves the token write-only and keeps it out of the page and the browser stores", async () => {
    vi.mocked(api.saveTelegramConnection).mockResolvedValue({ connection });
    render(<TelegramSection />);
    const field = (await screen.findByLabelText("Bot token")) as HTMLInputElement;
    fireEvent.click(btn("Save token"));
    expect(await screen.findByText("Bot token is required.")).toBeTruthy();
    expect(api.saveTelegramConnection).not.toHaveBeenCalled();

    vi.mocked(api.getTelegramStatus).mockResolvedValue(status({ connection }));
    fireEvent.change(field, { target: { value: ` ${SECRET} ` } });
    fireEvent.click(btn("Save token"));
    expect(await screen.findByText("Token saved")).toBeTruthy();
    expect(api.saveTelegramConnection).toHaveBeenCalledWith("bot_api", { bot_token: SECRET });
    expect(screen.queryByLabelText("Bot token")).toBeNull();
    expect(document.body.innerHTML).not.toContain(SECRET);
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain(SECRET);
    expect(screen.getByText("@signals_bot")).toBeTruthy();
  });

  it("clears the field when the server refuses the token", async () => {
    vi.mocked(api.saveTelegramConnection).mockRejectedValue(new ApiError(422, "VALIDATION_ERROR", "That does not look like a bot token."));
    render(<TelegramSection />);
    fireEvent.change(await screen.findByLabelText("Bot token"), { target: { value: SECRET } });
    fireEvent.click(btn("Save token"));
    expect(await screen.findByText("That does not look like a bot token.")).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText("Bot token") as HTMLInputElement).value).toBe(""));
    expect(document.body.innerHTML).not.toContain(SECRET);
  });

  it("checks, replaces and deletes a connection, with the consequence spelled out", async () => {
    setup({ status: status({ enabled: true, connection, poller: { running: true, owns_lock: true, last_run_at: null, last_error: null } }) });
    vi.mocked(api.checkTelegramConnection).mockResolvedValue({ ok: true, message: "", account_name: "@signals_bot" });
    vi.mocked(api.deleteTelegramConnection).mockResolvedValue(null);
    render(<TelegramSection />);
    await screen.findByText("Token saved");
    expect(screen.getByText("Reader running · nothing read yet")).toBeTruthy();
    fireEvent.click(btn("Check"));
    expect(await screen.findByText("Telegram answered: @signals_bot.")).toBeTruthy();

    fireEvent.click(btn("Replace token"));
    expect(((await screen.findByLabelText("Bot token")) as HTMLInputElement).value).toBe("");
    fireEvent.click(btn("Cancel"));

    fireEvent.click(btn("Delete connection"));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/links, the chats seen and the message log are deleted too/)).toBeTruthy();
    fireEvent.click(dialog.getByRole("button", { name: "Delete connection" }));
    await waitFor(() => expect(api.deleteTelegramConnection).toHaveBeenCalledTimes(1));
  });

  it("shows why an unhealthy connection is not reading", async () => {
    setup({ status: status({ enabled: true, connection: { ...connection, state: "unauthorized", last_error: "401 <b>Unauthorized</b>" } }) });
    render(<TelegramSection />);
    expect(await screen.findByText("Telegram refused the token. Save it again.")).toBeTruthy();
    expect(screen.getByText("Reader on — unauthorized")).toBeTruthy();
    expect(document.querySelector("b")).toBeNull();
  });

  it("links a chat to an outside-signal deployment only, disabled, with the rules written", async () => {
    setup({ status: status({ connection }) });
    vi.mocked(api.createTelegramLink).mockResolvedValue(link);
    render(<TelegramSection />);
    await screen.findByText("Token saved");
    await waitFor(() => expect(btn("Link a chat").disabled).toBe(false));
    fireEvent.click(btn("Link a chat"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    const deployment = form.getByLabelText("Send signals to") as HTMLSelectElement;
    expect([...deployment.options].map((o) => o.textContent)).toEqual(["Paper 1 · NIFTY 50 · Paper"]);

    fireEvent.click(form.getByRole("button", { name: "Link chat" }));
    expect((await form.findAllByText("Add at least one enter or exit word.")).length).toBeGreaterThan(0);
    expect(api.createTelegramLink).not.toHaveBeenCalled();

    fireEvent.change(form.getByLabelText("Enter long words"), { target: { value: "Buy" } });
    fireEvent.click(form.getByRole("button", { name: "Add to Enter long words" }));
    fireEvent.change(form.getByLabelText("Exit words"), { target: { value: "exit" } });
    fireEvent.keyDown(form.getByLabelText("Exit words"), { key: "Enter" });
    fireEvent.click(form.getByLabelText("Count forwarded messages"));
    fireEvent.click(form.getByRole("button", { name: "Link chat" }));
    await waitFor(() => expect(api.createTelegramLink).toHaveBeenCalledWith({
      chat_id: -1001, deployment_id: "d1", enabled: false, rules: { ...EMPTY_RULES, enter_long: ["Buy"], exit: ["exit"], count_forwarded: true },
    }));
    expect(await screen.findByText("Chat linked. It is disabled until you enable it.")).toBeTruthy();
  });

  it("offers an MT5 demo bot that takes outside signals, and links the chat to it", async () => {
    setup({
      status: status({ connection }),
      links: [{ ...link, id: "l2", deployment_id: null, mt5_deployment_id: "b1", target: "mt5" }],
      mt5Bots: [
        { id: "b1", label: "Gold signals", symbol: "XAUUSD.m", timeframe: "M1", signal_source: "external" },
        { id: "b2", label: "EMA cross", symbol: "EURUSD.m", timeframe: "M5", signal_source: "rules" },
      ],
    });
    vi.mocked(api.createTelegramLink).mockResolvedValue({ ...link, deployment_id: null, mt5_deployment_id: "b1", target: "mt5" });
    render(<TelegramSection />);
    expect(await screen.findByText("MT5 demo · XAUUSD.m M1 · Gold signals · Demo account")).toBeTruthy(); // the linked chat names its bot
    expect(screen.getByText(/Paper and MT5 demo only/)).toBeTruthy();
    expect(screen.getByText(/A message never sets the size or the stop/)).toBeTruthy();
    fireEvent.click(btn("Link a chat"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    const target = form.getByLabelText("Send signals to") as HTMLSelectElement;
    expect([...target.options].map((o) => o.textContent)).toEqual(["Paper 1 · NIFTY 50 · Paper", "MT5 demo · XAUUSD.m M1 · Gold signals · Demo account"]);
    fireEvent.change(target, { target: { value: "mt5:b1" } });
    fireEvent.change(form.getByLabelText("Enter short words"), { target: { value: "short setup" } });
    fireEvent.click(form.getByRole("button", { name: "Add to Enter short words" }));
    fireEvent.click(form.getByRole("button", { name: "Link chat" }));
    await waitFor(() => expect(api.createTelegramLink).toHaveBeenCalledWith({
      chat_id: -1001, mt5_deployment_id: "b1", enabled: false, rules: { ...EMPTY_RULES, enter_short: ["short setup"] },
    }));
  });

  it("accepts a typed chat id and refuses a bad one", async () => {
    setup({ status: status({ connection }) });
    vi.mocked(api.createTelegramLink).mockResolvedValue(link);
    render(<TelegramSection />);
    await screen.findByText("Token saved");
    await waitFor(() => expect(btn("Link a chat").disabled).toBe(false));
    fireEvent.click(btn("Link a chat"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    fireEvent.change(form.getByLabelText("Chat"), { target: { value: "__type__" } });
    fireEvent.change(form.getByLabelText("Exit words"), { target: { value: "exit" } });
    fireEvent.keyDown(form.getByLabelText("Exit words"), { key: "Enter" });
    fireEvent.change(form.getByLabelText("Chat id"), { target: { value: "my-group" } });
    fireEvent.click(form.getByRole("button", { name: "Link chat" }));
    expect(await form.findByText(/Enter the chat id as a whole number/)).toBeTruthy();
    fireEvent.change(form.getByLabelText("Chat id"), { target: { value: "-1009" } });
    fireEvent.click(form.getByRole("button", { name: "Link chat" }));
    await waitFor(() => expect(api.createTelegramLink).toHaveBeenCalledWith(expect.objectContaining({ chat_id: -1009 })));
  });

  it("tests a sample message with the unsaved rules and says nothing is created", async () => {
    setup({ status: status({ connection }), links: [link] });
    vi.mocked(api.testTelegramParse).mockResolvedValue({
      outcome: "matched", action: "ENTER_LONG", matched: ["buy"], detail: "", would_create_signal: true, ai_would_be_asked: false, signal_created: false,
    });
    render(<TelegramSection />);
    fireEvent.click(await screen.findByRole("button", { name: "Rules" }));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    expect(form.getByText(/The chat and deployment cannot change/)).toBeTruthy();
    expect(within(form.getByRole("list", { name: "Enter long words list" })).getByText("buy")).toBeTruthy();
    fireEvent.change(form.getByLabelText("Test a message"), { target: { value: "BUY NIFTY now" } });
    const result = await form.findByRole("status");
    expect(api.testTelegramParse).toHaveBeenCalledWith({ text: "BUY NIFTY now", rules: link.rules });
    expect(result.textContent).toContain("Would create a signal · Enter long. Matched: buy.");
    expect(result.textContent).toContain("Nothing is created by a test.");
    expect(api.createTelegramLink).not.toHaveBeenCalled();
    expect(api.updateTelegramLink).not.toHaveBeenCalled();
  });

  it("offers the AI parse only when a provider is set up, with the warning", async () => {
    setup({ status: status({ connection }), links: [link] });
    const view = render(<TelegramSection />);
    fireEvent.click(await screen.findByRole("button", { name: "Rules" }));
    const off = within(await screen.findByRole("form", { name: "Link settings" }));
    expect((off.getByLabelText("Ask the AI when no keyword matches") as HTMLInputElement).disabled).toBe(true);
    expect(off.getByText(/Sends message text to your AI provider and uses your token budget\. No AI provider is set up/)).toBeTruthy();
    view.unmount();

    setup({ status: status({ connection }), links: [link], aiConfigured: true });
    render(<TelegramSection />);
    await waitFor(() => expect(ai.getAiUsage).toHaveBeenCalledTimes(2));
    fireEvent.click(await screen.findByRole("button", { name: "Rules" }));
    const on = within(await screen.findByRole("form", { name: "Link settings" }));
    await waitFor(() => expect((on.getByLabelText("Ask the AI when no keyword matches") as HTMLInputElement).disabled).toBe(false));
  });

  it("saves changed rules, toggles a link and deletes it after a confirm", async () => {
    setup({ status: status({ connection }), links: [link] });
    vi.mocked(api.updateTelegramLink).mockResolvedValue(link);
    vi.mocked(api.deleteTelegramLink).mockResolvedValue(null);
    render(<TelegramSection />);
    fireEvent.click(await screen.findByRole("switch", { name: "Enabled Nifty calls" }));
    await waitFor(() => expect(api.updateTelegramLink).toHaveBeenCalledWith("l1", { enabled: true }));

    fireEvent.click(btn("Rules"));
    const form = within(await screen.findByRole("form", { name: "Link settings" }));
    fireEvent.click(form.getByRole("button", { name: "Remove exit from Exit words" }));
    fireEvent.click(form.getByRole("button", { name: "Save rules" }));
    await waitFor(() => expect(api.updateTelegramLink).toHaveBeenCalledWith("l1", { label: "", rules: { ...link.rules, exit: [] } }));

    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/Its message log is deleted too/)).toBeTruthy();
    fireEvent.click(dialog.getByRole("button", { name: "Delete link" }));
    await waitFor(() => expect(api.deleteTelegramLink).toHaveBeenCalledWith("l1"));
  });

  it("shows the message log as plain text with outcomes in words", async () => {
    setup({ status: status({ connection }), links: [{ ...link, status_note: "Deployment paused" }] });
    vi.mocked(api.listTelegramMessages).mockResolvedValue({ items: [
      { id: "m1", read_at: "2026-11-27T04:00:00+00:00", chat_id: -1001, message_id: 7, edited: false, forwarded: false, excerpt: "<img src=x onerror=alert(1)> BUY", outcome: "signal", action: "ENTER_LONG", detail: "", signal_id: "s1" },
      { id: "m2", read_at: "2026-11-27T04:01:00+00:00", chat_id: -1001, message_id: 8, edited: false, forwarded: true, excerpt: "hello", outcome: "forwarded_skipped", action: null, detail: "forwarded messages are not counted", signal_id: null },
      { id: "m3", read_at: "2026-11-27T04:02:00+00:00", chat_id: -1001, message_id: 9, edited: false, forwarded: false, excerpt: "", outcome: "brand_new_outcome", action: null, detail: "", signal_id: null },
    ] });
    const onShowSignals = vi.fn();
    render(<TelegramSection onShowSignals={onShowSignals} />);
    expect(await screen.findByText("Deployment paused")).toBeTruthy();
    fireEvent.click(btn("Log"));
    const log = within(await screen.findByRole("region", { name: "Telegram messages" }));
    expect(await log.findByText("<img src=x onerror=alert(1)> BUY")).toBeTruthy();
    expect(document.querySelector("img")).toBeNull();
    expect(log.getByText("Signal created")).toBeTruthy();
    expect(log.getByText("Enter long")).toBeTruthy();
    expect(log.getByText("Forwarded message skipped")).toBeTruthy();
    expect(log.getByText("Brand new outcome")).toBeTruthy();
    expect(api.listTelegramMessages).toHaveBeenCalledWith("l1");
    fireEvent.click(log.getByRole("button", { name: "View in Send signals" }));
    expect(onShowSignals).toHaveBeenCalledTimes(1);
  });

  it("shows a retry when the links fail to load", async () => {
    vi.mocked(api.listTelegramLinks).mockRejectedValue(new ApiError(500, "HTTP_ERROR", "The server had a problem. Try again in a moment."));
    render(<TelegramSection />);
    expect(await screen.findByText("The server had a problem. Try again in a moment.")).toBeTruthy();
    vi.mocked(api.listTelegramLinks).mockResolvedValue({ items: [link] });
    fireEvent.click(btn("Retry"));
    expect(await screen.findByText("Nifty calls")).toBeTruthy();
  });

  it("lets rules be tried with no connection, and saves nothing", async () => {
    vi.mocked(api.testTelegramParse).mockResolvedValue({
      outcome: "no_match", action: null, matched: [], detail: "", would_create_signal: false, ai_would_be_asked: false, signal_created: false,
    });
    render(<TelegramSection />);
    await screen.findByText("No chats linked yet.");
    fireEvent.click(btn("Try rules"));
    const box = within(await screen.findByRole("group", { name: "Try rules" }));
    expect(box.getByText(/Nothing here is saved and no signal is created/)).toBeTruthy();
    fireEvent.change(box.getByLabelText("Test a message"), { target: { value: "hello" } });
    expect(await box.findByText("Add a keyword to test a message.")).toBeTruthy();
    expect(api.testTelegramParse).not.toHaveBeenCalled();
    fireEvent.change(box.getByLabelText("Exit words"), { target: { value: "close" } });
    fireEvent.keyDown(box.getByLabelText("Exit words"), { key: "Enter" });
    const result = await box.findByRole("status");
    expect(api.testTelegramParse).toHaveBeenCalledWith({ text: "hello", rules: { ...EMPTY_RULES, exit: ["close"] } });
    expect(result.textContent).toContain("No signal");
    expect(result.textContent).toContain("No keyword matched.");
    expect(box.queryByRole("button", { name: /Save|Link chat/ })).toBeNull();
    expect(api.createTelegramLink).not.toHaveBeenCalled();
  });
});
