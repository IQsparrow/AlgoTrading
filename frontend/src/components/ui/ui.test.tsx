// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Badge, type BadgeVariant } from "./Badge";
import { Banner } from "./Banner";
import { Button, type ButtonVariant } from "./Button";
import { ConfirmDialog } from "./ConfirmDialog";
import { DataTable } from "./DataTable";
import { Drawer } from "./Drawer";
import { EmptyState } from "./EmptyState";
import { FormField } from "./FormField";
import { KpiCard } from "./KpiCard";
import { Delta, Money } from "./Money";
import { StatusPill } from "./StatusPill";
import { Tabs } from "./Tabs";
import { Toast } from "./Toast";

afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("Badge and StatusPill", () => {
  it.each<BadgeVariant>(["paper", "live-paper", "synthetic", "real", "review", "reviewed", "ai", "owner", "status"])
    ("renders badge %s", (variant) => {
      render(<Badge variant={variant}>{variant}</Badge>);
      expect(screen.getByText(variant).classList.contains(`badge-${variant}`)).toBe(true);
    });
  it.each(["running", "paused", "halted", "stopped"] as const)("renders deployment state %s", (state) => {
    render(<StatusPill state={state} />);
    expect(screen.getByText(state.charAt(0).toUpperCase() + state.slice(1))).toBeTruthy();
  });
  it.each(["grey", "green", "amber", "red"] as const)("keeps feed tone %s compatible", (tone) => {
    render(<StatusPill tone={tone}>Feed state</StatusPill>);
    expect(screen.getByText("Feed state").classList.contains(`status-${tone}`)).toBe(true);
  });
});

describe("Banner", () => {
  it.each(["info", "warn", "danger"] as const)("renders %s with the correct live region", (tone) => {
    const action = vi.fn(); const dismiss = vi.fn();
    render(<Banner tone={tone} text="Message" action={{ label: "Retry", onClick: action }} onDismiss={dismiss} />);
    expect(screen.getByRole(tone === "info" ? "status" : "alert").textContent).toContain("Message");
    fireEvent.click(screen.getByText("Retry")); fireEvent.click(screen.getByLabelText("Dismiss"));
    expect(action).toHaveBeenCalledOnce(); expect(dismiss).toHaveBeenCalledOnce();
  });
  it("preserves the shell banner API and non-dismissible state", () => {
    render(<Banner banner={{ id: "connection", tone: "danger", text: "Feed halted", dismissible: false }} onDismiss={vi.fn()} />);
    expect(screen.queryByLabelText("Dismiss")).toBeNull();
  });
});

describe("Button", () => {
  it.each<ButtonVariant>(["primary", "secondary", "ghost", "danger", "ai"])("renders %s", (variant) => {
    render(<Button variant={variant}>Action</Button>);
    expect(screen.getByRole("button").classList.contains(`ui-button-${variant}`)).toBe(true);
    expect(screen.getByRole("button").getAttribute("type")).toBe("button");
  });
  it("blocks disabled and busy actions and displays the busy label", () => {
    const action = vi.fn();
    const { rerender } = render(<Button busy busyLabel="Saving" onClick={action}>Save</Button>);
    const button = screen.getByRole("button") as HTMLButtonElement;
    expect(button.disabled).toBe(true); expect(button.getAttribute("aria-busy")).toBe("true");
    fireEvent.click(button); expect(action).not.toHaveBeenCalled();
    rerender(<Button disabled onClick={action}>Save</Button>);
    expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
    rerender(<Button onClick={action}>Save</Button>);
    fireEvent.click(screen.getByRole("button")); expect(action).toHaveBeenCalledOnce();
  });
});

describe("Money, Delta, KpiCard", () => {
  it("renders exact values, signed deltas, zero and bad input", () => {
    const { rerender } = render(<><Money value="9007199254740993.11" /><Delta value="-22.2" /></>);
    expect(screen.getByText("9,007,199,254,740,993.11")).toBeTruthy();
    expect(screen.getByText("−22.20").parentElement!.classList.contains("ui-value-down")).toBe(true);
    rerender(<Delta value="0" />); expect(screen.getByText("0.00").textContent).not.toContain("▲");
    rerender(<Delta value="bad" />); expect(screen.getByText("--")).toBeTruthy();
    rerender(<Delta value="22" />); expect(screen.getByText("+22.00").parentElement!.classList.contains("ui-value-up")).toBe(true);
  });
  it("renders a KPI value, context, loading and error states", () => {
    const { rerender } = render(<KpiCard label="Equity" value={<Money value="100" />} context="at mark" />);
    expect(screen.getByText("100.00")).toBeTruthy(); expect(screen.getByText("at mark")).toBeTruthy();
    rerender(<KpiCard label="Equity" value="100" context="at mark" loading />);
    expect(screen.getByLabelText("Loading value")).toBeTruthy(); expect(screen.queryByText("100")).toBeNull();
    rerender(<KpiCard label="Equity" value="100" context="at mark" error="No quote" />);
    expect(screen.getByRole("alert").textContent).toBe("No quote");
  });
});

