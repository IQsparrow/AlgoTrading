// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAiUsage, type AiUsage } from "../../api/ai";
import { ApiError } from "../../api/client";
import { askAnalyst, getFlowFigures, type FlowAnalysis, type FlowFigures } from "../../api/orderflowAnalysis";
import type { FeedInstrument } from "../../api/orderflowFeed";
import { listStrategies, listVersions } from "../../api/strategies";
import type { StrategyVersion } from "../../api/types";
import { AnalystTab } from "./AnalystTab";
import type { FlowPick } from "./StrategyTab";

vi.mock("../../api/orderflowAnalysis", async (original) => ({ ...(await original<object>()), askAnalyst: vi.fn(), getFlowFigures: vi.fn() }));
vi.mock("../../api/strategies", () => ({ listStrategies: vi.fn(), listVersions: vi.fn() }));
vi.mock("../../api/ai", () => ({ getAiUsage: vi.fn() }));

const gold = { instrument_id: "binance_usdm:XAUUSDT", symbol: "XAUUSDT" } as FeedInstrument;
const figures: FlowFigures = {
  mode: "LIVE", simulated: false, timeframe: "5m", as_of: "2026-12-25T18:10:00.000+00:00", strategy: null,
  data_source: "XAUUSDT, a XAU perpetual in USDT on binance_usdm. It is not spot XAUUSD.", data_quality: ["Bars in which every trade was seen: 12 of the last 12"],
  facts: [
    { id: "delta", group: "Delta and CVD", label: "Delta of the last bar", value: "-5.250 ounces", why: "" },
    { id: "price_close", group: "Price", label: "Close of the last bar", value: "3646.25 USDT", why: "" },
    { id: "cvd_day", group: "Delta and CVD", label: "CVD since 05:30 IST", value: null, why: "trades are missing" },
  ],
};
const answered: FlowAnalysis = {
  ...figures, outcome: "shown", problems: [], attempts: 1, usage: { input_tokens: 3000, output_tokens: 500, calls: 1, models: ["fake-high"] },
  answer: {
    observation: "More was sold than bought.",
    supporting_evidence: [{ text: "Delta was -5.250 ounces.", facts: ["delta"] }],
    conflicting_evidence: [{ text: "The close held at 3646.25.", facts: ["price_close"] }],
    uncertainty: "The day is not whole.", possible_interpretation: "Selling may have met resting orders.", research_ideas: ["Look at other bars like this."],
  },
};
const usage = (configured: boolean) => ({ configured }) as AiUsage;

function Tab({ start = null, ...rest }: { start?: FlowPick | null; replay?: string; onOpenAiSettings?: () => void }) {
  const [pick, setPick] = useState(start);
  return <AnalystTab instrument={gold} pick={pick} onPick={setPick} {...rest} />;
}
const askButton = () => screen.getByRole("button", { name: "Explain the order flow" }) as HTMLButtonElement;

beforeEach(() => {
  vi.mocked(getFlowFigures).mockReset().mockResolvedValue(figures);
  vi.mocked(askAnalyst).mockReset().mockResolvedValue(answered);
  vi.mocked(getAiUsage).mockReset().mockResolvedValue(usage(true));
  vi.mocked(listStrategies).mockReset().mockResolvedValue([{ id: "s1", name: "Flow", description: "", created_at: "" }]);
  vi.mocked(listVersions).mockReset().mockResolvedValue([{ id: "v1" }, { id: "v2" }] as StrategyVersion[]);
});
afterEach(cleanup);

