import { describe, expect, it } from "vitest";
import type { RateValues } from "../api/rates";
import { legRates, roundTripCharges } from "./charges";

const VALUES = {
  brokerage_flat_inr: "20", brokerage_cap_inr: "20", stt_fut_sell: "0.0002", exchange_fut: "0.00002", sebi: "0.000001",
  stamp_buy_fut: "0.00002", gst: "0.18",
} as unknown as RateValues;

describe("charges", () => {
  it("charges a futures round trip: STT on the sell leg, stamp on the buy leg, GST on brokerage + exchange + SEBI", () => {
    const r = roundTripCharges(VALUES, "fut", 100000, 110000);
    expect(r.buy).toMatchObject({ brokerage: 20, stt: 0, exchange: 2, sebi: 0.1, stamp: 2, gst: 3.98, total: 28.08 });
    expect(r.sell).toMatchObject({ brokerage: 20, stt: 22, exchange: 2.2, sebi: 0.11, stamp: 0, gst: 4.02, total: 48.33 });
    expect(r.roundTrip).toBeCloseTo(76.41, 2);
  });

  it("refuses to guess a rate the set in force does not have", () => {
    expect(() => legRates({} as unknown as RateValues, "opt")).toThrow(/no "brokerage_flat_inr" value/);
    expect(() => legRates({} as unknown as RateValues, "equity")).toThrow(/equity_intraday/);
  });
});