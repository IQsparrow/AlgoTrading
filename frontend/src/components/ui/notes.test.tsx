// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HelpTip } from "./HelpTip";
import { InlineNote } from "./InlineNote";

afterEach(cleanup);

describe("HelpTip", () => {
  it("keeps the help text linked to a small button and opens and closes it", () => {
    render(<p>Rates <HelpTip label="Rates">Placeholders until reviewed.</HelpTip></p>);
    const button = screen.getByRole("button", { name: "Help: Rates" });
    const tip = screen.getByRole("tooltip", { hidden: true });
    expect(tip.textContent).toBe("Placeholders until reviewed.");
    expect(button.getAttribute("aria-describedby")).toBe(tip.id);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    fireEvent.keyDown(button, { key: "Escape" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(button);
    fireEvent.blur(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("does not let its Escape close a surrounding dialog while it is open", () => {
    const outer = vi.fn();
    render(<div onKeyDown={outer}><HelpTip label="x">y</HelpTip></div>);
    const button = screen.getByRole("button", { name: "Help: x" });
    fireEvent.click(button);
    fireEvent.keyDown(button, { key: "Escape" });
    expect(outer).not.toHaveBeenCalled();
    fireEvent.keyDown(button, { key: "Escape" }); // closed now: Escape goes on as usual
    expect(outer).toHaveBeenCalledTimes(1);
  });
});

describe("InlineNote", () => {
  it("is a status for information and an alert for a warning, with an optional action", () => {
    const open = vi.fn();
    render(<><InlineNote text="Symbols appear later." /><InlineNote tone="warn" text="Kill switch on." action={{ label: "Open", onClick: open }} /></>);
    expect(screen.getByRole("status").textContent).toContain("Symbols appear later.");
    const alert = screen.getByRole("alert");
    expect(alert.className).toContain("ui-note-warn");
    expect(alert.className).not.toContain("banner"); // never a full-width banner
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(open).toHaveBeenCalled();
  });
});
