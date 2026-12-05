---
name: secrets-and-sessions
description: Rules for keys, tokens, logins and sign-in sessions. Use in every task that touches a connection, a login, the browser, the MT5 terminal inputs or a helper script.
---
# Secrets and sessions

1. Never read, print, copy or summarize `.env`. New settings: add the **name** to `.env.example` with a safe default and tell the owner which line to add.
2. Never print a secret to the terminal or the chat: API key or secret, broker session token, MT5 pairing token, Telegram code or session, a signed-in user's token. That includes helper scripts: a script may use a value, never echo it.
3. Never write a secret to a file: no `.set` preset with a token, no scratch file, no test fixture, no screenshot. Pairing tokens are shown once in the app and pasted by the owner.
4. **The owner does every login**: Flattrade password and one-time code, Telegram code, GitHub. Never automate, store or ask for them. When a session is needed, stop and ask the owner to log in, then continue.
5. **Do not mint a sign-in for yourself.** Do not create an access token with the app's own code to drive the browser or the API. Ask the owner to sign in to the browser tab, or use a test user from a seed file on a local dev host. If the owner has approved a temporary dev sign-in for a walk, never print it, and remove it from the browser afterwards.
6. If a secret does appear in output by mistake: say so in the report, name which one, and tell the owner to rotate it. Never "restore" a rotated token by writing its hash yourself.
7. Logs, error messages, validation errors and chart text never contain a token or a request body that holds one. Add a test when you add a route that takes a token.
8. Screenshots: no secret visible; account numbers masked to the last four digits.
9. Scratch work lives outside the repository and is never committed. `git status` must show only intended files; stage by path, never `git add -A`.
