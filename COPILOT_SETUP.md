# Setting up the Agent in GitHub Copilot (VS Code)

Good news: **your repo is already configured.** The agent files exist:
- `.github/copilot-instructions.md`  ← Copilot reads this automatically
- `AGENTS.md`                        ← the full agent (Copilot also supports this)

Copilot treats these as **project custom instructions** — it's not a "separate agent you install", it's instructions that are automatically attached to every Copilot Chat/Agent request in this workspace.

---

## Step 1 — Prerequisites
- **VS Code 1.99+** (check: `code --version`)
- **GitHub Copilot** + **GitHub Copilot Chat** extensions installed and signed in (any paid plan: Individual/Business/Enterprise)
- Open the **`Algo Trading` folder as the workspace root** (so the `.github/` file is found)

## Step 2 — Verify the instructions are detected
1. `Cmd+Shift+P` → **"Chat: Open Customizations"**
2. Open the **Instructions** tab.
3. You should see **`.github/copilot-instructions.md`** (and/or `AGENTS.md`) listed under **Workspace**.
   - If listed → Copilot will auto-include it. ✅
   - If not listed → make sure the folder root is open and the file path is exactly `.github/copilot-instructions.md`.

(Optional) In VS Code settings, confirm this is on:
```jsonc
// .vscode/settings.json
{
  "github.copilot.chat.codeGeneration.useInstructionFiles": true,
  "chat.promptFiles": true
}
```

## Step 3 — Turn on Agent Mode (so it can edit files + run tests)
1. Open Copilot Chat: `Ctrl/Cmd+Shift+I`.
2. At the top of the chat panel, click the **mode dropdown** and choose **"Agent"**
   (or `Cmd+Shift+P` → **"Chat: Switch to Agent Mode"**).
3. Agent mode can create/edit files across the repo, run terminal commands (with your approval), and iterate on test failures.

## Step 4 — First prompt (don't repeat the rules — the instructions file already has them)
Paste this into Copilot **Agent** chat:

> Read `AGENTS.md`, `docs/00_README.md`, `docs/02_ROADMAP.md`, and `CONTINUE_HERE.md`.
> Milestone 1 is done (11 tests passing). Implement **Milestone 2 — Market Data + Charts**
> per the roadmap, `docs/04`, `docs/05`, and `docs/16`. Add tests and keep `docker compose up` working.

## Step 5 — Confirm it's using the agent
- After it replies, check the **References** section of the response — you should see `copilot-instructions.md` / `AGENTS.md` listed. That proves the agent rules were included.
- Review changes in the **Changes** tab before accepting. Approve terminal commands individually (don't blind-auto-approve).

---

## How this maps to other tools (already set up too)
| Tool | File it reads (present in repo) |
|------|--------------------------------|
| **Copilot** | `.github/copilot-instructions.md` or `AGENTS.md` |
| **Cursor** | `.cursor/rules/algo-platform.mdc` → `AGENTS.md` |
| **Claude Code** | `CLAUDE.md` → `AGENTS.md` |
| **Codex** | `AGENTS.md` |

So whichever you open, the same rules apply.

---

## Notes / gotchas
- Custom instructions **guide** the model — they don't replace code review or tests. Always review the **Changes** tab.
- Agent mode uses more tokens than Chat mode; monitor usage in GitHub → Settings → Copilot → Usage.
- If the instructions file isn't being picked up: confirm the selected harness is **Copilot**, the workspace root is correct, and the file is at `.github/copilot-instructions.md`.
- Keep **`AGENTS.md`** as the single source of truth; the Copilot/Cursor/Claude files just point to it.
