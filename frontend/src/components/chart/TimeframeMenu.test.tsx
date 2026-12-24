// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DEFAULT_STYLE } from "../../lib/chartStyle";
import { DEFAULT_FAVOURITES, FAVOURITES_KEY } from "../../lib/chartTimeframes";
import { ChartStyleMenu } from "./ChartStyleMenu";
import { TimeframeMenu } from "./TimeframeMenu";
import { useFavouriteTimeframes } from "./useFavouriteTimeframes";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

function openMenu(name: string) {
  const summary = screen.getByLabelText(name, { selector: "summary" });
  fireEvent.click(summary);
  const details = summary.parentElement as HTMLDetailsElement;
  details.open = true;
  fireEvent(details, new Event("toggle"));
}

describe("Timeframe menu", () => {
  it("shows the quick row and keeps the current timeframe in it when it is not starred", () => {
    render(<TimeframeMenu timeframe="75m" favourites={DEFAULT_FAVOURITES} onTimeframe={vi.fn()} onToggleFavourite={vi.fn()} />);
    const row = screen.getByRole("group", { name: "Timeframe" });
    expect(within(row).getAllByRole("button").map((b) => b.textContent)).toEqual(["1m", "3m", "5m", "15m", "30m", "1H", "1D", "75m"]);
    expect(within(row).getByRole("button", { name: "75 minutes" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("picks any timeframe from the menu and stars one", () => {
    const pick = vi.fn();
    const star = vi.fn();
    render(<TimeframeMenu timeframe="5m" favourites={DEFAULT_FAVOURITES} onTimeframe={pick} onToggleFavourite={star} />);
    openMenu("All timeframes");
    const menu = screen.getByRole("group", { name: "All timeframes" });
    for (const name of ["25 minutes", "125 minutes", "4 hours", "1 week", "1 month"]) {
      expect(within(menu).getByRole("button", { name })).toBeTruthy();
    }
    fireEvent.click(within(menu).getByRole("button", { name: "125 minutes" }));
    expect(pick).toHaveBeenCalledWith("125m");
    openMenu("All timeframes");
    fireEvent.click(screen.getByRole("button", { name: "Add 1 week to the quick row" }));
    expect(star).toHaveBeenCalledWith("1w");
  });

  it("makes a custom timeframe in minutes or hours and refuses one out of range", () => {
    const pick = vi.fn();
    render(<TimeframeMenu timeframe="5m" favourites={DEFAULT_FAVOURITES} onTimeframe={pick} onToggleFavourite={vi.fn()} />);
    openMenu("All timeframes");
    fireEvent.change(screen.getByLabelText("Custom timeframe length"), { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(screen.getByRole("alert").textContent).toBe("Minutes go from 1 to 375.");
    expect(pick).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Custom timeframe unit"), { target: { value: "hours" } });
    fireEvent.change(screen.getByLabelText("Custom timeframe length"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(pick).toHaveBeenCalledWith("300m");
  });

  it("shares starred timeframes between panes and saves them", () => {
    function Pane({ id }: { id: string }) {
      const { favourites, toggle } = useFavouriteTimeframes();
      return <div data-testid={id}>{favourites.join(",")}<button type="button" onClick={() => toggle("25m")}>star {id}</button></div>;
    }
    render(<><Pane id="a" /><Pane id="b" /></>);
    fireEvent.click(screen.getByRole("button", { name: "star a" }));
    expect(screen.getByTestId("b").textContent).toContain("25m");
    expect(JSON.parse(window.localStorage.getItem(FAVOURITES_KEY) ?? "[]")).toContain("25m");
  });
});

describe("Chart style menu", () => {
  it("changes chart type, scale and invert", () => {
    const change = vi.fn();
    render(<ChartStyleMenu style={DEFAULT_STYLE} onChange={change} />);
    openMenu("Chart style: Candles");
    fireEvent.click(screen.getByLabelText("Heikin Ashi"));
    expect(change).toHaveBeenLastCalledWith({ ...DEFAULT_STYLE, type: "heikin" });
    fireEvent.click(screen.getByLabelText("Logarithmic"));
    expect(change).toHaveBeenLastCalledWith({ ...DEFAULT_STYLE, scale: "log" });
    fireEvent.click(screen.getByLabelText("Invert scale"));
    expect(change).toHaveBeenLastCalledWith({ ...DEFAULT_STYLE, invert: true });
    fireEvent.click(screen.getByLabelText("Volume profile"));
    expect(change).toHaveBeenLastCalledWith({ ...DEFAULT_STYLE, volumeProfile: true });
  });
});
