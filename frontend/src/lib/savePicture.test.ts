// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { savePicture } from "./savePicture";

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it("writes what the chart shows above it and downloads one PNG", () => {
  const done: string[] = [];
  const ctx = { fillRect() {}, fillText: (text: string) => done.push(text), drawImage: (_c: unknown, x: number, y: number) => done.push(`picture at ${x},${y}`) };
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(ctx as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, take) { done.push(`${this.width}x${this.height}`); take(new Blob()); });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { done.push(this.download); });
  vi.stubGlobal("URL", { createObjectURL: () => "blob:x", revokeObjectURL: () => {} });
  const source = Object.assign(document.createElement("canvas"), { width: 200, height: 100 });
  savePicture(source, "SIMULATED GOLD on mock", "gold.png", { empty: "#000", text: "#fff", font: "x" });
  expect(done).toEqual(["SIMULATED GOLD on mock", "picture at 0,30", "200x130", "gold.png"]);
});
