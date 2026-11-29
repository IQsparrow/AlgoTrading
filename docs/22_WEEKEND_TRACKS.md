# 22 — Weekend build: two tracks (28–29 Nov 2026)

Two tools build at the same time on `main` in the same folder. To avoid clashes the work is split by folder.

| Track | Tool | May edit | Must not edit |
|---|---|---|---|
| **A — Framework and backend** | Claude | `backend/**`, `infra/**`, `docs/**`, `.env.example` | `frontend/**` |
| **B — UI** | GitHub Copilot | `frontend/**` only | `backend/**`, `infra/**`, `docs/**`, `.env*`, migrations |

## Rules for both tracks

- **Commit only your own files:** `git add frontend/<paths>` (Track B) — never `git add -A`, `git add .` or `git commit -a`. The other tool has unfinished files in the same folder.
- Never `git stash`, `git reset`, `git checkout -- <file>`, `git clean` or switch branches. If `git status` shows files you did not change, leave them alone.
- Never read `.env`. Never set `LIVE_RUNNER_ENABLED=true`. Never call a broker.
- Track B needs a backend change? Stop that task, write the needed route and response shape in the report, and go to the next task.
- One task per chat. End each task with the `verify-and-report` report. Frontend checks only for Track B: `npm run lint`, `npm run test`, `npm run build`.
- Do not restart or rebuild the Docker backend (Track A does that). The frontend dev server may be restarted.

## Design to follow (all Track B work)

Every screen follows `docs/25_UI_DESIGN.md` (principles, navigation, shell, tokens, components, per-screen layout, responsive rules). The visual reference is the design canvas "Algo Platform UI Design" (six artboards: Chart, Deployments, Strategies, Backtest result, Connections, Phone). Where a task below and `docs/25` differ, `docs/25` wins.

**New order for Track B** (replaces the order below; task text stays valid):
1. **UI-01 Tokens and shell** = B-01, built to `docs/25` §3–§4: replace the `:root` variables in `styles.css` with the §4 tokens (keep old names as aliases), load Inter and IBM Plex Mono, build the sidebar (Trade · Build · Run · System), the top bar (mode badge, market status, IST clock, feed pill, kill switch, user menu) and the banner stack. Move the Connections tab into System.
1a. **UI-00 Sign-in screen** (`docs/25` §6.0, canvas artboard "7 · Sign in"): two-panel layout, no prefilled email, Show/Hide password, error and network states, session-ended notice, phone layout (form only). Tests for the error-message helper and the session-ended notice.
2. **UI-02 Shared components** (`docs/25` §5) in `frontend/src/components/ui/`: Badge, StatusPill, KpiCard, DataTable, Money/Delta, form field, Button, ConfirmDialog, Banner, EmptyState, Tabs, Drawer, Toast; helpers in `src/lib/format.ts` (money, delta, IST time, percent from a fraction string; no float math on money). Vitest for every helper and component state.
3. Restyle existing screens to the shell and components, one task each: Chart (§6.1), Deployments (§6.5), Strategies (§6.3, with B-07), Backtests as its own screen (§6.4), Option chain (§6.2), Connections (§6.8, restyle B-20: list + right drawer).
4. New screens: B-21 Charges and margin, B-23 AI, B-25 Users and Account, B-22 Signals, B-06 Journal.
5. B-03 drawing tools, B-04 watchlists, B-05 multi-chart, then B-02 mobile pass and B-08 polish.

Acceptance for every UI task, on top of its own: uses only the §4 tokens and §5 components; loading, empty and error states; no horizontal page scroll at 360, 768 and 1280 px; source, mode, rate and AI labels visible where the API provides them; owner-only controls disabled with "Owner only" for members.

## Track B tasks (Copilot, in this order)

Agent for all: `frontend-dev`. Skill: `ui-component`. Read `docs/16_CHART_INTERACTION_AND_REPLAY.md` for chart work.

### B-01 App shell and navigation
- Goal: the app has a proper layout that scales to many screens.
- In scope: replace the row of top buttons with a left sidebar (icons + labels, collapsible) grouped as **Trade** (Trading, Option chain), **Build** (Strategy Studio, Backtests), **Run** (Paper, Daily summary), **System** (Connections, Settings). Keep the PAPER badge and backend health in a slim top bar. Remember the last view in `localStorage`. Add empty placeholder pages for **Connections** and **Settings** ("Coming soon").
- Out of scope: routing library, new backend calls.
- Acceptance: every existing screen still opens and works; view survives a reload; keyboard focus order is sensible; tests for the nav state helper.

### B-02 Mobile and small-screen layout
- Goal: usable on a phone (≥ 360 px wide) and a tablet.
- In scope: responsive CSS for the shell, Trading screen (chart full width, watchlist as a drawer), Paper, Option chain (horizontal scroll with sticky strike column), Daily summary. Sidebar becomes a bottom tab bar or a hamburger drawer under 768 px.
- Acceptance: no horizontal page scroll at 360, 768 and 1280 px; tap targets ≥ 40 px; desktop layout unchanged.

### B-03 Chart drawing tools
- Goal: draw on the chart like TradingView basics.
- In scope: horizontal price line, trend line (two points), vertical time line, rectangle; select, move, delete; a small drawing toolbar; drawings saved per instrument + timeframe in `localStorage` (versioned key) behind a small `drawingsStore` module so the storage can move to the backend later. In replay mode, a drawing is shown but never reveals bars after the cursor.
- Out of scope: Fibonacci tools, text notes, backend storage.
- Acceptance: drawings survive reload and timeframe switch back; delete works; unit tests for the store and the geometry helpers.

### B-04 Saved watchlists
- Goal: several named watchlists.
- In scope: create, rename, delete lists; add/remove/reorder instruments; choose the active list; stored in `localStorage` behind a `watchlistStore` module (same reason as B-03). Keep the existing search and the IDX/EQ/ALL chips; add FUT/OPT chips if the instruments API already supports the filter.
- Acceptance: lists survive reload; empty-list state; tests for the store.

### B-05 Multi-chart layout
- Goal: 1, 2 (side by side) or 4 (2×2) charts on the Trading screen.
- In scope: layout picker; each pane has its own instrument and timeframe; one pane is "active" (toolbar and watchlist clicks apply to it); optional "sync crosshair time" toggle; layout saved in `localStorage`. Live polling must not multiply needlessly: one poll per distinct instrument+timeframe.
- Acceptance: switching layouts keeps pane settings; replay works in the active pane only and other panes pause live polling while replay runs; tests for the layout state helper.

### B-06 Trade journal view (read-only first)
- Goal: review trades comfortably.
- In scope: a Journal page under **Run** that lists paper executions/trades from the existing paper API (account picker, date range, symbol filter), with per-trade P&L, costs, exit reason, and a per-day subtotal. Notes and tags per trade stored in `localStorage` behind a `journalNotesStore` module. CSV export of the visible rows (client-side).
- Out of scope: new backend routes. If a needed field is missing from the API, list it in the report.
- Acceptance: filters work; CSV opens in a spreadsheet with correct numbers (no float math: use the API strings); tests for the filter and CSV helpers.

### B-07 Strategy Studio usability
- Goal: build a strategy without touching JSON.
- In scope: form controls for everything the DSL already supports (entry/exit conditions with indicator, operator, value; stop, target; sizing; session filter; option selector fields; short actions), kept in sync with the JSON editor both ways; inline display of the validator's path-addressed errors next to the matching field; "Duplicate strategy" and "New from template".
- Out of scope: new DSL features (those are backend tasks).
- Acceptance: a strategy can be created, validated and saved using only the form; JSON and form stay in sync; tests for the form↔DSL mapping.

### B-08 Polish pass
- Loading, empty and error states on every data view; consistent number/date formatting (IST); names instead of IDs everywhere; a consistent PAPER / LIVE PAPER / SYNTHETIC / REAL badge component; dark/light theme toggle saved in `localStorage`.

## Track B tasks that wait for Track A (Claude will publish the API contract here)

