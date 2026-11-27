# 26 — Strategy import plug point (D106)

Turns something from **outside** the platform into an **unsaved, validated strategy rule draft**.
It is the base for a later "share a bot, analyse it, rebuild it as rules" feature. That feature is
**not built here**; section 7 says where it plugs in.

Code: `backend/app/strategy_import/` · API: `backend/app/api/strategy_import.py` ·
kit: `backend/tests/strategy_import_kit.py`.

## 1. What an importer is

An importer is a small, stateless object registered by id. It receives one **source** and returns
one **result**. It is the same shape as a broker (`docs/24`) or an AI provider: a descriptor, a
contract, a registry, a conformance kit.

**Source** (`ImportSource`): `kind` (`json` | `csv` | `text`, declared by the sender), `content`
(text), `filename` (optional, shown back only), `market` (`india` | `forex`, default `india`).

**Result** (`ImportResult`), always complete:

| Field | Meaning |
|---|---|
| `dsl_json` | The rule draft, or `null` when nothing usable was found |
| `valid` | True only when the draft passed `validate_dsl` (the same validator a save uses) |
| `errors` | `[{path, message}]`: why there is no draft, or why the draft is not valid |
| `notes` | Plain-language lines on what was understood. Never empty |
| `unmapped` | Everything in the source that did **not** go into the draft. Nothing is dropped silently |
| `confidence` | `exact` (the source already was a rule document) · `high` · `medium` · `low` (a shell; rules not known) · `none` (no draft) |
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

## 3. Limits and refusals (checked before any importer runs)

| Check | Result |
|---|---|
| Content larger than the importer's `max_bytes` (hard ceiling 262 144 bytes, UTF-8) | `422`, `details.reason = "too_large"`, `details.limit_bytes` |
| Binary content: a NUL, another control character, or U+FFFD (what a browser produces when it reads a binary file as text) | `422`, `reason = "binary"` |
| Empty content | `422`, `reason = "empty"` |
| `kind` not accepted by this importer | `422`, `reason = "kind"`, `details.accepted` |
| Unknown `market` | `422`, `reason = "market"` |
| Unknown importer id | `404` |

Problems **inside** readable text (broken JSON, bad CSV rows, a rule document that fails
validation) are not HTTP errors: they come back as a normal `200` result with `errors`.

## 4. Registry and descriptor

`ImporterDescriptor`: `id`, `name`, `kinds`, `help`, `uses_ai`, `markets`, `max_bytes`, `example`.
`registry.register(importer)` adds one; `registry.get(id)`; `registry.descriptors()`.
Adding an importer = one module + one `register()` call + one sample in the test file. Every
registered importer must pass `assert_conforms` in `backend/tests/strategy_import_kit.py`.

## 5. Nothing is stored

No table, no migration. The source and the result live only for the request, and the source is
never written to the log. Reasons: a bot export or a signal file can hold account numbers or a
paid signal provider's material; a draft is cheap to produce again; and the saved strategy version
is already the durable record. If a later analyser needs to keep work between requests (a long AI
run), it gets its own design and its own user-scoped table then.

## 6. The two importers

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

## 7. Extension point: analysers (not implemented)

A later `trade_history` or `bot_config` analyser has to do what a plain importer may not: read
stored candles around each trade, and call the AI framework (`app/ai/service.py`, with its
budget, logging and the validator repair loop already in `app/ai/strategy_draft.py`).

- Contract: `SourceAnalyser` in `contract.py`: `descriptor` plus
  `analyse(source, context) -> ImportResult`, where `AnalysisContext` carries the database
  session and the signed-in user. Same source, same result, same limits, same kit.
- Registry slot: `registry.register_analyser(analyser)`. The ids `trade_history` and `bot_config`
  are reserved (`RESERVED_ANALYSER_IDS`): a plain importer cannot take them. The slot is empty.
- The API needs no change: `GET /importers` lists a registered analyser like any importer and
  `POST /importers/{id}/run` passes it the context.
- Rules that still hold for an analyser: read-only on trading data, no strategy saved, the source
  is data and is never run (a bot's **code** is read as text at most; a bot's config is parsed),
  every assumption goes into `notes`, everything not expressed goes into `unmapped`, and
  `confidence` is honest (`medium` or `low` unless the rules were stated in the source).
- Decide when it is built: whether the source may be sent to an AI provider (the user must be
  told before it leaves the machine), whether an owner gate is needed for AI cost, and whether
  results are kept (section 5).

## 8. API (base `/api/v1/strategy-import`, bearer token; no owner gate)

| Method and path | Body | Returns |
|---|---|---|
| `GET /importers` | – | `{items:[{id,name,kinds,markets,help,uses_ai,max_bytes,example}], limits:{max_bytes}, kinds, markets, reserved_ids}` |
| `POST /importers/{id}/run` | `{kind, content, filename?, market?}` | The result of section 1, plus `importer_id` and `filename` |

No owner gate: an import only reads the caller's own text and returns a draft to the same
caller; it touches no shared state and costs nothing. An analyser that spends AI budget is
already limited per user by the AI framework.

Errors use the usual shape `{"error": {code, message, details}}`.
