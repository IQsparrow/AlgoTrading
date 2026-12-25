// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AuthUser } from "../../api/auth";
import { placeOf, type Place } from "../../lib/nav";
import { SettingsScreen } from "./SettingsScreen";

vi.mock("../AccountScreen", () => ({ AccountScreen: () => <div>part:account</div> }));
vi.mock("../AiSettings", () => ({ AiSettings: () => <div>part:ai</div> }));
vi.mock("../AlertsPanel", () => ({ AlertsPanel: () => <div>part:alerts</div> }));
vi.mock("../Connections", () => ({ Connections: () => <div>part:flattrade</div> }));
vi.mock("../MarketCalendar", () => ({ MarketCalendar: () => <div>part:calendar</div> }));
vi.mock("../Mt5Screen", () => ({ Mt5Screen: () => <div>part:mt5</div> }));
vi.mock("../RatesScreen", () => ({ RatesScreen: () => <div>part:charges</div> }));
vi.mock("../UsersScreen", () => ({ UsersScreen: () => <div>part:users</div> }));
vi.mock("../telegram/TelegramSection", () => ({ TelegramSection: () => <div>part:telegram</div> }));
vi.mock("./RiskSettings", () => ({ RiskSettings: () => <div>part:risk</div> }));

afterEach(cleanup);

function mount(place: Place, role: string, onPlace = vi.fn()) {
  const user = { id: "u1", email: "x@local", role } as unknown as AuthUser;
  render(<SettingsScreen place={place} market={place.market} role={role} user={user} onPlace={onPlace} onOpen={vi.fn()} onRatesChanged={vi.fn()} onCalendarSaved={vi.fn()} />);
  return onPlace;
}
const sections = () => within(screen.getByRole("tablist", { name: "Settings sections" })).getAllByRole("tab").map((t) => t.textContent);

describe("Settings", () => {
  it("gives each market its own sections and title, and hides Users from everyone but the owner", () => {
    mount(placeOf("india", "settings", "risk"), "owner");
    expect(screen.getByRole("heading", { name: "India settings" })).toBeTruthy();
    expect(sections()).toEqual(["Connections", "Risk limits", "Charges and margin", "Alerts and reminders", "Users", "Account"]);
    cleanup();
    mount(placeOf("forex", "settings", "risk"), "owner");
    expect(screen.getByRole("heading", { name: "Forex settings" })).toBeTruthy();
    expect(sections()).toEqual(["Connections", "Risk limits", "Alerts and reminders", "Users", "Account"]);
    cleanup();
    mount(placeOf("forex", "settings", "risk"), "viewer");
    expect(sections()).not.toContain("Users");
  });

  it("gives each section its own address and keeps the market it was opened from", () => {
    const onPlace = mount(placeOf("forex", "settings", "risk"), "owner");
    fireEvent.click(screen.getByRole("tab", { name: "Account" }));
    expect(onPlace).toHaveBeenCalledWith(placeOf("forex", "settings", "account"));
  });

  it("shows only the market's own connections: Flattrade in India, MT5 in Forex, Telegram and AI in both", () => {
    mount(placeOf("india", "settings", "connections", "telegram"), "owner");
    const tabs = () => within(screen.getByRole("tablist", { name: "Connections" })).getAllByRole("tab").map((t) => t.textContent);
    expect(tabs()).toEqual(["Flattrade", "Telegram", "AI"]);
    expect(screen.getByText("part:telegram")).toBeTruthy();
    cleanup();
    mount(placeOf("forex", "settings", "connections", "mt5"), "owner");
    expect(tabs()).toEqual(["MT5", "Telegram", "AI"]);
    expect(screen.getByText("part:mt5")).toBeTruthy();
  });

  it("shows the risk, charges and alerts sections, with the NSE calendar in India only", () => {
    mount(placeOf("india", "settings", "risk"), "owner");
    expect(screen.getByText("part:risk")).toBeTruthy();
    cleanup();
    mount(placeOf("india", "settings", "charges"), "owner");
    expect(screen.getByText("part:charges")).toBeTruthy();
    cleanup();
    mount(placeOf("india", "settings", "alerts"), "owner");
    expect(screen.getByText("part:alerts")).toBeTruthy();
    expect(screen.getByText("part:calendar")).toBeTruthy();
    cleanup();
    mount(placeOf("forex", "settings", "alerts"), "owner");
    expect(screen.getByText("part:alerts")).toBeTruthy();
    expect(screen.queryByText("part:calendar")).toBeNull();
  });
});
