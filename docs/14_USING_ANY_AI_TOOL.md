# 14 — Developing With Any AI Tool

The rules live in one file, `AGENTS.md`. Each tool has a small file that points to it, so the rules never drift.

| Tool | File it reads | Notes |
|---|---|---|
| GitHub Copilot (VS Code) | `.github/copilot-instructions.md`, `.github/instructions/*`, `.github/agents/*`, `.github/skills/*` | Daily development |
| Claude Code | `CLAUDE.md` → `AGENTS.md` | Planning, specs, review, framework work |
| Cursor | `.cursor/rules/algo-platform.mdc` → `AGENTS.md` | Optional |
| Sahaa | `.sahaa/skills/algo-platform-dev/SKILL.md` → `AGENTS.md` | Optional |

## Checking that Copilot sees the files
1. Open the repo folder itself as the VS Code workspace root.
2. Command Palette → "Chat: Open Customizations" (or the gear in the Chat view). The instructions, agents and skills from `.github/` should be listed under Workspace.
3. If custom agents do not appear in the agent picker, tell Copilot: "Act as `.github/agents/<name>.agent.md`". The routing table in `AGENTS.md` also makes it choose the role from a plain prompt.

How the tools share the work: `docs/21_DEV_OPERATING_MODEL.md`.
