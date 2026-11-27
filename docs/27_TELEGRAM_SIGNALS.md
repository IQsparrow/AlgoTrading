# 27 — Telegram signal reader (A-09, D107)

Reads messages from Telegram chats the user chose, turns the ones that match the user's own rules into
**outside signals** for one paper deployment, and hands them to the existing signals path (D96,
`app/signals`). Paper only. A signal is a request: the engine decides at the bar's close and every risk
check still applies. Code: `backend/app/telegram/`; routes: `backend/app/api/telegram.py`.

## 1. How messages are read

| | **Bot API** (recommended, built) | **User-account client** (not built) |
|---|---|---|
| What the user supplies | One bot token from @BotFather | api id, api hash, phone number, a login code, and a stored session |
| What it can read | Groups and channels the user **added the bot to** | Everything the account can see, including channels the user only follows |
| Sensitivity of what we store | The token controls only the bot; it is revoked in BotFather in seconds | The session is the user's whole Telegram account, as sensitive as a password |
| Login | None | Interactive code (and a cloud password if two-step is on) |
| Transport and dependency | Plain HTTPS, standard library, no new package | MTProto; needs a client library (Telethon or Pyrogram) |
| Risk to the Telegram account | None | Automated reading with a user account can get the account limited |

**Decision: Bot API first.** It needs no login, no new dependency and no credential that can damage the
user's account. Its limit is real: it **cannot read a channel the user merely follows**. For such a
channel the user forwards or copies the messages into their own group that holds the bot (and turns on
"count forwarded messages" in the link), or waits for the user-account reader.

Both sit behind one contract (`app/telegram/contract.py`, `TelegramReader`): `validate` (no network),
`account_key` (a non-secret id of the Telegram account, no network), `identify` (one call proving the
credentials work) and `read(credentials, cursor)` returning messages and the next cursor. Readers are
registered by id (`app/telegram/registry.py`) like brokers (D90) and AI providers (D94) and must pass
`backend/tests/telegram_kit.py`. `FakeReader` (`app/telegram/fake.py`) is the test reader.

Rules for any reader, now and later:
- The app **never automates a login** and **never stores a password**. If a reader needs a login code
  or a two-step password, the user types it themselves and it is used once and not stored.
- Tokens and sessions are stored **only encrypted** (Fernet, `CREDENTIALS_KEY`, same as broker keys, D91),
  are write-only in the API and never appear in a log line, an error message or a log row.
- One Telegram account feeds one user: `account_key` is unique across connections, because two readers
  of one bot would take each other's messages.

## 2. Messages are untrusted

A Telegram message is text written by someone outside. It is:
- never executed, never evaluated, never loaded as a rule document, never used to build a query, a URL,
  a file path or a command (database access is through bound parameters only);
- compared, after normalising, with **words the user wrote** in the link's rules. Rules are plain words
  and phrases. Regular expressions are not accepted, so a hostile message cannot stall the reader;
- able to become only one of the three existing actions, `ENTER_LONG`, `ENTER_SHORT` or `EXIT`, and only
  for the one deployment the user linked to that chat. It cannot name an instrument, a quantity, a
  price or another deployment. Sizing, stops and every limit come from the deployment's strategy and
  the account's risk profile, as for any outside signal.

Who can trigger a signal: anyone who can post in the linked chat. The owner steps (section 8) say to use a
channel or group where only trusted people post. The excerpt and the chat title shown in the UI are
outside text and must be rendered as plain text.

## 3. Signal links and parse rules

A **signal link** joins one chat (by its numeric chat id) to one deployment the user owns. The deployment
must be an outside-signal deployment (`signal_source = "external"`) on a paper account; a rules
deployment is refused when the link is made and again when a message arrives. One chat may feed several
deployments (one link each); the pair chat + deployment is unique per user.

Rules (`ParseRules`, stored as JSON on the link):

| Field | Meaning |
|---|---|
| `enter_long`, `enter_short`, `exit` | Lists of keywords or phrases (up to 20 each, 60 characters each) |
| `symbol_words` | Optional. If not empty, at least one of these must be in the message |
| `ignore_words` | If any of these is in the message, it is ignored |
| `count_edited` | Whether an edited message is parsed. Default `false` |
| `count_forwarded` | Whether a forwarded message is parsed. Default `false` |
| `ai_parse` | Ask the AI when no keyword matched. Default `false` (section 4) |

Matching (pure functions in `app/telegram/parser.py`): the text is Unicode-normalised (NFKC), case-folded,
and every character that is not a letter or digit becomes a space, so `#BUY!!`, `Buy,` and `buy` are the
same word. A keyword matches **whole words** in order (`go long` matches "GO  LONG now", not "along").
A word ending in `*` matches a prefix (`buy*` matches "buying"). Order of checks and outcomes:

1. no text → `no_text`; edited and not counted → `edited_skipped`; forwarded and not counted → `forwarded_skipped`
2. an ignore word present → `ignored`
3. symbol words set and none present → `symbol_missing`
4. keywords of exactly one action present → that action (`matched`)
5. keywords of two or more different actions present → `ambiguous`; **no signal, nothing is guessed**
6. none present → `no_match`

Negation is not understood ("don't buy" contains `buy`); put such words in `ignore_words`.