| ID | Screen | Waits for |
|---|---|---|
| B-20 | Connections: add broker, enter keys, test, connect, status | **Done** (`1c0e68d`) — contract below |
| B-21 | Settings: charges and margin (rate sets) | **Done** (`97b4dbe`) — contract below |
| B-22 | Signal sources (outside signals) | **Done** (`24e1f39`) — contract below |
| B-23 | AI assistant panel | **Done** (`84c115a`) — contract below |
| B-24 | Forex workspace — **built by Claude at the owner's request (2026-11-28)**: pairs and chart with bid/ask, calculators, Forex backtest, sidebar group and GLOBAL-SIM badge. Bar replay and `market_sessions` in the strategy form editor were added in B-24b | A-12 API |
| B-25 | Users and account screen | **Done** (`f12a2df`) — `GET /auth/me` → `{id,email,role}`; `POST /auth/password` `{current_password,new_password}` → 204; owner only: `GET /users` → `{items:[{id,email,role,is_active,created_at}]}`, `POST /users` `{email,password (≥12 chars),role?}`, `PATCH /users/{id}` `{role?,is_active?,password?}`. Hide owner-only controls (ingest, global kill switch write, test alert, live broker login/logout, Set live, Users) when `role` is `member`; a `403 FORBIDDEN` means owner only |
| B-26 | Strategies: Import (rule document or signal list → unsaved draft); bot analysers `trade_history` and `bot_text` (D109) add options, an evidence view and a ranked-candidates table | **Done** — import drawer (`518af30`) and analysers `trade_history` and `bot_text` (options, evidence view, ranked-candidates table, AI consent, Settings → AI link and Retry); contract below |
| B-28 | Backtests: parameter sweep (grid, in-sample / out-of-sample table) and the premium-source label on option runs | **Done** — Run / Sweep tabs, "Use these values" opens an unsaved draft in Strategies, REAL/MODEL PREMIUMS badge; Forex pairs too (Market choice with the Forex options) — contract below |
| B-29 | Strategies: partial-exits block and option legs list in the editor (rule document 1.5); Backtests: rows grouped by position, legs shown (D111) | **Done** — editor blocks and presets, positions table with legs, margin and level-test notes, "backtest only" on the deploy form. Walked at 1280 and 360 px with the docs/28 examples; saved versions open in the form (they return absent blocks as null); BACKTEST_ONLY_FEATURE refusal shown in plain words on the paper and Forex screens — contract below |

### B-20 Connections screen — API contract (A-01/A-02 done, D90/D91)

All routes need the app bearer token. Base: `/api/v1`. Secrets are write-only: no route returns them.

| Method and path | Body | Returns |
|---|---|---|
| `GET /brokers` | – | `{items:[{id,name,auth:"redirect"|"token",capabilities:[..],fields:[{name,label,secret,required,help,choices}],docs_url,notes,daily_login,data_cost,orders:false}]}` |
| `GET /broker-connections` | – | `{items:[Connection]}` |
| `POST /broker-connections` | `{broker_id,label,values:{field:value}}` | `201 Connection`; `422` with `details.problems` |
| `GET /broker-connections/{id}` | – | `Connection` |
| `PATCH /broker-connections/{id}` | `{label?,values?}` — a secret left out is kept; `""` clears a non-secret | `Connection` |
| `DELETE /broker-connections/{id}` | – | `204` |
| `POST /broker-connections/{id}/live` | `{live:true|false}` | `Connection` (only one live per user) |
| `POST /broker-connections/{id}/check` | – | `{ok,message,live}` (`live:true` = the broker itself answered) |
| `GET /broker-connections/{id}/login-url` | – | `{url,redirect_url,is_live,auth}` |

`Connection` = `{id,broker_id,broker_name,label,config:{..non-secret..},secrets_set:[names],secrets_readable,is_live,live_since,last_check_at,last_check_ok,last_check_message,created_at}`.

Screen behaviour:
- Build the add/edit form from the broker's `fields` (password inputs for `secret:true`, a select when `choices` is non-empty, `help` as hint text). Never prefill a secret; show "saved" when its name is in `secrets_set` and "leave blank to keep".
- Show capability chips and `data_cost`, `notes`, `daily_login` ("log in every trading day").
- Row actions: Test (calls `/check`, shows the message), Set live / Stop live, Connect (only when live and `auth` is `redirect`: open `url` in the same tab; the existing callback returns to the app with `?flattrade=connected|error|missing-code`), Edit, Delete (confirm).
- Use the broker-neutral live routes: `GET /broker/live/status` (adds `broker_id`, `restart_needed`), `GET /broker/live/login-url`, `POST /broker/live/logout`, `GET /broker/live/diagnostics`. Show a banner "Restart the backend to switch broker" when `restart_needed` is true.
- If `secrets_readable` is false, show "Saved keys cannot be read; enter them again."
- Clarifications after B-20: `choices` is a list of plain strings. `GET /broker/live/diagnostics` returns broker-specific raw fields (`quotes`, `series_rows`, `series_first_rows`, `checked_at_utc` for Flattrade): show it as formatted JSON. Connect may use either `GET /broker/live/login-url` (the live connection) or the per-connection `login-url`; both return `url` and `redirect_url`. B-20 is done (`1c0e68d`); its row actions were not clicked in the walk because they act on a broker.

### B-23 AI assistant — API contract (A-10 done, D94)

Base `/api/v1/ai`, app bearer token on every route. The API key is write-only.

| Method and path | Body | Returns |
|---|---|---|
| `GET /providers` | – | `{items:[{id,name,fields:[{name,label,secret,required,help,choices}],models:[{id,label,tier}],default_model,docs_url,notes}],use_cases:["strategy_draft","explain_backtest"],default_monthly_token_budget}` |
| `GET /connections` | – | `{items:[AIConnection]}` |
| `POST /connections` | `{provider_id,label,secrets:{api_key},config:{monthly_token_budget?,model_strategy_draft?,model_explain_backtest?}}` | `201 AIConnection` |
| `PATCH /connections/{id}` | `{label?,secrets?,config?,is_default?}` — a secret left out is kept; `config` replaces the stored settings | `AIConnection` |
| `DELETE /connections/{id}` | – | `204` |
| `GET /usage` | – | `{month_start,input_tokens,output_tokens,calls,used_tokens,budget_tokens,remaining_tokens,configured}` |
| `POST /strategy-draft` | `{idea (1–4000 chars),timeframe?,segment?: "EQ"|"IDX"|"FUT"|"OPT"}` | `{valid,dsl_json,errors:[{path,message}],notes,attempts,refused,saved:false,usage}` |
| `POST /explain-backtest` | `{run_id,question?}` | `{run_id,text,refused,truncated,unverified_numbers:[..],trades_omitted,usage}` |

`AIConnection` = `{id,provider_id,provider_name,label,config,secrets_set,secrets_readable,is_default,created_at}`.
Errors (shape `{error:{code,message,details}}`): `409 AI_NOT_CONFIGURED`, `409 AI_BUDGET_EXCEEDED`, `502 AI_PROVIDER_ERROR` (`details.retryable`), `422` validation.

Screens:
- **Settings → AI:** provider form built from `fields` (password input for the key), model select per use case from `models`, monthly token budget, a usage bar from `/usage`, "Make default", delete. Never prefill the key.
- **Strategy Studio → "Draft with AI":** a text box for the idea, optional timeframe and segment, a Draft button with a clear busy state (a draft can take a minute). Show `notes`, load `dsl_json` into the existing form/JSON editor as an **unsaved draft**, and show `errors` next to the fields when `valid` is false. The user saves with the existing Save version button; the AI route never saves. If `refused`, say the provider declined and nothing was drafted. Label the result "AI draft — review before saving".
- **Backtest result → "Explain":** optional question box; render `text` as paragraphs; if `unverified_numbers` is not empty show a warning "These figures are not in the stored result: …"; if `trades_omitted` > 0 say how many trades the AI did not see. Label it "AI commentary".
- When the API returns `AI_NOT_CONFIGURED`, link to Settings → AI. Show token usage after each call from `usage`.

### B-22 Outside signals — API contract (A-06 done, D96)

Base `/api/v1`. All routes need the app bearer token except the webhook.

