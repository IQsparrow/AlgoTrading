import { describe, expect, it } from "vitest";
import type { Bar } from "./candles";
import { buildSignalMarkers } from "./signals";

const secs = (iso: string) => Math.floor(Date.parse(iso) / 1000);

function bar(iso: string): Bar {
  return { time: secs(iso), open: 1, high: 1, low: 1, close: 1, volume: 0 } as Bar;
}

describe("buildSignalMarkers", () => {
  const bars = [bar("2024-01-01T03:45:00Z"), bar("2024-01-01T04:00:00Z"), bar("2024-01-01T04:15:00Z")];

  it("maps entries and exits to markers on loaded bars, sorted by time", () => {
    const markers = buildSignalMarkers(
      [
        { ts: "2024-01-01T04:00:00+00:00", type: "EXIT", reason: "exit" },
        { ts: "2024-01-01T03:45:00+00:00", type: "ENTER_LONG", reason: "entry" },
      ],
      bars,
    );
    expect(markers.map((m) => m.text)).toEqual(["ENTER", "EXIT"]);
    expect(markers[0]).toMatchObject({ time: secs("2024-01-01T03:45:00Z"), position: "belowBar", shape: "arrowUp" });
    expect(markers[1]).toMatchObject({ time: secs("2024-01-01T04:00:00Z"), position: "aboveBar", shape: "arrowDown" });
  });

  it("drops signals on bars that are not loaded (beyond the replay cursor)", () => {
    const markers = buildSignalMarkers(
      [{ ts: "2024-01-01T09:00:00+00:00", type: "ENTER_LONG", reason: "later" }],
      bars,
    );
    expect(markers).toEqual([]);
  });

  it("returns no markers for an empty signal list", () => {
    expect(buildSignalMarkers([], bars)).toEqual([]);
  });

  it("maps short entry and cover without treating them as a long exit", () => {
    const markers = buildSignalMarkers(
      [
        { ts: "2024-01-01T03:45:00+00:00", type: "ENTER_SHORT", reason: "short" },
        { ts: "2024-01-01T04:00:00+00:00", type: "EXIT_SHORT", reason: "cover" },
      ],
      bars,
    );
    expect(markers.map((m) => m.text)).toEqual(["SHORT", "COVER"]);
    expect(markers[0]).toMatchObject({ position: "aboveBar", shape: "arrowDown" });
    expect(markers[1]).toMatchObject({ position: "belowBar", shape: "arrowUp" });
  });
});
