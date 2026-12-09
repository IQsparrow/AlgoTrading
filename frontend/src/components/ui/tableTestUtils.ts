import { fireEvent, screen } from "@testing-library/react";

/** In a test, shows a column that a wide table hides by default, as a person would: open "Columns", tick the box. */
export function showColumn(table: string, column: string) {
  const summary = screen.getByText((_, el) => el?.tagName === "SUMMARY" && (el.getAttribute("aria-label") ?? "").startsWith(`Columns of ${table}`));
  const details = summary.parentElement as HTMLDetailsElement;
  if (!details.open) {
    details.open = true;
    fireEvent(details, new Event("toggle"));
  }
  const menu = screen.getByRole("group", { name: `Columns shown in ${table}` });
  const box = Array.from(menu.querySelectorAll("label")).find((l) => l.textContent === column)?.querySelector("input");
  if (!box) throw new Error(`No column ${column} in ${table}`);
  if (!box.checked) fireEvent.click(box);
  details.open = false;
  fireEvent(details, new Event("toggle"));
}