| Method and path | Body | Returns |
|---|---|---|
| `POST /paper/deployments` | existing body + `signal_source: "rules" | "external"` (default `rules`) | deployment, now with `signal_source` and `signal_webhook_enabled` |
| `POST /paper/deployments/{id}/signals` | `{action: "ENTER_LONG"|"ENTER_SHORT"|"EXIT", note?, at?, dedupe_key?}` | `201 Signal` |
| `GET /paper/deployments/{id}/signals` | – | `{items:[Signal]}` newest first |
| `POST /paper/deployments/{id}/signal-token` | – | `{token, webhook_path, body_example}` — the token is shown **once** |
| `DELETE /paper/deployments/{id}/signal-token` | – | `204` |
| `POST /signals/webhook` (no login) | `{token, action, note?, id?}` | `202 {accepted, signal_id, status}` |

`Signal` = `{id,deployment_id,source,action,received_at,status,status_reason,bar_ts,note}`; `status` is `PENDING`, `CONSUMED`, `IGNORED` or `EXPIRED`. Errors: `422` (rules deployment, bad action, index short, future date), `404` (not yours / unknown token), `429 TOO_MANY_SIGNALS`.

Screen behaviour:
- New deployment form: a "Signals come from" choice: **Strategy rules** or **Outside signals**. For outside signals explain: "The strategy's entry and exit rules are not used. Its timeframe, session, sizing, stop and target still apply, and every risk check still runs."
- On an outside-signal deployment: three buttons (Enter long, Enter short, Exit) that post a signal, each with a confirm; a signals table (time IST, source, action, status, reason, bar); a "Webhook" box with Create/Rotate/Revoke. After create or rotate show the token and a copyable JSON body once, with the warning "Copy it now; it is not shown again." Never store the token in localStorage.
- Explain timing next to the buttons: "A signal is decided when the current bar closes and fills at the next bar's open."
- Show a PAPER badge; these are paper trades only.

### B-21 Charges and margin — API contract (A-05 done, D97)

Base `/api/v1`, app bearer token. Reads are open to every user; writes are owner only (`403 FORBIDDEN` otherwise).

| Method and path | Body | Returns |
|---|---|---|
| `GET /rates` | – | `{rates_as_of,status:"RATES_TO_REVIEW"|"REVIEWED",caveat,rate_set:{version,label}|null,values,builtin_values,fields:[{key,label,kind:"amount"|"fraction"|"fraction_map",group:"fno"|"equity_intraday"|"margin"}]}` |
| `GET /rate-sets` | – | `{items:[RateSet]}` newest first |
| `POST /rate-sets` | `{label,values,rates_as_of:"YYYY-MM-DD",note?}` | `201 RateSet` (a DRAFT) |
| `PATCH /rate-sets/{id}` | `{label?,values?,rates_as_of?,note?}` — drafts only | `RateSet` |
| `DELETE /rate-sets/{id}` | – drafts only | `204` |
| `POST /rate-sets/{id}/activate` | `{reviewed: bool}` | `RateSet` (ACTIVE; the previous one becomes ARCHIVED) |
| `POST /rate-sets/use-builtin` | – | the `GET /rates` meta, back on built-in rates |

`RateSet` = `{id,version,label,status:"DRAFT"|"ACTIVE"|"ARCHIVED",reviewed,rates_as_of,note,values,created_at,activated_at}`.
`values` shape: top-level F&O keys as strings (`"gst": "0.18"`), `equity_intraday: {key: "…"}`, `margin_pct: {"NIFTY": "0.10", "DEFAULT": "0.15"}`. Send only values that differ from `builtin_values`. All numbers are strings; never send a float.

Screen behaviour (Settings → Charges and margin):
- Show the rates in force with a clear banner: "Built-in placeholder rates" or "Rate set v3 — label", the as-of date, and the `status` (a warning style for `RATES_TO_REVIEW`, with the `caveat` text).
- A form built from `fields`, grouped F&O / Equity intraday / Margin. Show each fraction also as a percent beside the input (display only; send the fraction string). Margin is an editable table of underlying → fraction with a required DEFAULT row. Highlight values that differ from `builtin_values`.
- Flow: New rate set (prefilled from the values in force) → Save draft → Activate, with a confirm that says "These rates apply to every user from the next fill. Stored results keep the rates they were made with." and a checkbox "I checked these against the exchange and broker schedules" (sends `reviewed`).
- History table of rate sets (version, label, status, as-of, activated). ACTIVE and ARCHIVED sets are read-only. A "Use built-in rates" button with a confirm.
- Members see everything read-only.