describe("AI analyst", () => {
  it("shows the figures without asking the AI, and says which are not known", async () => {
    render(<Tab />);
    const table = await screen.findByRole("table", { name: "Figures the AI reads" });
    expect(within(table).getByText("-5.250 ounces")).toBeTruthy();
    expect(within(table).getByText("Not known: trades are missing")).toBeTruthy();
    expect(askAnalyst).not.toHaveBeenCalled();
  });

  it("asks with the question and shows every part of the answer, with the figures behind the evidence", async () => {
    render(<Tab />);
    await screen.findByRole("table");
    fireEvent.change(screen.getByLabelText("Question (optional)"), { target: { value: " Why? " } });
    fireEvent.click(askButton());
    const answer = within(await screen.findByRole("region", { name: "AI answer" }));
    expect(askAnalyst).toHaveBeenCalledWith(gold.instrument_id, { timeframe: "5m", versionId: null }, "Why?", undefined);
    expect(answer.getByText("AI commentary")).toBeTruthy();
    expect(answer.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "Observation", "What supports it", "What speaks against it", "Uncertainty", "One possible reading, to examine", "Ideas to test on recorded data", "Data (from the app, not from the AI)",
    ]);
    expect(answer.getByText("Delta of the last bar: -5.250 ounces")).toBeTruthy();
    expect(answer.getByText("Close of the last bar: 3646.25 USDT")).toBeTruthy();
    expect(answer.getByText(/It is not spot XAUUSD/)).toBeTruthy();
    expect(answer.getByText(/Bars of 5 minutes, up to Fri 25 Dec, 23:40 IST/)).toBeTruthy();
    expect(answer.getByText(/3,000 input and 500 output tokens/)).toBeTruthy();
  });

  it("does not show an answer that failed the check, nor one the provider declined", async () => {
    vi.mocked(askAnalyst).mockResolvedValueOnce({ ...answered, outcome: "rejected", answer: null, problems: ["observation: 77 is not in the table"] });
    render(<Tab />);
    await screen.findByRole("table");
    fireEvent.click(askButton());
    expect(await screen.findByText(/did not pass the app's check/)).toBeTruthy();
    expect(screen.getByText("observation: 77 is not in the table")).toBeTruthy();
    expect(screen.queryByText("Observation")).toBeNull();
    vi.mocked(askAnalyst).mockResolvedValueOnce({ ...answered, outcome: "refused", answer: null });
    fireEvent.click(askButton());
    expect(await screen.findByText(/declined this request/)).toBeTruthy();
  });

  it("gives no figures and no question while the data cannot be trusted", async () => {
    vi.mocked(getFlowFigures).mockRejectedValue(new ApiError(409, "ORDERFLOW_NOT_READABLE", "The data cannot be trusted now, so there is no reading: stale"));
    render(<Tab />);
    expect(await screen.findByText(/cannot be trusted now/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(askButton().disabled).toBe(true);
  });

  it("leads to the settings when no AI is set up, and keeps the figures", async () => {
    vi.mocked(getAiUsage).mockResolvedValue(usage(false));
    const open = vi.fn();
    render(<Tab onOpenAiSettings={open} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open Settings → AI" }));
    expect(open).toHaveBeenCalled();
    expect(await screen.findByRole("table")).toBeTruthy();
    expect(askButton().disabled).toBe(true);
  });

  it("adds the newest version of a chosen strategy, in a replay too", async () => {
    render(<Tab replay="r1" />);
    fireEvent.change(await screen.findByLabelText("Explain my strategy"), { target: { value: "s1" } });
    await waitFor(() => expect(vi.mocked(getFlowFigures).mock.lastCall?.slice(1)).toEqual([{ timeframe: "5m", versionId: "v2" }, expect.anything(), "r1"]));
    fireEvent.change(screen.getByLabelText("Bars"), { target: { value: "15m" } });
    await waitFor(() => expect(askButton().disabled).toBe(false));
    fireEvent.click(askButton());
    await screen.findByRole("region", { name: "AI answer" });
    expect(askAnalyst).toHaveBeenCalledWith(gold.instrument_id, { timeframe: "15m", versionId: "v2" }, "", "r1");
  });

  it("has no button to trade and promises nothing", async () => {
    render(<Tab />);
    await screen.findByRole("table");
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Explain the order flow"]);
    expect(document.body.textContent).toContain("it does not forecast");
    expect(document.body.textContent).not.toMatch(/guarantee|institution|smart money/i);
  });
});
