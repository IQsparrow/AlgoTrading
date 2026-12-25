# OrderFlow — running it on a server

Written in phase 13 (OF-1301, OF-1302). What was measured is in `TEST_PLAN.md` section 6. What has not been run on a real server is marked **Not run yet**; it needs the owner's VPS (OF-103).

## 1. What the feed needs

- Outbound HTTPS and WebSocket to Binance USD-M Futures (public data, no key). Nothing listens for the internet: the app stays on `127.0.0.1`, a reverse proxy with TLS is the only thing in front (docs/08). Do not open a firewall port for it.
- A data folder for the recordings. Three recorded hours of gold took 4 MB raw (about 30 MB a day, to be confirmed with a whole day), so the 14 days kept are well under a gigabyte. Under 10 GB free the screen warns; under 5 GB the recording ends and says why.
- PostgreSQL 16 for the packed minutes, runs and quality events.
- The owner presses `Start` once. After that the feed, the recording and open paper runs **resume by themselves** whenever the server starts (`_resume_orderflow`, OF-202).

## 2. Docker (the production override)

```bash
docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml --env-file .env up -d --build
```

What phase 13 fixed in `infra/docker-compose.prod.yml`: the backend's volume list is replaced in that file, and it dropped `../data/orderflow`, so recordings would have lived inside the container and been lost with it. It is back, and every service now has `restart: unless-stopped`, so the stack and the feed return after a reboot or a crash. A test (`tests/test_orderflow_deploy.py`) fails if either goes missing. `docker compose config` on the merged files shows the mount, four restart policies and one published port (the frontend, on loopback).

**Not run yet:** a real reboot of a server with this file (reboot walk, section 6).

## 3. Windows, without Docker

The MT5 VPS is a Windows machine, so this is the likely home. Written from the project's VPS rules; **Not run yet.** A launcher holds no secret: the backend reads `.env`.

1. Install PostgreSQL 16 and create the database and user as in `.env`. Install Python 3.11 (the Docker image's version), then `python -m venv backend\.venv` and `backend\.venv\Scripts\pip install -e backend`.
2. `.env` beside the repository: `DATABASE_URL`, `ORDERFLOW_DATA_DIR=D:\algo-data\orderflow` (a disk with room), and the other keys of `.env.example`. Never put them in a launcher.
3. From `backend`: `.venv\Scripts\alembic.exe upgrade head`.
4. A launcher (`start-server.ps1`, kept outside Git) runs `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` from `backend`, with no `--reload`.
5. Task Scheduler: a task that runs the launcher **At startup**, whether or not anyone is signed in, restarting on failure every minute. Stop only that task's process, never every `python.exe`.
6. A second task, daily, runs `python -m scripts.orderflow_backup --to D:\backups\orderflow` from `backend` (section 5).

## 4. After a restart

The server closes the recordings a stopped server left open (`recover`), starts the feed again if the owner left it running, and resumes open paper runs from their saved state. The time without a book is named in the replay and in Data health, and a backtest or a paper run does not trade in it. Each restart costs about 5 seconds of unrecorded book; do not restart for no reason, and do not use `--reload` where recordings matter.

## 5. Backup and restore

```bash
cd backend
python -m scripts.orderflow_backup --to /backups/orderflow          # recordings and a database dump
python -m scripts.orderflow_backup --to /backups/orderflow --no-database
```

- Recordings: each finished Parquet file is copied once (they never change afterwards); a file still being written waits for the next run.
- Database: `pg_dump` must be installed; the password goes in the environment, never on the command line. The newest 14 dumps stay (`--keep`).
- Restore is done by a person: `python -m scripts.db_backup restore algo_<time>.dump --into <database>`, then copy the `raw` folder back under the data folder. It loads all or nothing, and leaves out the one setting (`transaction_timeout`) that the backend image's PostgreSQL 17 tools write and a 16 server refuses. Restoring over the app's own database needs `--replace-app-database`, with the app stopped. In Docker the dump folder must be a mounted one, or it goes with the container. Walked on 26 Dec 2026 into an empty database and again over it: 61 tables and every row count equalled the original. Pinned recordings are never deleted by the app.
- A database dump alone: `python -m scripts.db_backup backup` (into `backend/backups`, which Git and Docker builds ignore). Keep `CREDENTIALS_KEY` from `.env` apart from the dumps: the saved broker keys cannot be read without it.
- Backups hold market data and, in the database, everything else of the app. Keep them off public storage.

## 6. Measuring on the server

```bash
cd backend
python -m scripts.orderflow_load replay --passes 3                  # how fast the engines take recorded time
python -m scripts.orderflow_load stats --hours 168 --out /data/orderflow/load-stats.jsonl   # memory, CPU, open files, disk, for a week
python -m scripts.orderflow_load report /data/orderflow/load-stats.jsonl
python -m scripts.orderflow_check --hours 24 --out /data/check.jsonl   # the feed itself: delay, faults (OF-204)
```

A week on the VPS is inside its limits when `report` shows memory flat after the first hour (about 0 MB an hour), CPU median under 5 %, open files not growing, free disk above the warning, and no unexplained gap in Data health.

**Reboot walk (OF-1302), not run yet:** with the feed running and recording, reboot the server and do nothing. Within five minutes `Forex › OrderFlow` shows the feed `Valid`, a new recording session has begun, an open paper run goes on, and the gap is listed once.
