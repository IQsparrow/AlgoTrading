# Indian OrderFlow — security and data rights

## Data rights (Upstox API usage policy, read 2026-12-25)

| Use | Allowed |
|---|---|
| Live and past data for the account holder's own use | Yes |
| Storing it, depth included, without a time limit | Yes |
| Backtests and paper trading on it | Yes |
| Showing it to other users of a site or app | **No** |
| Passing raw data on | **No** |

So:

1. **Owner only.** Every Indian OrderFlow route and socket needs the role `owner`. A `member` gets "not allowed", not data. This is stricter than the gold feed, which is public data.
2. The token belongs to one person. Data fetched with it is shown only to the user who saved it.
3. No export, no public link, no sharing switch. A paid or public service would need a licensed data vendor first.
4. Recordings stay on the server's disk and in its database. They are not sent anywhere.
5. AI: only small tables of computed figures go to the model (as for gold), never raw depth, and never the token.

Not read yet: Upstox's general Terms of Use. The owner should read them before recording for more than a test.

## Secrets

| Rule | How |
|---|---|
| The token is never in code, logs, errors, chat or a file | Stored in `broker_connections`, encrypted (D91); no route returns it |
| The one-time feed address holds a code | Never logged; WebSocket frames are never logged (already so, since the gold work) |
| No password, PIN or login code is handled | Only the pasted analytics token, or Upstox's own login page |
| Read only | The analytics token cannot place orders; the plug-in has no order call and an allow-list of market-data addresses |
| Browser | Gets data, never the token |
| Log redaction | The existing test for secrets in logs is extended with an Upstox token shape |

## Switches

- `INDIAN_ORDERFLOW_ENABLED` (default `true`). Nothing connects before an owner saves a token and presses Start.
- Upstox can never be set live, so paper trading never reads prices from it (refused by the server, no button on the screen).
- The feed runs with the token of the owner who started it. Another owner sees that a feed runs, not its data, and cannot start one over it. If that person stops being an active owner, the feed does not start again.
- There is no live-trading switch in this module, because there is no order code in it. Real-money trading stays a separate, later, reviewed piece of work (D75).

## Still to do in phase 11

Dependency check, review of every new route for role and input limits, backup and restore of recordings, the VPS run book.
