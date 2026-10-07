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
2. `[~]` **Dead-status fixes**
   - (a) classify by Telegram's real error — password step → 2FA Waiting; revoked, unregistered,
     expired, deleted → Dead with the exact reason; banned → Banned.
   - (b) a connection whose connect failed is always closed.
   - (c) an *alive* verdict survives a slow snapshot; no second dial for a session just proved.
   - (d) the same classification for the connected accounts' health check.
3. `[ ]` **2FA handling** — a sidecar that says a password is set and does not carry it goes to
   2FA Waiting at import, with no verification dial.
4. `[ ]` **The full suite**, once, at the end.
5. `[!]` **Connects / Proxy** — the rename is small; the Proxy tab needs a decision on what a
   connected proxy is for (a pool for imported accounts, or the exit of the operator's own
   connected accounts — which today use none).