## 4. Optional AI parse (off by default)

With `ai_parse` on, a message that passed steps 1–3 and ended in `no_match` is sent to the user's default
AI provider through `app.ai.service.run` (use case `telegram_parse`): monthly token budget checked, one
call-log row, prompt and answer not stored. The answer must be exactly `ENTER_LONG`, `ENTER_SHORT`, `EXIT`
or `NONE`; anything else is `ai_unclear` and no signal. No provider, budget used up or a provider error is
`ai_unavailable` and no signal. The AI never sees more than the first 1000 characters, cannot choose the
deployment, and its answer goes down the same risk-checked path. A message that tells the model what to
answer can at most produce one of the three actions, which a matching message could do anyway. Turning
this on sends message text to the AI provider; the UI must say so. The dry-run route never calls the AI.

## 5. Time and de-duplication

- A signal is stamped with the **server clock when the message is read**, exactly like the webhook. The
  time inside the message is never used as the signal time, so a sender cannot backdate.
- Telegram's own send time (edit time for an edit) is used for one thing only: to **drop** a message that
  is older than `TELEGRAM_MAX_MESSAGE_AGE_SECONDS` (default 120) when it is read (`stale`). It can only
  remove a signal, never move one.
- De-duplication key: `tg:<chat id>:<message id>` on the deployment (the existing `dedupe_key`). One
  message gives at most one signal per deployment: a redelivered update, or an edit of a message that
  already gave a signal, is `duplicate`. An edit of a message that gave no signal can give one if
  `count_edited` is on.

## 6. What is kept, and what is not

Kept per link, in `telegram_messages`: read time (UTC), chat id, message id, whether it was an edit or a
forward, an **excerpt of at most 120 characters**, the outcome, the action if any, a short detail and the
signal id if one was made. Retention: **30 days and the newest 500 rows per link**, whichever is smaller;
older rows are deleted as new ones arrive. Also kept: the chats the reader has seen (id, title, type, last
seen) so the user can pick one, and the reader's cursor.

Not kept: the full message text, media, sender names or ids, messages from chats with no enabled link
(only the chat's id and title are noted), anything from an AI call beyond the token counts, and the token
in clear. Deleting the connection deletes its links, seen chats and message log.

## 7. Failure behaviour — nothing queues up and fires later

| Situation | What happens |
|---|---|
| Reader off (`TELEGRAM_READER_ENABLED=false`, the default) | Nothing is read. Connections, links and the dry run still work |
| Our server or the poller was down | Telegram holds updates for up to 24 hours. On return they are read once, every message older than the age limit is logged `stale` and dropped. No burst |
| Telegram unreachable or a 5xx | Error noted on the connection, next try after a growing wait (5 s to 5 min). Nothing is retried per message |
| Telegram says slow down (429) | Wait the time Telegram names (capped at 10 min) |
| Token revoked or wrong (401) | Connection state `unauthorized`; it is not polled again until the user saves a token |
| Another program reads the same bot, or a webhook is set on it (409) | State `conflict`, retried after a wait; the UI shows the reason |
| `CREDENTIALS_KEY` changed | State `unreadable`; the user enters the token again |
| Deployment paused (`enabled=false`) | Entries are dropped (`deployment_paused`). `EXIT` is passed on, because closing reduces risk |
| Deployment gone, or no longer the user's | `deployment_missing`; the link is switched off with a note |
| Deployment is a rules deployment, or the instrument cannot be shorted | `refused`, with the reason from the signals path |
| More than 30 signals a minute for the deployment (existing limit) | `rate_limited`; the message is dropped, never retried |
| User deactivated | Their connection is not polled |

A message is handled once. Whatever the outcome, it is not put back for another try. Only one backend
process polls (Postgres advisory lock, like the live runner).

## 8. Owner steps (Bot API)

1. In Telegram open **@BotFather**, send `/newbot`, choose a name. Copy the token. Use a **separate bot**
   from the alerts bot if you like; one bot can do both, but only this app may read its updates.
2. For a **group**: in BotFather send `/setprivacy`, pick the bot, choose **Disable** (otherwise the bot
   sees only commands). Then add the bot to the group. For a **channel**: add the bot as an
   **administrator** (no rights needed beyond being admin).
3. In the app: Signals → Telegram → paste the token → Save → **Check** (shows the bot's name).
4. Set `TELEGRAM_READER_ENABLED=true` in `.env` and restart the backend. This is the only switch.
5. Post any message in the group or channel. It appears under "Chats seen". (Or type the chat id.)
6. Create an outside-signal paper deployment if there is none, link the chat to it, write the keywords,
   and use "Test a message" before enabling the link.
7. To stop: disable the link, or delete the connection, or `/revoke` the token in BotFather.

## 9. Not built / to verify with a real account

- The user-account reader (section 1). Open questions for it: where the login code is typed, session
  rotation, and Telegram's terms for automated reading.
- Sender allow-list for groups; multi-part signals (entry, stop, target in the message); replies.
- Everything in `app/telegram/bot_api.py` follows the published Bot API and is tested against a fake
  transport only. To check with a real bot: `getMe`, `getUpdates` shapes for group messages, channel
  posts, edits and forwards; the 401, 409 and 429 answers; and the privacy-mode step above.
