# 24 — Adding a Broker (generic framework guide)

The platform is not tied to any broker. A broker is a plug-in behind one contract (D90, D92). The engines, the live runner, the risk engine and the API never name a broker. Flattrade is the first plug-in; any other (Dhan, Zerodha, Angel One, Upstox, Fyers, a data vendor, a simulator) is added the same way, with **no change outside its own module**.

## 1. The pieces

| Piece | File | What it is |
|---|---|---|
| Contract | `backend/app/brokers/contract.py` | `BrokerDescriptor` (id, name, auth kind, capabilities, the fields a user fills in) and `BrokerIntegration` (`validate`, `login_url`, `check`) |
| Live contract | `backend/app/brokers/live.py` | `LiveStack`: session, feed, login, REST quote pull, instrument master, exchange codes, ping, diagnostics. `LiveFeed` and `BrokerSession` protocols |
| Registry | `backend/app/brokers/registry.py` | `register()`, `get()`, `descriptors()` |
| Connections | `backend/app/brokers/service.py`, table `broker_connections` | Per-user saved brokers; secrets encrypted (D91); one live connection per user |
| Runtime | `backend/app/live/runtime.py` | Builds the `LiveStack` from the live connection's broker |
| Conformance kit | `backend/tests/broker_kit.py` | `assert_conforms()` + `ExampleBroker`, the smallest valid plug-in |
| First plug-in | `backend/app/brokers/flattrade.py` (+ client/feed in `backend/app/live/`) | Reference implementation |

Capabilities a broker may declare: `live_quotes`, `live_depth`, `quote_snapshot`, `history_intraday`, `history_daily`, `option_chain`, `instrument_master`. There is **no order capability** (D75): the platform is paper-only until real-money trading is separately approved.

Auth kinds: `redirect` (user logs in on the broker's page; the broker redirects back with a one-time code) and `token` (user pastes an access token).

## 2. Steps to add a broker

1. **Research (owner or AI with web access):** from the broker's official docs record: login flow, token lifetime, REST base URL, quote endpoint, WebSocket URL and message format, instrument-master download and columns, exchange codes, rate limits, cost, and whether a static IP is needed. Write it as a short section in a new `docs/brokers/<id>.md`. Mark anything unconfirmed.
2. **Module:** create `backend/app/brokers/<id>.py` with a `BrokerDescriptor`, a class implementing `validate`, `login_url`, `check`, and (if it has live data) `build_live(context) -> LiveStack`. End the module with `registry.register(<Class>())`.
3. **Normalize:** the feed converts every tick to `app.live.quotes.Quote` (Decimal prices; a missing side is `None`, never 0) and stores it with `QuoteBook.put(quote)`, then calls `context.on_quote(quote)`. Timestamps become UTC.
4. **Register:** add one import line in `registry._load_builtin()`.
5. **Instrument master:** if the file layout differs, add a column map in `backend/app/fno/layouts.py`. Never guess columns: run `scripts/inspect_fno_file.py` on a real file.
6. **Tests:** add a sample to `SAMPLES` in `tests/test_broker_framework.py` (the kit then runs on it automatically), plus tests for the wire format using recorded frames and `httpx.MockTransport`. No real network in tests.
7. **Real check (owner only):** create the connection in the Connections screen, set it live, log in, and run the diagnostics route. Record the results in `docs/brokers/<id>.md`.

Rules: market data only; secrets only through the connection's secret fields (never logged, never returned); rate limit and retry with the helpers in `app/data/adapters/broker.py`; one data source per series.

## 3. What the framework guarantees

- The Connections screen builds its form from the descriptor: no UI change per broker.
- The runner uses only `LiveStack`: `tests/test_broker_framework.py` proves a second broker feeds the runner with its own exchange codes and quotes.
- Switching the live broker while the runner is running sets `restart_needed` (a feed is not swapped under running deployments).
- Limit today: one live feed per backend process (D80). Per-user feeds in one process are a later step.

## 4. Copilot prompt: add a broker integration

Use this when a broker is actually needed. Replace `<BROKER>` and `<id>`.

```text
Read AGENTS.md, docs/21_DEV_OPERATING_MODEL.md and docs/24_ADDING_A_BROKER.md.
Agent: data-dev · Skill: data-adapter

TASK: Add <BROKER> as a market-data broker integration with id "<id>".

Step 0 — research, then STOP for my OK:
- From <BROKER>'s official API docs only, write docs/brokers/<id>.md: login flow and auth kind (redirect or token), token lifetime, REST base URL, quote endpoint, WebSocket URL and message format (connect, subscribe, unsubscribe, heartbeat, tick fields), instrument-master download URL and columns, exchange codes, rate limits, data cost, static-IP rules. Link each fact. List what is NOT confirmed. Do not guess.

Build (after my OK):
1. backend/app/brokers/<id>.py: BrokerDescriptor (fields, capabilities, auth, daily_login, data_cost), a class with validate / login_url / check and build_live(context) -> LiveStack, then registry.register(...). Copy the shape of tests/broker_kit.py::ExampleBroker and app/brokers/flattrade.py.
2. Client and feed in backend/app/brokers/<id>_client.py and <id>_feed.py: market-data endpoints only, behind an allowlist like ALLOWED_ENDPOINTS in app/live/flattrade_api.py. Convert every tick to app.live.quotes.Quote (Decimal; a missing side is None, never 0; timestamps to UTC), store with QuoteBook.put, then call context.on_quote. Reconnect with deterministic backoff; rate limit and retry with app/data/adapters/broker.py helpers.
3. Add the import to registry._load_builtin() and a sample to SAMPLES in tests/test_broker_framework.py so the conformance kit runs on it.
4. Tests with recorded frames and httpx.MockTransport only: login success/refusal, token expiry, tick parsing (partial updates, zero price → None), subscribe/unsubscribe frames, stale detection, REST quote pull, no secret in any log, status or error. No real network.
5. Instrument master: only if the layout differs, add a column map in app/fno/layouts.py from a real file's header (scripts/inspect_fno_file.py). If no real file is available, leave it and say so.

Hard rules: no order, position, funds or margin endpoint, method or capability (D75; tests/test_live_no_orders.py and the kit enforce it). Never read .env. Never call the real broker. Do not change app/live/runner.py, app/live/runtime.py or any engine: if you think you must, stop and explain why.

Finish with ruff, mypy, pytest and the verify-and-report report. List what only a real login can confirm.
```
