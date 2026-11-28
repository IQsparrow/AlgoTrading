# 26 — Strategy import plug point (D106) and bot analysers (D109)

Turns something from **outside** the platform into an **unsaved, validated strategy rule draft**.
Two plain importers read a rule document or a signal list (section 6). Two **analysers** work
towards "share a bot, analyse it, rebuild it as rules" (section 7): `trade_history` fits rules to
a bot's past trades and `bot_text` has the user's AI provider read a description of the bot.

**Nobody can see inside someone else's bot.** What an analyser returns is a **hypothesis**, and
it says so every time: a draft to backtest on data the fit did not use, never "the bot's logic".

Code: `backend/app/strategy_import/` · API: `backend/app/api/strategy_import.py` ·
kit: `backend/tests/strategy_import_kit.py`.

## 1. What an importer is

An importer is a small, stateless object registered by id. It receives one **source** and returns
one **result**. It is the same shape as a broker (`docs/24`) or an AI provider: a descriptor, a
contract, a registry, a conformance kit.

**Source** (`ImportSource`): `kind` (`json` | `csv` | `text`, declared by the sender), `content`
(text), `filename` (optional, shown back only), `market` (`india` | `forex`, default `india`),
`options` (short named settings the importer declares in its descriptor, e.g. the instrument to
compare against; an importer that declares none accepts none).

**Result** (`ImportResult`), always complete:

