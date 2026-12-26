// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { WordListField } from "./WordListField";

function Field() {
  const [words, setWords] = useState<string[]>([]);
  return <WordListField label="Exit words" hint="For example: exit." words={words} onChange={setWords} />;
}
const chips = () => screen.queryAllByRole("listitem").map((li) => li.textContent);

afterEach(cleanup);

describe("WordListField", () => {
  it("adds a typed word when the box is left, without pressing Add", () => {
    render(<Field />);
    const box = screen.getByLabelText("Exit words");
    fireEvent.change(box, { target: { value: "close" } });
    fireEvent.blur(box);
    expect(chips()).toEqual(["close×"]);
    expect((box as HTMLInputElement).value).toBe("");
  });

  it("adds the word once when Add is pressed, and shows no error for that press", () => {
    render(<Field />);
    const box = screen.getByLabelText("Exit words");
    fireEvent.change(box, { target: { value: "close" } });
    fireEvent.blur(box); // pressing Add takes focus from the box first
    fireEvent.click(screen.getByRole("button", { name: "Add to Exit words" }));
    expect(chips()).toEqual(["close×"]);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("still says so when Add is pressed with nothing typed", () => {
    render(<Field />);
    fireEvent.click(screen.getByRole("button", { name: "Add to Exit words" }));
    expect(screen.getByRole("alert").textContent).toBe("Type a word or phrase first.");
  });

  it("leaving an empty box adds nothing", () => {
    render(<Field />);
    fireEvent.blur(screen.getByLabelText("Exit words"));
    expect(chips()).toEqual([]);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
