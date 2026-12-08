// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChartKeyAction } from "../../lib/chartKeys";
import { ChartFocusArea, ChartWorkspace, WorkspaceSlot, type WorkspaceTab } from "./ChartWorkspace";

afterEach(() => { cleanup(); window.localStorage.clear(); });

const rail: WorkspaceTab[] = [{ id: "watch", label: "Watch", content: <p>watch list</p> }, { id: "info", label: "Info", content: <p>facts</p> }];
const dock: WorkspaceTab[] = [{ id: "positions", label: "Positions", content: <p>no positions</p> }, { id: "orders", label: "Orders", content: <p>no orders</p> }];

function mount(over: { railTabs?: WorkspaceTab[]; dockTabs?: WorkspaceTab[]; onKey?: (a: ChartKeyAction) => boolean } = {}) {
  const onKey = over.onKey ?? vi.fn(() => true);
  render(
    <ChartWorkspace name="Test" layout={1} onLayout={() => undefined} syncCrosshair={false} onSyncCrosshair={() => undefined} indicators replay
      railTabs={over.railTabs ?? rail} dockTabs={over.dockTabs ?? dock} paneLabels={["Chart 1"]} active={0} onActivate={() => undefined}>
      <ChartFocusArea className="pane" label="Test chart" onKey={onKey}>
        <WorkspaceSlot name="indicators" active><p>indicator list</p></WorkspaceSlot>
        <WorkspaceSlot name="replay" active><label>Replay date<input /></label></WorkspaceSlot>
        <input aria-label="Note" />
      </ChartFocusArea>
    </ChartWorkspace>,
  );
  return { onKey, region: screen.getByRole("region", { name: "Test chart workspace" }), chart: screen.getByRole("group", { name: "Test chart" }) };
}

describe("Chart workspace: full screen", () => {
  it("goes full screen from the toolbar button and leaves with the button or Escape", () => {
    const { region } = mount();
    fireEvent.click(screen.getByRole("button", { name: "Full screen" }));
    expect(region.className).toContain("is-fullscreen");
    expect(screen.getByRole("toolbar", { name: "Chart toolbar" })).toBeTruthy(); // the toolbar stays usable
    fireEvent.click(screen.getByRole("button", { name: "Leave full screen" }));
    expect(region.className).not.toContain("is-fullscreen");
    fireEvent.click(screen.getByRole("button", { name: "Full screen" }));
    fireEvent.keyDown(screen.getByRole("button", { name: "Leave full screen" }), { key: "Escape" });
    expect(region.className).not.toContain("is-fullscreen");
  });

  it("toggles with F while the chart has focus, never while typing in a field", () => {
    const { region, chart } = mount();
    fireEvent.keyDown(chart, { key: "f" });
    expect(region.className).toContain("is-fullscreen");
    fireEvent.keyDown(chart, { key: "F" });
    expect(region.className).not.toContain("is-fullscreen");
    fireEvent.keyDown(screen.getByLabelText("Note"), { key: "f" });
    expect(region.className).not.toContain("is-fullscreen");
  });
});

describe("Chart workspace: chart keys", () => {
  it("passes keys to the chart only while it has focus and not from a field inside it", () => {
    const { onKey, chart } = mount();
    fireEvent.keyDown(screen.getByRole("toolbar", { name: "Chart toolbar" }), { key: "ArrowRight" });
    expect(onKey).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByLabelText("Note"), { key: "ArrowRight" });
    fireEvent.keyDown(screen.getByLabelText("Note"), { key: "Delete" });
    expect(onKey).not.toHaveBeenCalled();
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    fireEvent.keyDown(chart, { key: "Delete" });
    expect(onKey).toHaveBeenNthCalledWith(1, "forward");
    expect(onKey).toHaveBeenNthCalledWith(2, "delete");
  });

  it("listens on the chart, not on the whole window", () => {
    const { onKey } = mount();
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    fireEvent.keyDown(document.body, { key: "Delete" });
    expect(onKey).not.toHaveBeenCalled();
  });
});

describe("Chart workspace: toolbar, rail and dock", () => {
  it("keeps indicators and replay behind their toolbar buttons", () => {
    mount();
    expect(screen.queryByRole("dialog", { name: "Indicators" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Indicators/ }));
    expect(within(screen.getByRole("dialog", { name: "Indicators" })).getByText("indicator list")).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("dialog", { name: "Indicators" }), { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Indicators" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Replay controls" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Replay$/ }));
    expect(screen.getByRole("group", { name: "Replay controls" })).toBeTruthy();
  });

  it("shows one rail tab at a time and can hide the rail", () => {
    mount();
    const tabs = screen.getByRole("tablist", { name: "Side panel" });
    expect(screen.getByText("watch list")).toBeTruthy();
    expect(screen.queryByText("facts")).toBeNull();
    fireEvent.click(within(tabs).getByRole("tab", { name: "Info" }));
    expect(screen.getByText("facts")).toBeTruthy();
    expect(screen.queryByText("watch list")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Side panel" }));
    expect(screen.queryByRole("complementary", { name: "Side panel" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Side panel" }));
    expect(screen.getByText("facts")).toBeTruthy(); // the tab chosen before comes back
  });

  it("starts with the dock collapsed and opens it from a tab", () => {
    mount();
    expect(screen.queryByText("no positions")).toBeNull();
    fireEvent.click(within(screen.getByRole("tablist", { name: "Bottom panel" })).getByRole("tab", { name: "Orders" }));
    expect(screen.getByText("no orders")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Collapse" }));
    expect(screen.queryByText("no orders")).toBeNull();
  });

  it("has no rail or dock at all when the market has no tabs for them", () => {
    mount({ railTabs: [], dockTabs: [] });
    expect(screen.queryByRole("tablist", { name: "Side panel" })).toBeNull();
    expect(screen.queryByRole("tablist", { name: "Bottom panel" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Side panel" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Bottom panel" })).toBeNull();
  });
});
