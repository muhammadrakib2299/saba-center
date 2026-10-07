# lessons — what each fix taught

One section per item in `todo.md`, written when the item is done: what was true, what was
assumed, and what to do differently next time.

## 1. Chrome cleanup

- **Check the premise before building the fix.** The report asked to replace "continuously
  spawning Chrome instances, one per account" with headless Chromium. Watching the process tree
  through a real import and health scan showed the app starts **no process at all**; the 24
  `chrome.exe` on the machine were **one** Chrome window the operator opened from the taskbar.
  Building the asked-for per-account browser would have added a heavy dependency to fix nothing,
  against a deliberate decision (TECHNOLOGY.md: *headless-browser automation — not used*).
- **One Chrome window is twenty-odd processes.** Renderers per site, GPU, network, utilities,
  crash handler. In Task Manager that reads as a leak; it is how Chrome is built.
- **Find the parent before blaming a process.** The useful question about a running `chrome.exe`
  is who started it — here `explorer.exe`, i.e. a person. A browser the app launched would have
  had the app's Python as its parent.
- **`wmic` is gone on this Windows 11 build.** A check written as `wmic … 2>/dev/null | grep …`
  prints nothing and *looks* like "nothing found". Use PowerShell's `Get-CimInstance` or the
  Toolhelp32 API, and never hide the error of the tool doing the checking.
- **Mirror a deletion; do not edit what the other branch deleted.** `main` had already removed
  `.design-sync/`. Removing the same files on `dev` merges cleanly; fixing them on `dev` instead
  (the obvious "add a `finally`") would have been a modify/delete conflict for nothing.
- **For the record, should UI checks come back:** a Playwright script must close its browser in a
  `finally`. The deleted checks called `browser.close()` only on the success path.

## 2. Dead-status fixes (a–d)

- **Read the library, not its name.** `is_user_authorized()` sounds like a yes/no about the
  session; in Telethon 1.43 it catches **every** `RPCError` and answers `False`, and `get_me()`
  quietly returns `None` on any 401. The app's `except SessionPasswordNeededError →` branch could
  never run — dead code that looked like coverage. Ten minutes in the installed source settled what
  months of notes ("2,214 of 2,258 rows say *no authorisation*") could only hint at.
- **Verify a claim in the source before acting on it — including my own.** My first diagnosis said
  a flood wait could file a live account dead. Reading `connect()` showed it cannot: an authorised
  session is proven inside `connect()`, and a flood wait comes out as *unreachable*. The real damage
  was narrower (every 401 → dead) and different (connections left open). Saying "I was wrong"
  before coding cost a message; coding the wrong fix would have cost the stock.
- **Test against the real library with only the network stubbed.** Every earlier test ran on the
  fake gateway, which returns verdicts directly — it cannot exhibit a third-party library's
  swallowing. A real `TelegramClient` with `_call` replaced reproduced the collapse exactly
  (16 red), and stays a guard if Telethon changes underneath.
- **A verdict nothing re-checks must come only from explicit evidence.** *Dead* is never looked
  at again automatically, so a wrong one is permanent. Only Telegram's own finality
  (`AUTH_KEY_UNREGISTERED`, `SESSION_REVOKED`, `SESSION_EXPIRED`, `USER_DEACTIVATED`,
  `AUTH_KEY_DUPLICATED`) may write it; everything uncertain is *unreachable* — retried, cheap to be
  wrong about.
- **Close in every failure path, before any retry.** `except BaseException: close(); raise` — not
  a list of the exceptions someone thought of. The open connection behind a flood wait is exactly
  the "same key, two places" that makes Telegram revoke a live key.
- **A retry must respect why it is retrying.** A hang is worth one more try; a flood wait is
  Telegram saying *when*, and retrying sooner — or from a fresh exit, a new IP — only adds risk.
- **Making a dormant path real wakes its consumers.** `NEEDS_2FA` had never been produced, so three
  places had never met it: the wall flag was *cleared* by it, a reset Telegram cannot grant would
  have been queued, and the connected-account health check fell through and left the account
  "connected". When an enum value goes live, check every reader of it.
