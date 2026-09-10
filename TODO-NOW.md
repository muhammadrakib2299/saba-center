# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-10

**§201, §202 and §203 are built and green, not committed yet.** Three things the operator asked
for in one sitting, all in the inventory:

| § | What | Decision |
|---|------|----------|
| 201 | The four per-account actions the registrator's console has — **change proxy · sign out other devices · clear all data · sign out** — plus the drawer as five tabs (**Session · Sidecar · Actions · Chats · Activity**) | **D68** |
| 202 | *Dead* and *Refused* were one question. A refusal keeps the row and is set aside as **dead**, with Telegram's own sentence on it; the *Refused* screen is gone | **D69** |
| 203 | TG GET answering `/start` with *"under maintenance"* now **stops the run before the number goes out** | **D70** |

**New endpoints:** `POST`/`DELETE /accounts/{phone}/exit` · `POST /accounts/{phone}/scrub`.
**Gone:** `GET /accounts/refused`.
**Migrations:** `a1d4f7b28c65` (`accounts.scrubbed_at`) → `b7c2e91d4a68` (193 refused numbers get
their rows back — rehearsed on a copy: 97 → 290 accounts, downgrade removes 160 and keeps the 33
the books already name in a sale).

`[!]` **The live app is still on `a1d4f7b28c65`.** It reloads on file change and has picked up the
code, but the backfill runs at the next *start*, so the 193 rows appear then. Nothing is lost
either way — restart when it suits.

---

## Done today

- [x] Read the reference project (`SBPRO-saba-mobela`, `:9999`) end to end — `accounts.js` for the
      cell, the tabbed modal and the three tabs; `accountswork.py` for `proxy_set`, `proxy_reset`,
      `terminateSessions`, `ClearAll`, `CloseCurrentSession`
- [x] **§201** the two actions that had no door here: an exit typed by hand, and *clear all data*
      (eight guarded steps, `first_name` and 2FA kept, the authorisation reset last, refused for
      `sold` and `offered`, and the credential never touched)
- [x] **§201** the drawer becomes five tabs; `useLoginCode` shared with the hand-sale; the `…` menu
      carries the four actions — the operator's own correction, and the extra *Open* button the
      first cut added came back out
- [x] **§202** a refusal sets the account aside instead of deleting it; a proved sign-in clears a
      `dead`/`banned` fate and no other; the *Refused* endpoint, service, table, tab and count are
      gone; the 193 historical refusals restored by migration
- [x] **§203** `EventKind.UNAVAILABLE`, the number never sent, the offer `aborted` so **B6** does
      not count it, the run stopped with `buyer_unavailable`, and the stop reasons named in words
      on both screens
- [x] **New and amended tests: 49 green** across the five files the three tasks touch; `ruff check` / `ruff format` clean, `tsc` clean,
      the UI builds
- [x] Documents: DECISIONS (**D68**, **D69**, **D70**), PRODUCT (**B37**, **B3a**, §8), API,
      WORKFLOWS (**B3** and the run's stop), UI-UX, DATABASE, SESSION §201–§203

## Next, when the work resumes

- [ ] **1 · `[!]` Commit and push**, then PR into `main` with §200.
- [ ] **2 · `[!]` Connect a Telegram account.** `seller_accounts` has been empty since 2026-09-09
      16:34 (`seller.deleted`), so a run refuses with `run.no_seller` and the hand-sale watcher has
      no chat to read. The login-code reader still works — it dials the account, not the seller.
- [ ] **3 · `[!]` TG GET is under maintenance.** That is what §203 was found on. Nothing to fix;
      the run will stop cleanly and say so until the bot is back.
- [ ] **4 · One real clear, watched.** The Telethon half of `scrub()` has only ever run against the
      fake. Do the first one on a number that is not going to a buyer today and read the task
      result step by step.
- [ ] **5 · From §200:** NewOne's selling path (`send-code` → `sign-in` → `check-password`),
      routing on `high_freeze_risk`, the per-country verification delays, `GET /dashboard`.
- [ ] **6 · From before:** the Dashboard still scrolls; Inventory and Sales are wider than a laptop
      window.

## Owed to the operator

`[!]` **PR into `main`.** `dev` is ahead by everything since `e61efc0` (PR #19), including §200–§203.

**Last saved** 2026-09-10, with the full suite running.
