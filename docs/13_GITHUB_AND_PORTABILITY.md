# 13 — GitHub & Cross-Machine Portability

> Updated 2026-11-27: the agent rules now live in `AGENTS.md`, with role agents and skills in `.github/` (see `docs/14` and `docs/21`). Where this file says "`.sahaa/skills/`", read "`AGENTS.md` + `.github/`".

Goal: after development, the whole project (code + docs + the master dev agent skill) lives on GitHub so you can clone it on **any machine** and continue, and so a fresh machine can run it with one command.

## 1. One Master Dev Agent (not three)

You call a **single** agent: **`algo-platform-dev`** (`.sahaa/skills/algo-platform-dev/SKILL.md`).
- It reads the requirement, loads `docs/` as source of truth, **reuses** existing skills, and **creates new skills on the fly** when a repeatable pattern appears (add-indicator, add-strategy-node, add-data-adapter, etc.).
- The earlier "3 skills" are **not** pre-created — the master agent generates them only when first needed, so they stay accurate.
- Because `.sahaa/skills/` is committed to the repo, the agent + any skills it creates travel with the project to every machine.

## 2. What goes in Git
```
Algo Trading/
├── .sahaa/skills/           # master agent + generated skills  ✅ committed
├── docs/                    # full plan                        ✅ committed
├── backend/ frontend/ infra/  (added from M1)                 ✅ committed
├── .gitignore                                                  ✅ committed
└── README.md (root)                                            ✅ committed
```
**Never committed:** `.env` / secrets, `node_modules/`, `__pycache__/`, build artifacts, large data files, DB volumes (see `.gitignore`).

## 3. Initial GitHub setup (run once)
```bash
cd "/Users/ragul-22920/Algo Trading"
git init
git add .
git commit -m "chore: project plan, docs, and master dev agent"
# create an empty repo on GitHub named e.g. dual-market-algo (private)
git branch -M main
git remote add origin git@github.com:<you>/dual-market-algo.git
git push -u origin main
```
Use **private** repo (trading logic + future keys). Prefer SSH keys or a GitHub PAT.

## 4. Continue on a different machine
```bash
git clone git@github.com:<you>/dual-market-algo.git
cd dual-market-algo
cp .env.example .env         # fill in local secrets (added in M1)
docker compose -f infra/docker-compose.yml up --build
```
- The `.sahaa/skills/` folder is present → open the project and call the **algo-platform-dev** agent to continue exactly where you left off.
- All decisions/specs are in `docs/`, so context is never lost between machines.

## 5. Branch & commit conventions
- `main` = stable; feature branches `feat/m2-market-data`, `fix/...`.
- Conventional commits: `feat:`, `fix:`, `docs:`, `chore:`, `test:`.
- Each milestone = its own PR with passing CI before merge.

## 6. VPS deployment (production, later)
```bash
# on the VPS
git clone <repo> && cd dual-market-algo
cp .env.example .env   # production secrets
docker compose -f infra/docker-compose.yml up -d --build
# reverse proxy (Caddy/Nginx) terminates TLS in front of the stack
```
CI (GitHub Actions, docs/10) runs lint/type/test on every push; optional deploy step can SSH to the VPS and `git pull && docker compose up -d`.

## 7. Acceptance
- [ ] Repo pushes to GitHub (private).
- [ ] Fresh clone runs via `docker compose up` after `.env` is filled.
- [ ] `.sahaa/skills/` + `docs/` present on clone → agent can continue.
- [ ] No secrets committed (CI secret-scan passes).
