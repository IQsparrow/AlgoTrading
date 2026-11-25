# 14 — Developing With Any AI Tool (Cursor, Copilot, Claude Code, etc.)

**Yes — you can develop this project with any AI coding tool, and the same agent rules travel with it.**

The agent is not locked to one tool. It's defined as plain files committed to the repo, and each popular AI tool reads its own file — all of which point to the same single source: **`AGENTS.md`**.

## How each tool picks up the agent

| Tool | File it reads (already in repo) | Result |
|------|---------------------------------|--------|
| **Cursor** | `.cursor/rules/algo-platform.mdc` | Auto-applies → points to `AGENTS.md` |
| **GitHub Copilot** (VS Code) | `.github/copilot-instructions.md` | Used as custom instructions → points to `AGENTS.md` |
| **Claude Code** | `CLAUDE.md` + `AGENTS.md` | Reads both |
| **Codex / Windsurf / Aider / others** | `AGENTS.md` (growing standard) | Reads directly |
| **Sahaa** | `.sahaa/skills/algo-platform-dev/SKILL.md` | The master skill (can create new skills) |

All of these say the same thing: *read `docs/`, follow the roadmap, obey the non-negotiable rules.*

## Why this works on any machine / any tool
- These files are committed to Git, so after `git clone` every tool finds its config automatically.
- `docs/` (the full plan) and `.sahaa/skills/` (the Sahaa agent) are committed too.
- So whether you open the repo in Cursor, VS Code+Copilot, Claude Code, or Sahaa — the AI gets the same context and rules.

## One thing to keep in sync
`AGENTS.md` is the **single source**. The Sahaa skill mirrors it. If you change core rules, update **`AGENTS.md`** first, then the Sahaa skill. The thin pointer files (Cursor/Copilot/Claude) rarely change because they just reference `AGENTS.md`.

## Feature differences (be aware)
- **Sahaa** can *create new reusable skills* on the fly (stored in `.sahaa/skills/`). Other tools follow `AGENTS.md` but don't have that exact "skill-creation" mechanism — with them, "create a reusable pattern" just means writing a shared module/helper and noting it.
- Capabilities (autonomy, tool access, context size) vary by tool, but the **rules and plan are identical** everywhere.

## Recommendation
Use whichever tool you prefer per task; they all stay consistent because they read the same committed agent + docs. For skill-based automation (auto-generating add-indicator / add-strategy-node recipes), prefer Sahaa; for everything else, any tool works.