### Market status and holidays — API contract (D102; asked for in the UI-01 report)

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/v1/market/status` | – | `{exchange:"NSE", open, trading_day, session_open:"09:15", session_close:"15:30", now_ist, closes_at: ISO|null, next_open_at: ISO|null, holiday: string|null, holidays_loaded, live_paper_active}` |
| `GET /api/v1/market/holidays` | – | `{holidays:[{day:"YYYY-MM-DD", name}], holidays_loaded}` |
| `PUT /api/v1/market/holidays` (owner) | `{holidays:[{day, name?}]}` — replaces the whole list; weekend dates and duplicates are `422` | same as GET |

UI use:
- **Top bar**: "NSE open · closes 15:30" when `open`; else "NSE closed · opens Mon 09:15" from `next_open_at` (show in IST); when `holiday` is set, "NSE holiday: <name>". If `holidays_loaded` is false add a small warn mark with the tooltip "Holiday calendar not entered: weekdays are treated as trading days." Poll every 60 s.
- **Mode badge**: use `live_paper_active` from this route for PAPER / LIVE PAPER and remove the accounts-then-deployments polling.
- **System → Alerts or a new "Market calendar" block** (owner): a table of holidays with add, remove and Save (sends the whole list), plus a paste box that accepts lines of `YYYY-MM-DD name`. Members see it read-only.

UI-01 is accepted (`d5ff2a4`). Left from its report, to do in the tasks named: owner-only gating inside existing screens (Alerts "Send test alert", Connections Set live / Connect / Disconnect / Diagnostics, data ingest) → UI-03d; the three-row phone top bar → B-02.

### Strategy and risk changes for the UI (D99–D101)

- **Strategy form**: `context.exit_time` ("Exit all positions at", HH:MM IST, optional; needs `dsl_schema_version` "1.3"; set the version automatically when the field is filled). `risk.trailing_stop`: an on/off switch, method (percent / ATR) and value; ATR needs an ATR indicator and is disabled when an option selector is set. Remove any "trailing stops are not supported" text.
- **Exit reasons** now include `trailing stop hit` and `time exit` (show them like the others in trades, orders and "Exits by reason").
- **Risk limits form**: `PATCH /paper/accounts/{id}/risk-profile` accepts optional `max_trade_loss` (0 = no limit) and `max_daily_loss`; the account view returns both. Label: "Max loss per trade (at the stop)". A blocked entry shows the risk event `MAX_TRADE_LOSS`.
- **Templates**: a third template, "Manual and outside signals" (category `signals`). In the new-deployment drawer, when "Outside signals" is chosen, suggest it.

### Journal, signals and deployments — API additions (D103; asked for in the B-06 and B-08a reports)
**Closed trades.** `GET /api/v1/paper/accounts/{id}/trades?from=&to=&limit=` (login needed, own accounts only).
- `from` is inclusive and `to` exclusive, both on the exit time (ISO, with offset). `limit` 1–2000, default 500.
- Response: `{items:[trade], total, truncated, open:[lot]}`, newest exit first.
- trade: `{id, instrument_id, instrument:{symbol,segment,expiry,strike,option_type}, deployment_id, direction:"LONG"|"SHORT", qty, entry_order_id, entry_ts, entry_price, exit_order_id, exit_ts, exit_price, exit_day_ist:"YYYY-MM-DD", gross, costs, net, exit_reason}`. Money is a string. `id` is the same on every call, so local notes and tags can key on it.
- lot (still open): `{instrument_id, instrument, deployment_id, direction, qty, entry_ts, entry_price}`.
- UI: the Journal reads this route instead of fetching every order. Group by `exit_day_ist`. If `truncated`, say "Showing the newest N of TOTAL; narrow the dates". Existing local notes are keyed on order ids: migrate them once with `entry_order_id`/`exit_order_id`, or keep reading the old key as a fallback.

**Signals.** Every signal in `POST`/`GET …/signals` now carries `waiting_for_bars` (bool), `waiting_note` (text, empty when not waiting) and `last_bar_ts`.
- `waiting_for_bars` is true for a PENDING signal dated at or after the newest stored bar: it cannot be decided until newer bars arrive.
- UI: show an info line with `waiting_note` under such a signal and after sending one; keep the optional "Signal time (IST)" field for replaying history.

**Duplicate deployment.** `POST /paper/deployments` on an account and instrument that already has one still returns 422, now with `error.code = "DUPLICATE_DEPLOYMENT"` and `error.details.deployment_id`.
- UI: show "This account already runs a deployment on this instrument" with a link that selects it.

### B-24 Forex workspace — API contract, part 1 (A-12 done for P2.1 and P2.3, D104)
Forex is **simulation only** and lives in its own workspace with a `GLOBAL-SIM` badge (docs/17). Forex **backtests work** (part 2 below). Forex **paper trading is not part of this platform** (D105): a paper deployment on a pair is refused with `FOREX_NOT_AVAILABLE`, so never offer a pair in the Deployments screen.

| Route | Who | Returns |
|---|---|---|
| `GET /api/v1/fx/pairs` | login | `{badge:"GLOBAL-SIM", data_sources:[..], items:[pair]}` |
| `GET /api/v1/fx/pairs/{instrument_id}` | login | one pair |
| `POST /api/v1/fx/pairs/seed` | owner | `{created, items}`; creates missing default pairs |
| `DELETE /api/v1/fx/pairs/{instrument_id}/bars` | owner | `{removed}`; clears a pair so another data source can be loaded |
| `GET /api/v1/fx/market` | login | `{badge, as_of, is_open, trading_day, sessions:[..], closes_at, opens_at, hours}` |
| `GET /api/v1/fx/cost-model` | login | `{model, model_hash, fields:{name: help}, notes}` |
| `POST /api/v1/fx/position-size` | login | see below |
| `POST /api/v1/fx/estimate-costs` | login | see below |

- pair: `{instrument_id, symbol, name, base_currency, quote_currency, pip_size, point_size, quote_precision, contract_size, lot_step, lot_sizes:{standard,mini,micro}, typical_spread_pips, data_source}`. `data_source` is `""` (no bars yet), `fx_synthetic` or `fx_csv`: show a SYNTHETIC label for `fx_synthetic`.
- **Candles:** the normal `GET /candles` and `GET /live/candles` with the pair's `instrument_id`. A pair's rows have a **9th value: the spread** (ask minus bid, price units, string or null). OHLC is the **mid** price. Bid = price − spread/2, ask = price + spread/2. Format prices to `quote_precision` decimals. Intraday bars align to the UTC clock; a daily bar opens at 17:00 New York. The first request for a pair creates its synthetic history and can take a few seconds.
- **Instrument list:** `GET /instruments` no longer returns pairs; ask with `?exchange=FX`. The Indian watchlist must never show a pair.
- **Ingest:** `POST /data/ingest` accepts `source: "fx_synthetic" | "fx_csv"` for pairs (owner). CSV files are `{csv folder}/fx/{SYMBOL}_{timeframe}.csv`; headers are in `backend/app/fx/data.py` (`FxCSVAdapter`). One pair holds one source; a second source is refused until the bars are cleared.
- `POST /fx/position-size` body `{instrument_id, equity, risk_percent, stop_pips, account_currency, max_lots?, leverage?}`, all numbers **as strings**, currency a 3-letter code. Response `{symbol, account_currency, lots, units, stop_pips, pip_value_per_lot, risk_asked, risk_amount, too_small, notional, margin|null, rates_used:{pair: price}, data_source}`. If `too_small` is true the size is 0 lots: say the account is too small for this stop.
- `POST /fx/estimate-costs` body `{instrument_id, side:"BUY"|"SELL", lots, entry_ts, exit_ts, account_currency, model:{spread_pips?, slippage_pips?, commission_per_lot?, commission_currency?, swap_long_pips?, swap_short_pips?, max_spread_pips?}}`. Response `{symbol, account_currency, spread_pips_used, costs:{spread, slippage, commission, swap, nights, charged, total}, model, model_hash}`. `swap` negative means a credit.
- UI rules: a separate **Forex** group in the sidebar; the `GLOBAL-SIM` badge replaces the PAPER badge inside it; every figure from `fx_synthetic` data is labelled SYNTHETIC; say "Simulation only. No orders are sent to any broker."

### B-24 Forex workspace — API contract, part 2: backtests and strategy sessions (D105)
- **Run:** the normal `POST /api/v1/backtests` with a pair's `instrument_id` and an optional `fx` object: `{account_currency:"USD", leverage:"30", max_lots?, flatten_before_weekend:false, stop_out_level:"0.5", cost_model:{spread_pips?, slippage_pips?, commission_per_lot?, commission_currency?, swap_long_pips?, swap_short_pips?, max_spread_pips?}}`. Numbers **as strings**. `slippage_bps`, `cost_model`, `contract_mode` and `lots` are ignored for a pair. Sending `fx` for an Indian instrument is a 422.
- **Result:** the same routes and shape as an Indian run. Differences to render:
  - `config`: `symbol, account_currency, leverage, max_lots, flatten_before_weekend, stop_out_level, pip_size, contract_size, sizing_note`. All money in the result is in `account_currency`: show that code, never ₹ by default.
  - `cost_model`: the Forex fields plus `model_id:"fx_sim_v1"` and `model_hash`.
  - `costs_itemized`: `{commission, swap, total, spread, slippage, total_with_spread}`. `total` (commission + swap) is what was charged on top of the fills and equals `metrics.total_costs`. `spread` and `slippage` are already inside the fill prices: show them as "included in fills". A negative `swap` is a credit.
  - `data_snapshot.data_source`: label the whole result SYNTHETIC when it is `fx_synthetic`.
  - `GET /backtests/{id}/trades`: `qty` is units of the base currency; show lots = qty / 100000 (2 decimals). Per-trade Forex costs are under `costs_json.fx` if that route returns it; otherwise use the report trades.
  - Exit reasons add `closed before the weekend`, `stop out: equity below the margin level` and `end of test`.
- **Sizing in the rules means, for a pair:** `fixed_qty` = lots; `percent_capital` = position value as a percent of equity (100 = unleveraged); `risk_per_trade` = percent of equity lost at the stop. Show `config.sizing_note` near the size.
- **Strategy rules, schema version 1.4:** `context.market_sessions`: a list from `sydney, tokyo, london, new_york`; entries are decided only while one of them is in business hours. It requires `dsl_schema_version: "1.4"`. A strategy that uses it is refused on an Indian instrument. The form editor must keep the field when it syncs with the JSON, and should offer it only in the Forex workspace.
- **Errors to show as they come:** `BACKTEST_REFUSED` "no rate to convert X to Y" (the account currency cannot be reached from the stored pairs); the data-quality refusal is the same as for Indian runs.

### B-26 Strategy import — API contract (A-13 done, D106, `docs/26_STRATEGY_IMPORT.md`)
Base `/api/v1/strategy-import`, app bearer token on every route, any signed-in user. Nothing is saved by these routes and the source is not stored.

| Method and path | Body | Returns |
|---|---|---|
| `GET /importers` | – | `{items:[{id,name,kinds:["json"|"csv"|"text"],markets:["india"|"forex"],help,uses_ai,max_bytes,example}], limits:{max_bytes}, kinds, markets, reserved_ids}` |
| `POST /importers/{id}/run` | `{kind, content, filename?, market?: "india"|"forex" (default "india")}` | `{importer_id, filename, valid, dsl_json|null, errors:[{path,message}], notes:[text], unmapped:[text], confidence:"exact"|"high"|"medium"|"low"|"none", summary:{..}, saved:false}` |

- `content` is **text**. For an upload, read the file in the browser with `file.text()` and send it in the JSON body; there is no multipart route. Check `file.size` against the importer's `max_bytes` before sending.
- Today's importers: `rules_json` (kind `json`: a rule document of schema 1.0 to 1.4, or an exported version that holds it under `dsl_json`) and `signal_list` (kind `csv`: `timestamp, action[, price]`, action `ENTER_LONG | ENTER_SHORT | EXIT`). Build the picker from `items`; do not hard-code the two. More importers will appear in the list later with no contract change.
- A content problem is a normal `200`: `dsl_json` may be `null` (nothing usable; show `errors`) or present with `valid:false` (load it and show `errors` by `path`, as for an AI draft).
- Refusals are `422 VALIDATION_ERROR` with `error.details.reason`: `too_large` (`details.limit_bytes`), `binary`, `empty`, `kind` (`details.accepted`), `market`. Unknown importer id: `404`.
- `summary` for `signal_list`: `{rows, signals, skipped_rows, by_action:{ENTER_LONG,ENTER_SHORT,EXIT}, first_ts, last_ts, days, sides:["long","short"], with_price, sessions}`; `sessions` is `{timezone:"IST", earliest_entry, latest_entry, entries_outside_nse_hours, entries_outside_draft_session, entries_without_time}` for `india` and `{timezone:"UTC", by_centre:{sydney,tokyo,london,new_york}, entries_outside_all_centres, entries_while_market_closed, entries_without_time}` for `forex`. `summary` is `{}` for `rules_json`.

Screen (Strategies → **Import** button beside "New" and "Draft with AI"; also in the Forex workspace's strategy list with `market:"forex"` preselected):
1. **Pick importer**: cards from `items` with `name`, `help` and an "AI" chip when `uses_ai`. Market select (Indian / Forex) limited to the importer's `markets`.
2. **Source**: a paste box and a file picker (accept `.json` for kind `json`, `.csv` for `csv`, `.txt` for `text`); show `example` as placeholder text and the size limit. Kind is the importer's only kind when it has one, else a select.
3. **Review**: a `confidence` badge ("Exact copy", "High", "Medium", "Low — rules not known", "No draft"); `notes` as a list under "What was understood"; `unmapped` as a warning list under "Not carried into the draft" (always shown when not empty, never collapsed by default); `errors` with their paths; for `signal_list`, a small summary table from `summary`.
4. **Load into editor**: enabled when `dsl_json` is not null. It opens the existing strategy editor with the document as an **unsaved draft** labelled "Imported draft — review before saving" (reuse the AI-draft loading path). The user saves with the existing Save version button; if `valid` is false the editor shows the errors and Save stays subject to the normal validation.
- Never keep the pasted source in `localStorage`. Say on the screen: "The file is read as data. It is never run, and it is not stored."

#### B-26 addition — bot analysers `trade_history` and `bot_text` (D109, `docs/26` section 7; backend and screen done)
Two more entries appear in `GET /importers`. Same two routes; the changes are additive.

- **Contract changes.** Each item in `GET /importers` gains `options: [{name, label, required, help, choices:[text]}]` (empty for `rules_json` and `signal_list`). `POST /importers/{id}/run` takes `options?: {name: text}`. New refusal: `422` with `error.details.reason = "options"` (`details.accepted`, and `details.missing:[name]` or `details.option`) when an option is not declared by that importer, a required one is missing, or a value is not in `choices`. `reserved_ids` is now `["trade_history","bot_text","bot_config"]`. `confidence` from an analyser is only ever `medium`, `low` or `none`.
- **Render options generically** from `options`: a select when `choices` is not empty, a text input otherwise, with `label` and `help`. Two names get a special control:
  - `instrument_id` → the existing **instrument picker** (search by symbol; send the instrument's `id`).
  - `ai_consent` (choices `["yes"]`) → a **checkbox** labelled with the option's `label` ("Send this text to my AI provider"), unchecked by default; send `"yes"` only when ticked, and keep Run disabled until it is.
- **`trade_history`** (kind `csv`, market `india` only, `uses_ai:false`, options `instrument_id` and `timeframe`, both required; `timeframe` choices `1m,3m,5m,15m,30m,60m,1d`). Step 2 of the drawer shows the instrument picker and the timeframe select above the paste box, with the hint "Pick the instrument the bot traded and the bar size it most likely works on. The trades are compared with the bars stored here." The run can take a few seconds: show a spinner.
  - `summary` = `{instrument:{id,symbol}, timeframe, rows, trades, skipped_rows, min_trades, description, risk_evidence, coverage?, entry_search?}`. `coverage` and `entry_search` are absent when the run stopped early (too few trades).
  - `description` = `{count, long, short, first_entry, last_exit (UTC ISO), trading_days, holding_minutes:{min,median,p90,max}, same_day:{count,all}, entries_by_hour_ist:{"09":n,…}, entries_by_weekday:{Mon:n,…}, wins, losses, flat, win_rate:"0.52", median_gain_pct|null, median_loss_pct|null}`. Show as a small facts table; the two `entries_by_*` maps as tiny bar rows.
  - `risk_evidence` = `{stop, target, reward_ratio?, time_exit, session, sizing, exit_reasons:{stop?,target?,time?,other?}}`. `stop` and `target` = `{found, of, strength:"strong"|"moderate"|"none", value_pct?, at_level?, share?, beyond?}`; `time_exit` = `{found, strength, time?:"HH:MM", exits_at_time?, of?, later?}`; `session` = `{found, earliest_entry?, latest_entry?, start?, end?}` (IST); `sizing` = `{found, median_quantity?, fixed_quantity?}`. Show one row per setting: "Found: 0.50% (21 of 30 losses, moderate)" or "Not clear — default used".
  - `coverage` = `{bars, first_bar, last_bar, trades_covered, trades_not_covered}`; show a warning line when `trades_not_covered > 0`.
  - `entry_search` = `{candidates_tried, max_candidates, tolerance_bars, confidence, confidence_reason, sides:{long?, short?}}`; a side = `{trades, compared, proposed:bool, tier?:"strong"|"weak"|"none", reason?, candidates?:[row], exit_rule?:row}`; a candidate row = `{rank, key, label, entries, matched, recall, signals, unmatched_signals, precision, score, expected_by_chance, z, same_bar, lag_bars:{"1":n,"2":n,"3":n}, tier}` (ratios are text with two decimals).
  - **Ranked candidates table** per side under "Entry rules tested" (always visible when present): Rank · Rule (`label`) · "Entries explained" (`matched` of `entries`) · "By chance" (`expected_by_chance`) · "Signals with no bot entry" (`unmatched_signals`) · Score · a tier chip (Strong / Weak / No better than chance). Mark row 1 "Used in the draft" only when the side's `proposed` is true; otherwise write "No rule proposed for this side". Under the table: "`candidates_tried` rules were tried. The more rules are tried, the more likely one fits by chance."
  - A run that stops (fewer than `min_trades` trades, no bars for the period, too many bars) is a normal `200` with `dsl_json:null`, the reason in `errors[0].message`, and `description` still present: show the description and the reason, and hide Load into editor.
- **`bot_text`** (kinds `text` and `json`, market `india`, `uses_ai:true`, `max_bytes` 24 000, option `ai_consent`). Show beside the checkbox: "This text will be sent to your AI provider. Remove keys and account numbers first; lines that look like them are blanked before sending." `summary` = `{characters, lines_blanked?, retryable?, ai:{status, attempts?, usage?:{input_tokens,output_tokens,calls,models}}}` with `status` one of `ok`, `invalid`, `refused`, `not_configured`, `budget_exceeded`, `provider_error`, `consent_needed`. All of them are `200`. For `not_configured` show the message with a link to Settings → AI; for `budget_exceeded` the message with the same link; for `provider_error` a Retry button when `retryable`. `notes[0]` is always the hypothesis warning; notes that start with `AI:` or `AI assumed:` are the model's words: render them as plain text only (never as HTML or links).
- **Wording on the review step for both analysers**, above the draft, not collapsible: "This is a hypothesis about the bot, not its actual logic. Backtest it on dates the trades do not cover before you rely on it." Confidence badge texts: "Medium — a strong fit, still a hypothesis", "Low — weak or partial fit", "No draft". After "Load into editor", offer a "Backtest this draft" shortcut once it is saved.

### B-27 Telegram signals — API contract (A-09 done, D107, `docs/27_TELEGRAM_SIGNALS.md`)
Base `/api/v1/telegram`, app bearer token on every route, any signed-in user, own data only. Paper only: a matching message becomes an outside signal (B-22) for a paper deployment; the engine and the risk checks still decide. The reader runs only when the owner sets `TELEGRAM_READER_ENABLED=true`; everything below works with it off except that no messages arrive.

| Method and path | Body | Returns |
|---|---|---|
| `GET /readers` | – | `{items:[{id,name,fields:[{name,label,secret,required,help}],reads,interactive_login,docs_url,notes}]}` (today one: `bot_api`) |
| `GET /status` | – | `{enabled, poll_seconds, max_message_age_seconds, poller:{running,owns_lock,last_run_at,last_error}, connection: <connection>|null, links:{total,enabled}, log_retention:{days,rows}}` |
| `GET /connection` | – | `{connection: <connection>|null}` |
| `PUT /connection` | `{reader_id:"bot_api", values:{bot_token}}` | `{connection}`; creates or replaces. `422` for a malformed token or a bot another user already connected |
| `DELETE /connection` | – | `204`; also deletes the user's links, seen chats and message log. `404` when none |
| `POST /connection/check` | – | `{ok, message, account_name}`; asks Telegram who the bot is |
| `GET /chats` | – | `{items:[{chat_id,title,kind,last_seen_at,links}]}`: chats the bot has seen a message in, newest first |
| `GET /links` · `GET /links/{id}` | – | `{items:[<link>]}` · `<link>` |
| `POST /links` | `{chat_id:number, deployment_id, rules, label?, enabled?:false}` | `201 <link>`. `422` if the deployment is not an outside-signal deployment, or the pair exists; `404` if it is not the user's |
| `PATCH /links/{id}` | any of `{label, rules, enabled}` | `<link>` (chat and deployment do not change: delete and recreate) |
| `DELETE /links/{id}` | – | `204`; its message log goes with it |
| `GET /links/{id}/messages?limit=1..500` | – | `{items:[{id,read_at,chat_id,message_id,edited,forwarded,excerpt,outcome,action|null,detail,signal_id|null}]}` newest first |
| `POST /parse-test` | `{text, rules}` or `{text, link_id}`, plus `edited?`, `forwarded?` | `{outcome, action|null, matched:[keyword], detail, would_create_signal, ai_would_be_asked, signal_created:false}` |

- `<connection>` = `{id, reader_id, reader_name, account_key, account_name, secrets_set:["bot_token"], secrets_readable, state:"ok"|"unauthorized"|"conflict"|"unreadable"|"error", last_error, last_poll_at, last_ok_at, retry_at, created_at, updated_at}`. The token is **write-only**: never returned, never prefilled; show "Token saved" and a Replace button.
- `<link>` = `{id, chat_id, chat_title, deployment_id, label, enabled, rules, status_note, created_at, updated_at}`.
- `rules` = `{enter_long:[text], enter_short:[text], exit:[text], symbol_words:[text], ignore_words:[text], count_edited:false, count_forwarded:false, ai_parse:false}`. Lists hold words or phrases (max 20 each, 60 characters each); a word may end in `*` for "starts with". No regular expressions. At least one keyword in the first three lists, unless `ai_parse` is on. A rules error is a normal FastAPI `422` with `detail[].msg`.
- `outcome` values: `signal`, `duplicate`, `no_match`, `ignored`, `symbol_missing`, `ambiguous`, `no_text`, `edited_skipped`, `forwarded_skipped`, `stale`, `rate_limited`, `refused`, `deployment_paused`, `deployment_missing`, `rules_invalid`, `ai_unclear`, `ai_unavailable`. The dry run returns `matched` where the log would say `signal`. Show unknown values as they come.
- `GET /api/v1/ai/providers` now lists a third use case, `telegram_parse` (model setting `model_telegram_parse`).

Screen (Signals → new **Telegram** tab or section, `docs/25` components):
1. **Reader status strip** from `/status`: "Reader off — the owner turns it on in `.env`" when `enabled` is false; otherwise running / last read time / `connection.state` with `last_error` as a banner (`unauthorized`: "Telegram refused the token. Save it again."; `conflict`; `unreadable`).
2. **Connect**: token field built from `/readers` fields (password input, never echoed), Save, **Check** (shows `account_name`), Delete with a confirm that says links and the log are deleted too. Show the reader's `reads` and `notes` text and a link to the owner steps (`docs/27` section 8).
3. **Links**: a table (chat title or id, deployment, enabled switch, last outcome if cheap, `status_note` as a warning). "Link a chat": pick from `/chats` or type a chat id; pick a deployment from the user's deployments with `signal_source = "external"` only; a rules deployment is not offered.
4. **Rules editor**: five chip lists, three switches. `ai_parse` carries the warning "Sends message text to your AI provider and uses your token budget" and is disabled when `/ai/usage` says `configured:false`. A **Test a message** box calls `/parse-test` with the unsaved `rules` on each change (debounced) and shows outcome, action and matched keywords; say "Nothing is created by a test".
5. **Message log** per link: time (IST), excerpt, outcome badge, action, detail, and a link to the signal in the deployment's signal list when `signal_id` is set. Poll every 10 s while open.
- `excerpt`, `chat_title`, `detail` and `last_error` are outside text: render as plain text only, never as HTML, Markdown or a link. Never keep the token in `localStorage` or in component state after Save. Keep the PAPER badge on the screen.

#### B-27 addition — user-account reader (D110, `docs/27` section 9; backend and screen done: B-27b)
A second reader, `user_account`, reads channels the user only follows by logging in as the user's own Telegram account. It appears in `GET /readers` only when the owner sets `TELEGRAM_USER_READER_ENABLED=true` (off by default, separate from `TELEGRAM_READER_ENABLED`). Additive changes to the contract above:

- `GET /readers` items gain `linked_chats_only`, `max_linked_chats`, `min_poll_seconds`, `warning`. For `user_account`: `interactive_login:true`, fields `api_id`, `api_hash`, `phone`. `PUT /connection` with `reader_id:"user_account"` is `422`: this reader is connected only by the login steps.
- `GET /status` gains `user_reader_enabled`, `user_poll_seconds` and `login` (the object below). `<connection>` gains `interactive_login` and `reader_enabled`; for this reader `secrets_set` is `["api_hash","api_id"]` and the session is never listed or returned.

| Method and path | Body | Returns |
|---|---|---|
| `GET /login` | – | `<login>` = `{enabled, pending, step:"code"|"password"|null, expires_in_seconds, tries_left, next_code_request_in_seconds}` |
| `POST /login/start` | `{api_id:"12345", api_hash, phone:"+91…"}` (all strings) | `<login>` with `step:"code"`. Telegram sends a code to the user's Telegram app |
| `POST /login/code` | `{code}` | `<login>` with `step:"password"` (two-step is on), or `{…<login>, step:"done", connection:<connection>}` |
| `POST /login/password` | `{password}` | `{…<login>, step:"done", connection:<connection>}` |
| `DELETE /login` | – | `204`; throws the half-finished login away |
| `POST /chats/load` | – | `{items:[{chat_id,title,kind,linked}]}`: the account's groups and channels, asked from Telegram now. Not stored; private chats are never listed |

- Errors (the usual `{error:{code,message,details}}`): `409 TELEGRAM_USER_READER_OFF` (switch off); `422 VALIDATION_ERROR` for a malformed value, a wrong code or password (`details.tries_left`), an expired or missing login ("Start the login again"), or a Telegram account another user already connected; `429 TELEGRAM_WAIT` with `details.retry_after_seconds` (Telegram asked to wait, a second code request inside a minute, or a second chat list inside 5 seconds); `502 TELEGRAM_UNAVAILABLE`. Show `message` as it comes. On `429` disable the button and count down; never retry automatically.
- A half-finished login lasts 5 minutes and 3 wrong tries per step; then the user starts again. Show a countdown from `expires_in_seconds`.
- `POST /links` and enabling a link ask Telegram once for the chat (so they can answer `429`/`502`, and `422` when the chat is not a group or channel of the account). At most 10 different chats. A link Telegram no longer lets the account read switches itself off with a `status_note`.
- `connection.state:"unauthorized"` for this reader means the session was revoked or logged out: show `last_error` and a **Log in again** button (links are kept). `reader_enabled:false` means the owner switched the reader off: show "Switched off by the owner" and no login form.

Screen changes (Connect step):
1. Reader choice only when `/readers` returns more than one. The bot reader stays the default and is labelled "Recommended".
2. Choosing `user_account` first shows the reader's `warning` text in a danger panel that cannot be collapsed, with a checkbox "I have read this and I am using an account I can afford to lose" that must be ticked before the form is enabled. The warning text, shown word for word from the API: *"This logs the app in as your own Telegram account and stores the session (encrypted). The session gives access to your whole account: every chat, not only the ones you link. Automated reading with a personal account may breach Telegram's terms of service and can get the account limited or banned. Reading or acting on someone else's paid signal channel may breach that channel's terms. Use the bot reader where it is enough, and use a separate Telegram account for this one, not your main account."* Link to the owner steps (`docs/27` section 9.3) for getting the API id and hash at my.telegram.org.
3. A three-step form driven by `<login>.step`: (a) API id, API hash (password input), phone → **Send code**; (b) "Telegram sent a code to your Telegram app. Type it here." → **Confirm**; (c) only when `step` is `password`: "Two-step verification password" (password input) → **Confirm**. Cancel calls `DELETE /login`. On page load call `GET /login` and resume at the waiting step.
4. Never keep the API hash, the code or the password in `localStorage`, in the URL, or in component state after the request returns; never log them; clear the inputs after each step. Say under the password field: "Used once for this login. It is not stored."
5. "Link a chat" for this reader: a **Load my chats** button (`POST /chats/load`) fills the picker; nothing loads by itself. Say: "Only the chats you link are read. The app never sends, joins, leaves or marks anything read."
6. Delete confirm for this reader adds: "This also logs the app out of your Telegram account. Check Telegram → Settings → Devices afterwards."

### B-28 Backtest sweep and real option premiums — API contract (D108)
All under `/api/v1`, login required, own data only (`404` for another user's sweep or strategy version). Backend and screen done.

**1. Parameter sweep.** One saved strategy version is replayed over a grid of values. Nothing is saved for a combination: no strategy version, no backtest run. Only the sweep result is stored.

| Method and path | Body | Returns |
|---|---|---|
| `GET /backtests/sweeps/limits` | – | `{max_parameters:3, max_values:10, max_combinations:100, rank_by:[{metric, higher_is_better}]}` |
| `POST /backtests/sweeps` | the `POST /backtests` body (`strategy_version_id, instrument_id, from_ts, to_ts, initial_capital, slippage_bps, cost_model, contract_mode, lots, fx`) plus `parameters:[{path, values:[..]}]`, `rank_by?` (default `net_return`), and **one of** `split_percent?` (whole number 10–90) or `split_ts?` (ISO time with offset). Neither sent = 70 | `<sweep>`; synchronous, can take a while on a large grid: show a busy state and disable the button |
| `GET /backtests/sweeps` | – | `[<summary>]` newest first (no `rows`) |
| `GET /backtests/sweeps/{id}` | – | `<sweep>` |

- `parameters[].path` — only these forms are accepted (anything else is `422` "this part of the strategy cannot be swept", with `details.allowed`): `indicators.<indicator id>.params.<name>` (for example `indicators.ema_fast.params.period`); `risk.position_sizing.value`; `risk.stop_loss.value`; `risk.target.value`; `risk.trailing_stop.value`; `risk.max_risk_per_trade`; `risk.max_daily_loss`; a rule constant such as `entry.conditions[1].right.const` (also under `exit`, `short_entry`, `short_exit`, nested `conditions[n]` allowed). The value must already exist in the stored version (`422` "this strategy version has no value at that path").
- `parameters[].values` — JSON **whole numbers or strings, never decimals as numbers**: send `"1.5"`, not `1.5` (a float is a `422`). Indicator settings take whole numbers only (`9`, not `"9"`). No repeated value (`"1"` and `"1.0"` count as the same).
- Caps, refused with a plain message in `error.message` (show it as it comes): at most 3 parameters, 10 values each, 100 combinations in total. Compute the product in the form and block the button above 100.
- `<summary>` = `{id, strategy_version_id, instrument_id, symbol, timeframe, from_ts, to_ts, split_ts, rank_by, combinations_tried, combinations_refused, best_in_sample:{index, params}|null, warning_codes:[..], result_sha256, created_at, finished_at}`.
- `<sweep>` = `<summary>` plus `{instrument_data_source, premium_source, config:{from_ts,to_ts,initial_capital,slippage_bps,cost_model,contract_mode,lots,fx}, split:{mode:"percent"|"date", percent|null, split_ts, in_sample:{from_ts,to_ts,bars,candles_sha256}, out_of_sample:{…}}, parameters:[{path, values, stored_value}], higher_is_better, combinations_ranked, limits, warnings:[{code,message}], notes:[text], rows:[<row>]}`.
- `<row>` = `{index, rank|null, out_of_sample_rank|null, params:{path: value}, in_sample:<part>|null, out_of_sample:<part>|null, refused:null|{stage:"validation"|"in_sample"|"out_of_sample", reason}}`. `<part>` = `{net_return, net_pnl, final_equity, max_drawdown, win_rate, profit_factor, expectancy, sharpe_like, total_costs, trades, result_sha256}`: money and ratios are strings, ratios are fractions (`"0.0123"` = 1.23 %), `null` when a ratio has no value (no trades, no losses).
- `rows` arrive ranked best first by the **in-sample** metric; refused rows come last with `rank:null`. `rank_by` is one of `net_return, sharpe_like, profit_factor, expectancy, win_rate` (higher is better) or `max_drawdown` (lower is better).
- The split: a percentage is a share of the **bars** in the range and the out-of-sample part starts on an IST day start. `in_sample.to_ts` is exclusive and equals `out_of_sample.from_ts`. A split with no bars on one side is `422 BACKTEST_REFUSED`.
- `warnings[].code`: `OUT_OF_SAMPLE_LOSS`, `OUT_OF_SAMPLE_NO_TRADES`, `OUT_OF_SAMPLE_MUCH_WORSE`, `OUT_OF_SAMPLE_RANK_LOW`, `NO_IN_SAMPLE_RESULT`, `COMBINATIONS_REFUSED`, `NOTHING_RAN`. Show each `message` word for word in a warning panel above the table; they are the overfitting guard.
- `result_sha256`: the same request on the same data gives the same hash. Show it like the run hash.

Screen (Backtests, a "Sweep" tab or drawer beside "Run"):
1. Reuse the run form (strategy version, instrument, range, capital, costs, Forex options for a pair). Add up to three parameter rows: a picker of the sweepable values found in the chosen version's rule document (indicator settings, stop, target, size, trailing value, rule constants) showing the stored value, and a values input (comma-separated, or from / to / step that the form expands to at most 10 values). Send decimals as strings.
2. Split control: "Hold out the last N % for checking" (default 30, sent as `split_percent = 100 − N`) or a date. Explain in one line: "Combinations are ranked on the first part only. The second part was not used to choose."
3. Result: the `notes` and every warning first, then one table: the parameter values, then two column groups "In-sample (used to rank)" and "Out-of-sample (not used to rank)" with net return, max drawdown, win rate, profit factor, trades; rank and out-of-sample rank; a refused row shows `refused.reason` across the metric columns. Never colour the in-sample best as a success by itself; highlight a row only when its out-of-sample net return is positive too.
4. Always show "`combinations_tried` combinations were tried" near the title, and SYNTHETIC on the result when `instrument_data_source` is `synthetic`, `fx_synthetic` or empty, as for a run.
5. "Use these values" opens the strategy editor with the row's values filled in as an **unsaved** draft; saving makes a new version through the existing strategy routes. The sweep never saves a version.

**2. Premium source of an option backtest.** `GET /backtests`, `GET /backtests/{id}` and `GET /backtests/{id}/report` now carry `premium_source`: `null` for a run that trades no option, else
- `{source:"MODEL", label, reason}` — premiums were priced from the synthetic underlying (today's behaviour). `reason` says why real premiums were not used.
- `{source:"REAL", label, note, underlying_series, contracts_with_candles, premium_bars}` — the signals came from the stored candles of the live index and every fill and mark came from stored candles of the real contract. `data_snapshot` then also has `premium_source:"REAL"`, `underlying_series`, `underlying_data_source`, `premium_candles_sha256`, `premium_bars`, `premium_contracts`.
- One source per run, decided before the first bar; the two are never mixed. Show a badge on every option run and sweep: **REAL PREMIUMS** or **MODEL PREMIUMS**, with `label` as the tooltip and `reason` / `note` under the result header. A model run is not exchange prices: keep that wording visible.
- A real run can be refused with `422 BACKTEST_REFUSED` "no real premium for <contract> at <time> while a position was held…": show it as it comes. Entries skipped for a missing premium are in the report's `skipped` list with a reason that starts `REAL_PREMIUM`.
- To get a real run the user backtests an option strategy on the live index (for example `NIFTY-LIVE`) or on a real option contract, over a range where live bars were recorded. A sweep whose two parts would use different sources is refused with a plain message.

### B-29 Partial exits and multi-leg options — API contract (D111, `docs/28_MULTILEG_AND_PARTIAL_EXITS.md`)
Backtest only. No new route: the rule document gains version `"1.5"` and the backtest report gains fields. Older documents and their results are unchanged. Money and prices stay strings.

**1. Editor: rule document 1.5.** Send `dsl_schema_version: "1.5"` only when one of the two blocks below is used; keep the lowest version otherwise. `POST /strategies/validate` returns `{valid, errors:[{path,message}]}` with the paths named here: show each message at its field.
- **Partial exits** (in the risk section, any instrument): `risk.partial_exits = {steps:[{method, value, close_percent}], move_stop_to_entry: bool}`. 1 to 3 steps, nearest first. `method`: `rr | percent | points | atr` (with the single `option` selector only `percent | rr`; `atr` needs an ATR indicator). `value`: positive decimal string. `close_percent`: decimal string above 0 and below 100, a share of the original quantity; the shares must add up to less than 100 (show the remainder: "25 % stays for the target / stop"). Omit the key (or send `null`) when unused. Error paths: `risk.partial_exits`, `risk.partial_exits.steps`, `risk.partial_exits.steps[i].method|value|close_percent`.
- **Option legs** (replaces the single option selector): `options = [{action:"BUY"|"SELL", right:"CE"|"PE", moneyness:"ATM"|"ATM+n"|"ATM-n", expiry:"CURRENT_WEEK"|"NEXT_WEEK"|"CURRENT_MONTH", ratio: 1..10}]`, 2 to 4 legs, all with the same expiry. Offer presets that fill the list: vertical spread, straddle, strangle, iron condor (`docs/28` §3.1). With legs: `option` must be absent, stop and target methods are only `percent | points` and mean "of the net premium" (label them so; a percent stop may go up to 1000), no trailing stop, no short rules, no partial exits: disable those controls. Error paths: `options`, `options[i]`, `options[i].action|right|ratio|expiry`, `risk.stop_loss.method`, `risk.target.method`, `risk.trailing_stop.enabled`, `short_entry`, `risk.partial_exits`.
- Using a 1.5 block with an older version gives one error at `risk.partial_exits` or `options` ("requires dsl_schema_version 1.5").
- **Not for paper:** creating a paper or live-paper deployment, or a Forex backtest, with such a strategy returns `422` with `error.code = "BACKTEST_ONLY_FEATURE"`, a plain `message`, and `details.features` (`["partial exits"]`, `["multi-leg options"]`). Show the message; on the deploy form mark such strategies "backtest only".
- A multi-leg backtest needs the underlying as the instrument (an index or a stock, not a future or an option), `cost_model: "in_fno_v1"`, an intraday timeframe, `contract_mode: "specific"`; `lots` sizes the whole structure. Partial exits are refused on `contract_mode: "continuous"` (`422 BACKTEST_REFUSED`).

**2. Backtest result: group rows by position.** `GET /backtests/{id}/report` for a run that uses either feature adds:
- `trades[].position` (1, 2, ... in entry order) and a list `positions: [{position, rows:[seq...], qty, entry_ts, exit_ts, exit_reason, gross_pnl, costs, net_pnl}]`. Render one expandable line per position with its rows under it. For partial exits the rows share one entry and have `exit_reason` `partial exit 1|2|3`, then the remainder's reason (`target hit`, `stop loss hit`, `stop at entry hit`, `trailing stop hit`, `time exit`, `exit rules satisfied`, `MIS square-off at session end`, `EXPIRY`). A skipped step is in `skipped` with a reason that starts `PARTIAL_EXIT:`. Metrics (`number_of_trades`, `win_rate`, ...) count rows; show `positions.length` beside them.
- Multi-leg runs have one row per position plus `trades[].structure` (`NET_DEBIT | NET_CREDIT`) and `trades[].legs: [{leg, action, right, strike, expiry, symbol, ratio, qty, entry_price, exit_price, gross_pnl, costs, net_pnl, margin, entry_costs:{...,total}, exit_costs:{...,total}}]`. The row's `entry_price` / `exit_price` are the net premium per unit (debit paid, or credit received and cost to close); `side` is `BUY` for a debit and `SELL` for a credit. Show the legs under the row; the row's gross, costs and net equal the sum of its legs.
- `multi_leg: {legs:[...as stored...], margin:{rule:"PER_LEG_NO_HEDGE_BENEFIT", note}, level_test}`: show `margin.note` (the margin is conservative, no hedge benefit) and `level_test` (how stop and target were tested) under the result header, next to the premium badge of B-28.
- `GET /backtests/{id}/trades` carries the same `position`, `structure` and `legs` inside each row's `costs_json`.
- Runs without these features have none of the new keys: treat every one as optional.

## Track A tasks (Claude)

| ID | Task |
|---|---|
| A-01 ✅ | Broker contract (`app/brokers`): one interface, capability list, registry; Flattrade moved behind it with no behaviour change |
| A-02 ✅ | Broker connections: per-user, credentials encrypted at rest, Connections API (list, create, test, connect, disconnect); `.env` keys become a fallback |
| A-03 ✅ | Per-user ownership audit + owner/member roles (D95): every account, strategy, connection, alert setting scoped to its user; tests |
| A-04 ✅ | Broker-neutral live stack (D92): runner/runtime/API use `LiveStack`; conformance kit; example broker in tests. **No Dhan/Zerodha-specific work**: add a broker later with `docs/24_ADDING_A_BROKER.md` |
| A-05 ✅ | Charges and margin as stored, versioned rate sets (D97); API |
| A-06 ✅ | Signal-source plug point (D96): strategy rules, webhook, Telegram reader all feed the same risk-checked order path |
| A-07 ✅ (part) | Trailing stop, time exit (DSL 1.3), per-trade loss limit (D99, D100). Multi-leg options and partial exits deferred (D101) |
| A-08 ✅ | Manual paper trading = outside-signal deployment + the "Manual and outside signals" template (D101) |
| A-09 ✅ | Telegram signal reader v1, paper only (D107, `docs/27`): Bot API reader behind a reader contract, keyword rules, signal links, message log, poller off by default (`TELEGRAM_READER_ENABLED`). Not checked against a real bot yet: owner steps in `docs/27` section 8 |
| A-10 ✅ | AI framework (provider contract, encrypted key, logging, budget) + AI-1 idea → DSL draft with validator repair loop + AI-2 explain backtest (`docs/09` §5) |
| A-11 ✅ | Backtest extras: real premiums when present (B-28 badge), parameter sweep (B-28, Indian and Forex), compare (frontend Compare tab over stored runs: up to 3 runs, exact differences, set-up differences, result fingerprints; no new backend route) |
| A-12 | Forex simulation: P2.1, P2.3, P2.4 and the backtest half of P2.5 done (D104, D105). Paper trading dropped (D105). P2.2 and P2.6 done in B-24 and B-24b |
| A-13 ✅ | Strategy-import plug point (D106, `docs/26`): importer contract, registry, `rules_json` and `signal_list` importers (Indian and Forex), conformance kit, empty analyser slot for later bot analysis |

## Monday (owner)
Flattrade real login, scrip-master and diagnostics checks (board LP-01..03), then the first live paper run at 09:15 IST.