describe("FormField", () => {
  it("links label, hint and error to the input", () => {
    const change = vi.fn();
    render(<FormField label="Name" hint="Account label" error="Name is required" onValueChange={change} />);
    const input = screen.getByLabelText("Name");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const descriptions = input.getAttribute("aria-describedby")!.split(" ");
    expect(descriptions.map((id) => document.getElementById(id)?.textContent)).toEqual(["Account label", "Name is required"]);
    fireEvent.change(input, { target: { value: "Main" } }); expect(change).toHaveBeenCalledWith("Main");
  });
  it("shows a short hint as a unit beside the label, still described, and a long hint under the field", () => {
    render(<><FormField label="From date" hint="IST" /><FormField label="Note" hint="Shown on the report. Keep it short." /></>);
    const date = screen.getByLabelText("From date");
    expect(document.getElementById(date.getAttribute("aria-describedby")!)?.className).toBe("ui-field-unit");
    const note = screen.getByLabelText("Note");
    expect(document.getElementById(note.getAttribute("aria-describedby")!)?.className).toBe("ui-field-hint");
  });
  it("never prefills a secret, including a runtime value, and can enter a replacement", async () => {
    const user = userEvent.setup();
    const untrusted = { secret: true, value: "must-not-render", label: "API key", saved: true } as unknown as ComponentProps<typeof FormField>;
    // A runtime caller can supply values even when the public type forbids them.
    render(<FormField {...untrusted} />);
    const input = screen.getByLabelText("API key") as HTMLInputElement;
    expect(input.value).toBe(""); expect(input.type).toBe("password");
    expect(screen.getByText("saved — leave blank to keep")).toBeTruthy();
    await user.type(input, "replacement"); expect(input.value).toBe("replacement");
  });
  it("supports disabled, controlled and ordinary default values", () => {
    render(<FormField label="Email" defaultValue="owner@example.test" disabled />);
    expect((screen.getByLabelText("Email") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Email") as HTMLInputElement).value).toBe("owner@example.test");
  });
});

describe("DataTable and EmptyState", () => {
  const columns = [{ key: "symbol", label: "Symbol", render: (row: { symbol: string }) => row.symbol },
    { key: "price", label: "Price", numeric: true, render: () => <Money value="123.5" /> }];
  it("renders names, numeric alignment, sticky header/column hooks and dense rows", () => {
    render(<DataTable label="Quotes" columns={columns} rows={[{ symbol: "NIFTY" }]}
      rowKey={(row) => row.symbol} stickyFirst dense />);
    expect(screen.getByText("NIFTY")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Price" }).classList.contains("ui-number")).toBe(true);
    expect(screen.getByRole("region").classList.contains("ui-table-sticky")).toBe(true);
    expect(screen.getByRole("region").classList.contains("ui-table-dense")).toBe(true);
  });
  it("covers loading, empty with action, and retryable error states", () => {
    const action = vi.fn();
    const props = { label: "Quotes", columns, rows: [], rowKey: (row: { symbol: string }) => row.symbol };
    const { rerender } = render(<DataTable {...props} loading />);
    expect(screen.getAllByLabelText("Loading row")).toHaveLength(3);
    rerender(<DataTable {...props} emptyMessage="No quotes" emptyAction={{ label: "Add", onClick: action }} />);
    expect(screen.getByText("No quotes")).toBeTruthy(); fireEvent.click(screen.getByText("Add"));
    rerender(<DataTable {...props} error="Unavailable" onRetry={action} />);
    expect(screen.getByRole("alert").textContent).toContain("Unavailable"); fireEvent.click(screen.getByText("Retry"));
    expect(action).toHaveBeenCalledTimes(2);
  });
  it("renders an empty state without an action", () => {
    render(<EmptyState message="No deployments" />);
    expect(screen.getByRole("status").textContent).toBe("No deployments");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("Tabs", () => {
  it("selects by click and wraps with arrows, skipping disabled tabs", async () => {
    const user = userEvent.setup();
    function Example() {
      const [value, setValue] = useState("positions");
      return <Tabs label="Deployment" value={value} onChange={setValue} items={[
        { id: "positions", label: "Positions" }, { id: "orders", label: "Orders", disabled: true },
        { id: "risk", label: "Risk events" },
      ]} />;
    }
    render(<Example />);
    const first = screen.getByRole("tab", { name: "Positions" }); first.focus();
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Risk events" }));
    await user.keyboard("{ArrowRight}"); expect(document.activeElement).toBe(first);
    await user.keyboard("{End}"); expect(screen.getByRole("tab", { name: "Risk events" }).getAttribute("aria-selected")).toBe("true");
    await user.keyboard("{Home}"); expect(document.activeElement).toBe(first);
    await user.click(screen.getByRole("tab", { name: "Risk events" }));
    expect(screen.getByRole("tab", { name: "Risk events" }).getAttribute("aria-selected")).toBe("true");
  });
});

describe("ConfirmDialog and Drawer", () => {
  it("traps focus, closes on Escape and restores the trigger focus", async () => {
    const user = userEvent.setup(); const confirm = vi.fn();
    function Example() {
      const [open, setOpen] = useState(false);
      return <><Button onClick={() => setOpen(true)}>Delete draft</Button><ConfirmDialog open={open}
        title="Delete draft?" consequence="The draft is removed permanently." confirmLabel="Delete"
        onClose={() => setOpen(false)} onConfirm={confirm} /></>;
    }
    render(<Example />); const trigger = screen.getByText("Delete draft");
    await user.click(trigger); expect(screen.getByRole("dialog").getAttribute("aria-modal")).toBe("true");
    expect(document.activeElement).toBe(screen.getByText("Cancel"));
    await user.keyboard("{Shift>}{Tab}{/Shift}"); expect(document.activeElement).toBe(screen.getByText("Delete"));
    await user.keyboard("{Tab}"); expect(document.activeElement).toBe(screen.getByText("Cancel"));
    await user.click(screen.getByText("Delete")); expect(confirm).toHaveBeenCalledOnce();
    await user.keyboard("{Escape}"); expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
  it("disables confirmation and cancellation while busy", () => {
    const close = vi.fn();
    const { rerender } = render(<ConfirmDialog open busy title="Save?" consequence="Applies next fill."
      onClose={close} onConfirm={vi.fn()} destructive={false} />);
    expect(screen.getAllByRole("button").every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
    fireEvent.keyDown(document, { key: "Escape" }); expect(close).not.toHaveBeenCalled();
    rerender(<ConfirmDialog open={false} title="Save?" consequence="Applies next fill." onClose={close} onConfirm={vi.fn()} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("opens a drawer, traps focus and closes with its close button", async () => {
    const user = userEvent.setup();
    function Example() {
      const [open, setOpen] = useState(false);
      return <><Button onClick={() => setOpen(true)}>Add account</Button><Drawer open={open} title="Account"
        onClose={() => setOpen(false)}><FormField label="Name" /><Button>Save</Button></Drawer></>;
    }
    render(<Example />); await user.click(screen.getByText("Add account"));
    const close = screen.getByLabelText("Close drawer"); expect(document.activeElement).toBe(close);
    await user.keyboard("{Shift>}{Tab}{/Shift}"); expect(document.activeElement).toBe(screen.getByText("Save"));
    await user.keyboard("{Tab}"); expect(document.activeElement).toBe(close);
    await user.click(close); expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("Toast", () => {
  it.each(["success", "info"] as const)("dismisses %s after exactly four seconds", (tone) => {
    vi.useFakeTimers(); const dismiss = vi.fn(); render(<Toast tone={tone} message="Saved" onDismiss={dismiss} />);
    act(() => vi.advanceTimersByTime(3999)); expect(dismiss).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1)); expect(dismiss).toHaveBeenCalledOnce();
  });
  it("keeps errors until dismissed and clears timers on unmount", () => {
    vi.useFakeTimers(); const dismiss = vi.fn();
    const { unmount } = render(<Toast tone="error" message="Failed" onDismiss={dismiss} />);
    act(() => vi.advanceTimersByTime(10000)); expect(dismiss).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toContain("Failed");
    fireEvent.click(screen.getByLabelText("Dismiss notification")); expect(dismiss).toHaveBeenCalledOnce();
    unmount(); render(<Toast message="Saved" onDismiss={dismiss} />); cleanup();
    act(() => vi.advanceTimersByTime(4000)); expect(dismiss).toHaveBeenCalledOnce();
  });
});