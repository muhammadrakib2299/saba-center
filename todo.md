# todo — the import pass, 2026-10-07

Asked: focus on the Imports page and the import flow. Each item, in order: **a failing test
first → the fix → the neighbouring tests and ruff → this file and `lessons.md` → a local
commit on `dev`.** Nothing is pushed until the operator says so.

Status: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

## Decisions already made

- **No per-account browser.** Verified before anything was written: importing and verifying
  four accounts started **no process at all**, and the 24 `chrome.exe` on the machine were one
  ordinary Chrome window. Nothing is built unless the code proves it is needed — it does not.
- **A sidecar that carries a valid 2FA password** keeps today's behaviour: verified, and sold
  when otherwise eligible.
- **Telegram's password step without the password** is **2FA Waiting**, never Dead. With the
  password held it is 2FA Waiting too: a session stopped at that step cannot read a login code,
  so it cannot be sold as it is — but holding the password means no 7-day reset is started.
- **Connection lifecycle first** among the dead-status fixes: a failed or retried connection is
  closed, and no dial is repeated that could make Telegram revoke a live key.

## The items

1. `[x]` **Chrome cleanup**
   - `[x]` Removed `app/web/.design-sync/` on `dev` — the same 165 files `main`'s `aa2e7b3`
     removed, so the two branches merge without a conflict. It was the only code in the tree
     that ever launched a (headless) Chromium.
   - `[x]` `serve --open` has a switch: `TGSELL_OPEN_BROWSER=false` (`config.py`, `cli.py`,
     `.env.example`, `docs/env.md`). The default is unchanged.
   - `[x]` `tests/test_the_app_starts_no_browser_of_its_own.py` — nothing in `app/` or `scripts/`
     drives a browser (red before the removal), the switch works (red before it existed), and an
     import plus its health scan start no process (a guard: it was already true).
   - `[x]` Neighbouring tests: 63 passed (browser-opening, single instance, Ctrl+C, docs-match,
     `.env.example` readers, secret scan). Ruff clean.
2. `[x]` **Dead-status fixes** — the cause, verified in Telethon 1.43.2: `is_user_authorized()`
   catches every `RPCError` and `get_me()` swallows every 401, so every 401 was filed *dead*
   under one sentence; and a failed connect could leave its connection open.
   - `[x]` (b) **A failed connect is always closed** — `account_session` and `_connect_seller`
     close the client whatever failed it (flood wait, server error, `AUTH_KEY_DUPLICATED`, an
     `api_id` refusal, a cancellation). Before, only a timeout or a network error was closed, and
     the operator's own accounts were never closed at all.
   - `[x]` **No dial that cannot help** — a flood wait met while connecting is the gateway's
     `FloodWait` with Telegram's seconds: verification records it and does not re-dial, and the
     import no longer hands it to a fresh exit (a new IP seconds later). `AUTH_KEY_DUPLICATED` at
     connect is `SessionEnded`: dead once, not dialled again.
   - `[x]` (a) `whoami` asks `users.getUsers(self)` itself and reads the error: password step →
     `NEEDS_2FA` (2FA Waiting — marked a wall when no password is held, so no reset Telegram
     cannot grant is queued; a note of its own); banned → Banned; `AUTH_KEY_UNREGISTERED`,
     `SESSION_REVOKED`, `SESSION_EXPIRED`, `USER_DEACTIVATED`, `AUTH_KEY_DUPLICATED` → Dead, with the
     name; anything else → unreachable.
   - `[x]` (c) a slow snapshot no longer overturns *alive*, and nothing more is read from a session
     that is not signed in.
   - `[x]` (d) the connected accounts' health check reads Telegram the same way; one stopped at the
     password step is signed out with *"reconnect it and enter the password"*.
   - `[x]` Tests, 37 new: `test_telegram_is_read_for_what_it_said.py` (23 — a real Telethon client
     with only the network stubbed, and what verification and the health check then do; 19 red
     before, 4 guards) and `test_a_failed_dial_is_closed_and_not_repeated.py` (14 — 13 watched red
     with their own fix taken out, 1 guard).
   - `[x]` Neighbouring: 85 test files, 946 passed and 1 failed — `test_p6`'s import scan, which
     scripted "signed in, password standing" as `NEEDS_2FA`, a shape the real adapter never
     produced; it now means the password step. Rescripted as `ALIVE` + `has_cloud_password`
     (D84's real shape), its intent unchanged: the reset is still queued without a click. The
     files touching the health check, re-run on the final code: 111 passed. Ruff clean.
3. `[ ]` **2FA handling** — a sidecar that says a password is set and does not carry it goes to
   2FA Waiting at import, with no verification dial.
4. `[ ]` **The full suite**, once, at the end.
5. `[!]` **Connects / Proxy** — the rename is small; the Proxy tab needs a decision on what a
   connected proxy is for (a pool for imported accounts, or the exit of the operator's own
   connected accounts — which today use none).
