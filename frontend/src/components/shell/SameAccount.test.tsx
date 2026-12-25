/** @vitest-environment jsdom */
// T-03: every screen shows the same MT5 account, and an account the bridge has not described is never
// called a demo account.
import { act, cleanup, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as mt5 from "../../api/mt5";
import type { Mt5Connection } from "../../api/mt5";
import { accountKind } from "../../lib/mt5";
import { chartHash, lastConnectionKey, parseChartHash } from "../../lib/mt5Chart";
import { useSelectedConnection } from "../../lib/mt5Selected";
import { FxChartScreen } from "../fx/FxChartScreen";

vi.mock("../../api/mt5", async (real) => ({ ...(await real<typeof import("../../api/mt5")>()), listMt5Connections: vi.fn() }));
vi.mock("../mt5/Mt5ChartWorkspace", () => ({
  Mt5ChartWorkspace: (props: { route: { connection: string } }) => <div data-testid="workspace" data-connection={props.route.connection} />,
}));

const conn = (id: string) => ({ id, label: id, state: "online", is_demo: true }) as Mt5Connection;

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(mt5.listMt5Connections).mockResolvedValue({ items: [conn("c1"), conn("c2")] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the kind of account", () => {
  it("is called demo only when the bridge said so", () => {
    expect(accountKind(true).text).toBe("DEMO");
    expect(accountKind(false).text).toBe("NOT DEMO");
    for (const unknown of [null, undefined]) expect(accountKind(unknown)).toEqual({ text: "TYPE UNKNOWN", variant: "review" });
  });
});

describe("the selected connection", () => {
  it("is one for everything on screen, and is remembered per user", () => {
    const header = renderHook(() => useSelectedConnection("u1"));
    const page = renderHook(() => useSelectedConnection("u1"));
    const other = renderHook(() => useSelectedConnection("u2"));
    act(() => page.result.current[1]("c2"));
    expect(header.result.current[0]).toBe("c2");
    expect(other.result.current[0]).toBe("");
    expect(window.localStorage.getItem(lastConnectionKey("u1"))).toBe("c2");
  });

  it("is read once the user is known", () => {
    window.localStorage.setItem(lastConnectionKey("u1"), "c2");
    const hook = renderHook(({ user }: { user: string | null }) => useSelectedConnection(user), { initialProps: { user: null as string | null } });
    expect(hook.result.current[0]).toBe("");
    hook.rerender({ user: "u1" });
    expect(hook.result.current[0]).toBe("c2");
  });

  it("is the one the chart opens, not the first in the list", async () => {
    window.localStorage.setItem(lastConnectionKey("u1"), "c2");
    render(<FxChartScreen role="member" userId="u1" />);
    expect((await screen.findByTestId("workspace")).dataset.connection).toBe("c2");
  });

  it("becomes the account a linked chart was opened for", async () => {
    window.localStorage.setItem(lastConnectionKey("u1"), "c1");
    const header = renderHook(() => useSelectedConnection("u1"));
    const route = parseChartHash(chartHash({ connection: "c2", symbol: "XAUUSD.m", timeframe: "M5" }));
    expect(route?.connection).toBe("c2");
    render(<FxChartScreen role="member" userId="u1" initial={route} />);
    await waitFor(() => expect(header.result.current[0]).toBe("c2"));
  });
});
