// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { chartKeyAction, isTypingTarget } from "./chartKeys";

const key = (k: string, target: EventTarget | null = document.body, mods: Partial<{ altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }> = {}) =>
  chartKeyAction({ key: k, target, altKey: false, ctrlKey: false, metaKey: false, ...mods });

describe("chart keys", () => {
  it("maps the chart keys", () => {
    expect(key("ArrowRight")).toBe("forward");
    expect(key("ArrowLeft")).toBe("back");
    expect(key(" ")).toBe("play");
    expect(key("Delete")).toBe("delete");
    expect(key("Escape")).toBe("escape");
    expect(key("f")).toBe("fullscreen");
    expect(key("F")).toBe("fullscreen");
    expect(key("x")).toBeNull();
  });

  it("maps undo and redo of drawings, with Ctrl or Cmd", () => {
    expect(key("z", document.body, { ctrlKey: true })).toBe("undo");
    expect(key("z", document.body, { metaKey: true })).toBe("undo");
    expect(key("Z", document.body, { metaKey: true, shiftKey: true })).toBe("redo");
    expect(key("y", document.body, { ctrlKey: true })).toBe("redo");
    expect(key("z", document.body)).toBeNull();
    expect(key("z", document.createElement("input"), { ctrlKey: true })).toBeNull();
  });

  it("never acts while typing in a field or with a modifier held", () => {
    for (const tag of ["input", "textarea", "select"]) {
      const el = document.createElement(tag);
      expect(isTypingTarget(el)).toBe(true);
      expect(key("f", el)).toBeNull();
      expect(key("ArrowLeft", el)).toBeNull();
    }
    const editable = document.createElement("div");
    editable.setAttribute("contenteditable", "true");
    expect(key(" ", editable)).toBeNull();
    expect(key("f", document.body, { ctrlKey: true })).toBeNull();
    expect(key("ArrowRight", document.body, { metaKey: true })).toBeNull();
  });
});
