---
name: repo-hygiene
description: Keep the repository clean. Use at the end of a phase, weekly, or when asked to clean up, remove unused files, or organise the repo.
---
# Repo hygiene

Follow `docs/23_MAINTENANCE.md`. Steps:

1. `make hygiene` and read the output. `git status` must show only intended changes.
2. Look for: files nobody imports or links, duplicate docs, one-off scripts, commented-out code, unused dependencies (`npm ls`, imports vs `pyproject.toml`), stale TODOs, test accounts or data left in docs.
3. Before deleting anything: search for references (`git grep <name>`), read the file, and check it is not a fixture, migration, or config. **Never delete:** migrations, `.env*`, `data/`, anything under `tests/fixtures/`, the decision log, or files changed by another tool that are not committed yet.
4. Delete with `git rm` (history keeps it). One commit: `chore(repo): <what and why>`.
5. Update links and indexes that pointed at removed files (`docs/00_README.md`, `README.md`, `AGENTS.md`).
6. Run `make check`. Report what was removed, what was kept and why, and anything you were unsure about (ask instead of deleting).
