// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { ensureStorage, MemoryStorage, storageWorks } from "./storage";

describe("test storage on Node 25+ (broken global localStorage)", () => {
  it("replaces a throwing getter, like Node's Web Storage without --localstorage-file", () => {
    const target = {};
    Object.defineProperty(target, "localStorage", {
      configurable: true,
      get() {
        throw new TypeError("The argument '--localstorage-file' is an invalid localStorage location.");
      },
    });
    const installed = ensureStorage(target, "localStorage");
    expect(installed).toBeInstanceOf(MemoryStorage);
    const storage = (target as { localStorage: Storage }).localStorage;
    storage.setItem("a", "1");
    expect(storage.getItem("a")).toBe("1");
    expect(storage.length).toBe(1);
    expect(storage.key(0)).toBe("a");
    storage.clear();
    expect(storage.getItem("a")).toBeNull();
  });

  it("replaces an object without the Storage methods, and prefers a working candidate", () => {
    const target = { localStorage: {} };
    const candidate = new MemoryStorage();
    expect(ensureStorage(target, "localStorage", candidate)).toBe(candidate);
    expect(target.localStorage).toBe(candidate);
  });

  it("leaves a working storage alone", () => {
    const working = new MemoryStorage();
    const target = { sessionStorage: working };
    expect(ensureStorage(target, "sessionStorage")).toBeNull();
    expect(target.sessionStorage).toBe(working);
  });

  it("the setup file gives every jsdom test a working localStorage and sessionStorage", () => {
    expect(storageWorks(window.localStorage)).toBe(true);
    expect(storageWorks(window.sessionStorage)).toBe(true);
    window.localStorage.setItem("k", "v");
    expect(localStorage.getItem("k")).toBe("v");
    window.localStorage.clear();
  });
});