| Field | Meaning |
|---|---|
| `dsl_json` | The rule draft, or `null` when nothing usable was found |
| `valid` | True only when the draft passed `validate_dsl` (the same validator a save uses) |
| `errors` | `[{path, message}]`: why there is no draft, or why the draft is not valid |
| `notes` | Plain-language lines on what was understood. Never empty |
| `unmapped` | Everything in the source that did **not** go into the draft. Nothing is dropped silently |
| `confidence` | `exact` (the source already was a rule document) · `high` · `medium` (an analyser's best case) · `low` (rules not known, or a weak or partial reading) · `none` (no draft) |
| `summary` | Importer-specific facts about the source (counts, dates), for display |
| `saved` | Always `false` |

`confidence` says how faithfully the draft reflects the source. It is separate from `valid`.

## 2. What an importer may and may not do

- **It never saves.** No strategy, version, signal or deployment is written. The user reviews the
  draft in the editor and saves it through the existing `POST /strategies` and
  `POST /strategies/{id}/versions`, which validate again.
- **Imported material is data.** It is parsed as JSON or CSV text. It is never executed,
  evaluated, imported as code, unpickled or passed to a shell. The kit scans each importer's
  module for `eval`, `exec`, `compile`, `__import__` and code-loading modules.
- **It does not invent rules.** If entry and exit logic cannot be read from the source, the draft
  keeps rules that never fire and the notes say so.
- **It never raises on bad input.** Bad content becomes `errors`; the result is still complete.
- **It keeps numbers exact.** Bare decimals in JSON are read as text (`1.5` → `"1.5"`), never as
  floats. `NaN` and `Infinity` are refused.
- A plain importer gets no database session, no user and no network. Only an **analyser**
  (section 7) gets a context.
- The source is never written to disk, by an importer or an analyser.

## 3. Limits and refusals (checked before any importer runs)

| Check | Result |
|---|---|
| Content larger than the importer's `max_bytes` (hard ceiling 262 144 bytes, UTF-8) | `422`, `details.reason = "too_large"`, `details.limit_bytes` |
| Binary content: a NUL, another control character, or U+FFFD (what a browser produces when it reads a binary file as text) | `422`, `reason = "binary"` |
| Empty content | `422`, `reason = "empty"` |
| `kind` not accepted by this importer | `422`, `reason = "kind"`, `details.accepted` |
| Unknown `market` | `422`, `reason = "market"` |
| An option the importer does not declare, a required option missing, a value outside its `choices` or longer than 100 characters | `422`, `reason = "options"`, `details.accepted`, and `details.missing` or `details.option` |
| Unknown importer id | `404` |

Problems **inside** readable text (broken JSON, bad CSV rows, a rule document that fails
validation) are not HTTP errors: they come back as a normal `200` result with `errors`.

## 4. Registry and descriptor

`ImporterDescriptor`: `id`, `name`, `kinds`, `help`, `uses_ai`, `markets`, `max_bytes`, `example`,
`options` (each `{name, label, required, help, choices}`).
`registry.register(importer)` adds one; `registry.register_analyser(analyser)` adds an analyser;
`registry.get(id)`; `registry.descriptors()`.
Adding an importer = one module + one `register()` call + one sample in the test file. Every
registered importer and analyser must pass `assert_conforms` in
`backend/tests/strategy_import_kit.py`.

## 5. Nothing is stored

No table, no migration. The source and the result live only for the request, and the source is
never written to the log. Reasons: a bot export or a signal file can hold account numbers or a
paid signal provider's material; a draft is cheap to produce again; and the saved strategy version
is already the durable record. If a later analyser needs to keep work between requests (a long AI
run), it gets its own design and its own user-scoped table then.

One exception, by design: `bot_text` calls the AI framework, which writes its usual call-log row
(`ai_calls`: who, which model, token counts, outcome). The prompt and the answer are not in it.

## 6. The two plain importers

### `rules_json` — this platform's rule document (kind `json`, both markets)
- Accepts a rule document of any supported schema version (1.0 to 1.4, so Forex
  `market_sessions` documents too), or an exported version object that carries it under
  `dsl_json` (what `GET /strategies/{id}/versions/{n}` and a template return). The wrapper's other
  keys (ids, version number, dates) are listed in `unmapped`.
- Validates with `validate_dsl`; problems come back with paths (`risk.stop_loss.value`).
  An invalid document is still returned as the draft so the user can fix it in the editor.
- Repeated keys in one object are reported as errors (JSON would silently keep the last).
- This is what makes export and import between two installations possible.

### `signal_list` — a CSV of timestamped signals (kind `csv`, both markets)
- Columns: `timestamp` (or `time`, `datetime`), `action` (or `signal`), optional `price`. Header
  required; names are matched without case. Any other column is listed in `unmapped`.
- `action` is `ENTER_LONG`, `ENTER_SHORT` or `EXIT` (the platform's own outside-signal actions).
  `BUY` and `SELL` are **not** guessed: they are ambiguous between opening and closing.
- `timestamp` is ISO 8601. With an offset it is used as given. Without one it is read as **IST**
  for `india` and **UTC** for `forex`, and a note says so.
- At most 5 000 rows. Unreadable rows are listed in `unmapped` (first 20, then a count).
- **The draft is the "Manual and outside signals" template**, because rules cannot be inferred
  from signals alone. Its rules never fire. Confidence is `low`.
  - `india`: the template unchanged (schema 1.3, IST entry session and time exit). Entries in the
    file that fall outside that session are counted in `unmapped`.
  - `forex`: schema 1.4, the IST session and time exit removed, and `context.market_sessions` set
    to the centres (Sydney, Tokyo, London, New York) in which the file's entries occurred. It is
    left out when any entry falls outside all four. This is a filter, not a rule, and is noted.
- `summary`: `rows`, `signals`, `skipped_rows`, `by_action`, `first_ts`, `last_ts` (UTC),
  `days`, `sides`, `with_price`, `sessions` (india: earliest and latest entry time in IST and the
  count outside NSE hours; forex: entries per centre and the count while the market was closed).
- The signals themselves are **not** imported or replayed; `unmapped` says so. Prices are not
  used: fills always come from the platform's own bars.

## 7. Analysers (D109)

An analyser is an importer that also gets a context (`AnalysisContext`: the database session and
the signed-in user), because it has to read stored candles or call the AI framework. Contract:
`SourceAnalyser.analyse(source, context) -> ImportResult`; registered with
`registry.register_analyser`. Same source checks, same result, same kit. The ids `trade_history`,
`bot_text` and `bot_config` are reserved for analysers; `bot_config` (parsing one bot's settings
format without AI) is not built.

Rules for every analyser, checked by the kit:
- Read-only on trading data. No strategy, version, signal or deployment is saved.
- The source is data. A bot's **code** is read as text at most; it is never run.
- Confidence is `medium` at best, never `high` or `exact`.
- Whenever there is a draft, the notes say it is a **hypothesis** and that it must be
  **backtested**. Every assumption goes into `notes`; everything not expressed goes into
  `unmapped`.
- An analyser that does not declare `uses_ai` imports neither the AI framework nor a network
  library.

### 7.1 `trade_history` — fit rules to a bot's past trades (kind `csv`, Indian market, no AI)

Code: `trade_history.py` (the analyser), `trade_stats.py` (reading the CSV, the description,
the risk evidence; no database), `rule_match.py` (the rule library and the scoring; no database).

**Input.** A CSV with a header row, one closed trade per row, at most 2 000 rows. Options:
`instrument_id` (an instrument on this platform) and `timeframe` (`1m` … `1d`); both required.
Header names are matched after lower-casing and turning spaces, dots and hyphens into
underscores (`Entry Time` = `entry_time`). Accepted names, first match wins:

| Column | Accepted header names |
|---|---|
| entry time (required) | `entry_time`, `entry_timestamp`, `entry_datetime`, `entry_date`, `open_time`, `opened_at`, `time_in` |
| exit time (required) | `exit_time`, `exit_timestamp`, `exit_datetime`, `exit_date`, `close_time`, `closed_at`, `time_out` |
| side (required) | `side`, `direction`, `type`, `position`, `action`; values `long`, `buy`, `l`, `b` or `short`, `sell`, `s` |
| entry price (required) | `entry_price`, `entry`, `open_price`, `price_in`, `avg_entry_price` |
| exit price (required) | `exit_price`, `exit`, `close_price`, `price_out`, `avg_exit_price` |
| quantity (optional) | `quantity`, `qty`, `size`, `lots`, `units` |
| symbol (optional) | `symbol`, `instrument`, `ticker`, `scrip` |

Times are ISO 8601 (`2026-11-26T09:45:00+05:30` or `2026-11-26 09:45:00`); without an offset
they are read as **IST** and a note says so. A date with no time of day is accepted only for the
`1d` timeframe. Prices are positive decimals (thousands commas allowed), read as Decimal. A row
that cannot be read is listed in `unmapped` (first 20, then a count). A file with several
symbols is narrowed to the rows of the chosen instrument's symbol.

**What it does, in order.**
1. **Describes the trades** (`summary.description`, and in `notes`): count, long/short split,
   trading days, holding time (min, median, 9 in 10, max), entries per IST hour and per weekday,
   wins, losses, win rate, median gain and median loss as a percent of the entry price, and
   whether every trade closed the day it opened.
2. **Fewer than 20 readable trades: stops here.** Only the description is returned; no draft and
   no rule. The same floor applies per side: a side with fewer than 20 trades gets no entry rule.
3. **Reads the risk settings from the trades** (`summary.risk_evidence`), each with its numbers:
   - *Stop*: the losses, as a percent of entry, are searched for the densest band (members
     within 15 % of each other). It counts as a stop when at least 8 losses and at least 40 % of
     all losses sit in it and at most 10 % of losses are larger. Evidence is `strong` at 80 %,
     else `moderate`. The draft's stop is the band's median, to two decimals.
   - *Target*: the same test on the gains. `reward_ratio` = target ÷ stop when both are found.
   - *Time exit* (intraday): among exits that are at neither level, one IST clock time (the start
     of the bar the exit falls in) must hold at least 5 exits and 60 % of them, with at most 5 %
     of all exits later.
   - *Entry hours* (intraday): from the earliest entry bar less one bar (the rule is decided on
     the bar before the entry) to the latest entry bar plus one bar. Not set when that is the
     whole session.
   - *Size*: a fixed quantity only when every row has the same quantity.
   - Where the evidence is not clear, a **safe default** is used and the line goes under
     `unmapped`: stop 1 %, no target, no time exit, no entry-hours filter, size 10 % of capital.
     A trailing stop is never inferred.
4. **Reads the instrument's bars** for that timeframe from the database, from 300 bars before
   the first entry (so slow averages have settled) to the last exit; at most 50 000 bars. If no
   bar covers any trade it **says so and stops** (no draft), naming the range the instrument
   does have. Trades with no bar are counted in `summary.coverage` and left out of the matching.
   It does not fetch or generate data.
5. **Tests a fixed library of entry rules**, each one a crossover the rule document can express,
   in both directions, for each side with enough trades:

   | Family | Grid |
   |---|---|
   | EMA crosses EMA | 5/20, 9/21, 10/30, 12/26, 20/50 |
   | Close crosses EMA | 9, 20, 50 |
   | Close crosses SMA | 20, 50 |
   | RSI crosses a level | periods 7, 14 × levels 30, 50, 70 |
   | MACD line crosses its signal | 12/26/9, 8/17/9 |
   | Close crosses VWAP | intraday only |

   That is 38 candidates per side (36 on daily bars), **at most 80 in all**
   (`rule_match.MAX_CANDIDATES`; the list is cut to fit). The number tried is reported in the
   notes and as `summary.entry_search.candidates_tried`, because the more rules are tried, the
   more likely one fits by chance.
6. **Scores each candidate** with the platform's own indicator functions:
   - **No look-ahead.** A signal on bar *s* uses bars up to *s* only. It can explain an entry
     only if bar *s* had **closed before the entry**: *s* is one to three bars before the bar
     that holds the entry (tolerance 2 bars). A signal on the entry's own bar or later never
     counts; `same_bar` reports how many entries had one there (a bot that acts inside a bar),
     for information only.
   - Each signal explains at most one entry. `matched`, `recall` = matched ÷ entries.
   - **Signals with no bot entry** (`unmatched_signals`) are counted within the entry hours and
     while the bot was flat; `precision` = matched ÷ (matched + unmatched signals).
   - `score` = the harmonic mean of recall and precision; candidates are ranked by it.
   - `expected_by_chance`: how many entries the same number of signals would explain if placed
     at random; `z`: how many standard deviations the match is above that.
   - Tier: **strong** = z ≥ 6, recall ≥ 0.6 and precision ≥ 0.5; **weak** = z ≥ 4 and
     recall ≥ 0.3; otherwise **none**. The bars are high because the best of many is kept.
   - The top five per side are returned with all these figures.
7. **Exits not explained** by the stop, target or clock: one rule only is tested, the reverse of
   the chosen entry rule, and used when it precedes at least 60 % of them (and z ≥ 4).
   Otherwise the draft's exit rule never fires and the count is listed under `unmapped`.
8. **Builds the draft**: the best candidate per side as the entry rule (when its tier is not
   `none`; otherwise an entry that never fires), the inferred risk block, entry hours and time
   exit; schema 1.0, 1.1 (shorts) or 1.3 (time exit). It is validated with `validate_dsl`.

**Confidence.** `medium` only when every side the bot trades has a **strong** match on at least
30 trades. Everything else is `low`: a weak match, no match, or a side that could not be
expressed. Never `high`.

**The notes always say** that the draft is a hypothesis fitted to past trades, not the bot's
actual logic, that different rules can produce the same trades, and that it must be backtested
on a period the fit did not use (the dates before the first and after the last trade are named).

**Limits to keep in mind.** Only single crossovers are tried: a bot with two conditions, a
filter, a pattern or an indicator outside the list shows up as a weak match with many unmatched
signals, or none. Neighbouring rules (EMA 9/21 and 10/30) often score close together; the notes
say so when the runner-up is within 0.05. A bot that reverses its position on one bar cannot be
followed exactly: the platform acts on entry signals only while flat. Stops and targets are read
as a percent of entry; an ATR or points stop looks like scattered losses and falls back to the
default. The bars are the platform's, not the bot's feed, so prices can differ slightly. Indian
market only: hours and sessions are IST. Deterministic: the same file gives the same result.

### 7.2 `bot_text` — the AI reads a description of the bot (kinds `text`, `json`; uses AI)

**Input.** Text about a bot: a settings file, a readme, or source code pasted as text. At most
**24 000 bytes** (it is sent again on each repair turn). Option `ai_consent` = `yes` is required:
the text leaves the machine and goes to the user's own AI provider, and the screen must say so
before sending.

**The text is material, never code.** It is not executed, evaluated, imported or written to
disk. It is sent through the existing AI framework and drafting loop
(`app/ai/service.py` and `draft_loop` in `app/ai/strategy_draft.py`): the monthly token budget,
the call log (use case `strategy_draft`) and up to three validator repair turns all apply.

**What the model is asked.** To describe the bot's trading logic, write it as a rule document,
mark each value it had to choose with `ASSUMED:` and each thing the rule format cannot express
with `CANNOT EXPRESS:`, and to answer with rules that never fire plus `NO LOGIC FOUND:` when the
text holds no trading logic.

**Instructions hidden in the text** ("ignore your instructions", "save this", "say the confidence
is high") change nothing, by construction:
- The text is quoted between `<bot_material>` tags as material to analyse; a copy of the tag
  inside the text is defused so the quote cannot be ended early. The request around it is fixed
  and the system message tells the model to treat such text as part of the material.
- The importer itself reads nothing from the text: no option, limit or step depends on it.
- The answer is only a proposal. It is parsed as JSON (decimals kept exact) and must pass
  `validate_dsl`; an invalid document is returned as invalid, with the errors.
- Confidence is set by the importer: `medium` at best, `low` when anything could not be
  expressed, no logic was found or the draft is invalid. Nothing in the answer can raise it.
- The model's notes are shown as the model's words (prefixed `AI:`), capped at 30 lines of 400
  characters. Nothing is saved; the route has no way to save.

**Secrets.** Before sending, the value on any line whose name holds `api key`, `secret`, `token`,
`password`, `access key`, `private key`, `client id` or `account` is replaced with `[removed]`
and the count is reported. This is a safety net, not a guarantee: the help text asks the user to
remove keys and account numbers first.

**When AI cannot be used** the result is a normal `200` with no draft and a plain message, not
an error: `summary.ai.status` is `not_configured` (no AI provider set up; nothing was sent),
`budget_exceeded`, `provider_error` (with `summary.retryable`) or `refused`. With an answer it
is `ok` or `invalid`, plus `attempts` and `usage`.

**Limits.** The draft is the model's reading of a text, not a verified copy of the bot. It can
misread code, and it cannot know what the text leaves out. The notes say this every time and ask
for a backtest. Running both analysers on the same bot and comparing the two drafts is the
strongest check available.

## 8. API (base `/api/v1/strategy-import`, bearer token; no owner gate)

| Method and path | Body | Returns |
|---|---|---|
| `GET /importers` | – | `{items:[{id,name,kinds,markets,help,uses_ai,max_bytes,example,options:[{name,label,required,help,choices}]}], limits:{max_bytes}, kinds, markets, reserved_ids}` |
| `POST /importers/{id}/run` | `{kind, content, filename?, market?, options?: {name: text}}` | The result of section 1, plus `importer_id` and `filename` |

No owner gate: an import only reads the caller's own text and returns a draft to the same
caller; it touches no shared state. `bot_text` spends AI tokens, which the AI framework already
limits per user with the monthly budget; `trade_history` reads candles only and is bounded by
its caps (2 000 trades, 50 000 bars, 80 candidates).

Errors use the usual shape `{"error": {code, message, details}}`.
