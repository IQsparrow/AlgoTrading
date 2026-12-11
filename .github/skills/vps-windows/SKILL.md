---
name: vps-windows
description: How to run things on the owner's Windows VPS (native, no Docker), where the app and the MT5 terminal share one machine. Use at the start of every task run on the VPS.
---
# VPS (Windows, native)

Layout: the repository is the working folder; scratch files go in a `scratch` folder **beside** the repository, never inside it. The MT5 terminal and its bridge run on this machine and talk to the app at `http://127.0.0.1:8000`.

Start of every task
1. `git pull origin main`. Check `git status` is clean. Note the newest migration number.
2. One Copilot task at a time in this folder. If another task's files are uncommitted, stop and ask.

Commands (PowerShell, from the repository)
- Backend: `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`, `backend\.venv\Scripts\ruff.exe check .`, `backend\.venv\Scripts\mypy.exe app`, `backend\.venv\Scripts\alembic.exe upgrade head | downgrade -1 | check` (run from `backend`).
- Postgres-marked tests need `TEST_POSTGRES_URL` set for that run; say whether they ran.
- Frontend (add Node and Git to `PATH` for the session first): `node node_modules\typescript\bin\tsc -b`, `node node_modules\eslint\bin\eslint.js .`, `node node_modules\vitest\vitest.mjs run`, `node node_modules\vite\bin\vite.js build` (run from `frontend`).
- The full backend suite takes several minutes: run it in the background and read the last lines when it ends.
- Bridge compile: `MetaEditor64.exe /compile:"<path>\AlgoBridge.mq5" /log:"<scratch>\compile.log"`, then read the log (it is UTF-16).

Rules that came from real mistakes
- **Edit files with the editor tool, not PowerShell string replacement.** Files mix CRLF and LF; scripted replaces have silently missed or dropped lines. After any scripted edit, re-read the changed lines.
- **Stop only what you started.** Restart the backend by the process listening on port 8000 that you launched; never `Stop-Process` by name, and never stop the MT5 terminal's or another user's processes without saying so first.
- Switches for a walk are environment variables of the backend process you start; restart without them afterwards (see `demo-walk`).
- A new bridge build loads only after the terminal is closed and restarted (see `mt5-bridge`).
- `git push origin main` with prompts off; if it fails for credentials, say so and stop. Never ask for credentials.
- Do not open firewall ports or expose the app to the internet.
- **Launchers hold no secrets.** A start script (such as `start-native.ps1`) never contains `DATABASE_URL`, a password, a key or a token; the backend reads them from `.env`. Do not print a launcher's contents to find out; search it for the variable names only. (The I-2 walk found a database password inside the launcher, docs/20 section 15.)
- Switches the walk needs (`LIVE_FEED_ENABLED`, `LOGIN_REMINDER_ENABLED`) may also be set by the launcher; if the Connections screen says "The live feed is not started on this server", the backend process did not get `LIVE_FEED_ENABLED=true`.
