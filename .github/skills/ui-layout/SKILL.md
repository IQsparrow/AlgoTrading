---
name: ui-layout
description: Layout and consistency rules for every screen. Use with ui-component whenever a task adds or changes a screen, a panel, a menu item, a banner or a style.
---
# UI layout

Source of truth: `docs/25_UI_DESIGN.md` (theme, tokens, components) and `docs/30_UI_REVIEW_AND_PLAN.md` (structure). Read section 3 of docs/30 first.

Where things go
1. **No new sidebar item** without the owner's say. A new screen goes under one of: Markets, Chart, Strategies, Backtests, Automation, Activity, Tools, Settings, as a tab or section. Until task UX-1 has built that menu, add it as a tab on the closest existing screen and say where it will move.
2. **Settings live in Settings**: connections, keys, risk limits, reminders. A trading screen shows a read-only line and a link.
3. **One chart workspace.** Every chart uses the shared workspace layout (toolbar, tabbed side rail, tabbed bottom dock). Do not build another chart screen; add a tab or a data source.
4. **Add by replacing, not stacking.** Before adding a panel to a screen, decide which tab it belongs to. A screen never grows a new always-open card below the others.

Messages
5. At most **one** full-width banner on a screen. Connection, account type and market state are chips in the top bar. A panel's own problem shows inside that panel with Retry. Results of actions are toasts. Approvals go to the approvals tray.
6. Help text is a tooltip or a collapsed "How this works", not a permanent sentence under a control.

Consistency
7. Only shared components from `frontend/src/components/ui/`. No raw `<button>`, `<input>`, `<select>` or `<table>` in a screen.
8. Only token colours, the five font sizes, the six spacing values and the three breakpoints in docs/30 section 3.5. No fallback colour inside `var()`, no new hex value, no inline style except a computed size.
9. Money and prices: strings from the API, mono font, right-aligned in tables. Names, not ids. IST shown, UTC on hover.
10. Every data view has loading, empty and error states.

Check before reporting
11. Works at 390 px wide with no sideways scroll, and at 1440 px the main content (chart or table) gets most of the screen.
12. Take before and after screenshots at both widths into `docs/ui-audit/` when a screen's layout changes.
13. Keyboard reachable, visible focus, labels on icon-only buttons.
