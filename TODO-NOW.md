# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning (load shedding), and the PC
dies with it. This file is saved after every step, so a new session — a person or Claude — can
pick up in under a minute instead of guessing. `docs/TODO.md` is the long backlog;
`SESSION.md` is the history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Right now

| | |
|---|---|
| **Doing** | §187 — a serial task waits its turn; the account guard sees every live lease (worker batching fix) |
| **Step** | 6 of 7 — committing §187 (code, tests, SESSION §186 + §187, docs/TODO.md, this file) |
| **Last saved** | 2026-09-07 21:47 (+06) |
| **Branch** | `dev` — uncommitted: `app/server/worker.py`, `tests/test_a_thousand_accounts_is_not_five_hours.py` |

### Steps for this piece of work

- [x] 1. Recover what the last session was doing (from the scratchpad, the git diff, the audit reports)
- [x] 2. Fix the one lint error (`run_start` unused in the new test) and the stale `loop` docstring
- [x] 3. Run the full test suite — **1,539 passed, 5 skipped, 0 failed** (1,544) at 21:34
- [x] 4. Wrote the **§186** and **§187** entries in `SESSION.md`, and replaced the stale *Where this stands* block with this machine's own reading
- [x] 5. Updated `docs/TODO.md`: new header, and a new section holding every open finding from the four audits
- [~] 6. Commit §187 (code + docs + this file) in the house style
- [ ] 7. Update this file: move §187 to *Done today*, put the next item under *Doing*

---

## If you are resuming after a power cut

1. Read the **Right now** table above. The step marked `[~]` is where it stopped.
2. Run `git status`. Files marked `M` are the unfinished work — **do not discard them**.
3. Run the quick checks before touching anything:

   ```
   .venv/Scripts/python -m pytest tests/test_a_thousand_accounts_is_not_five_hours.py -q
   .venv/Scripts/python -m ruff check app/server/worker.py tests/
   ```

4. Continue from the `[~]` step. Save this file again after every step.

---

## Queue — what comes after §187

**0. BOT - STAR (asked by the operator 21:20).** Its `/cap` command stopped answering today, so the
   hourly price ask fails. The buyer publishes prices on a channel the app already reads
   (`-2357669926`). Wanted: stop depending on `/cap` for this buyer; read its bot chat (the
   app's record + the browser) to see how each sold number and its price appear; make the
   Sales page show this bot's sales with prices. → becomes **§188**.


From the selling / pricing / reconciliation audit (2026-09-07, 20:01), in order of damage:

1. **Refused sales are counted as money earned** on the Dashboard and on a buyer's card. Small fix.
2. **A price flips twice an hour** between the channel's number and the bot's list, and the same
   price-drop alert is raised again every hour (D26 was never implemented). Medium.
3. **Reconciliation is blind to time**: an old "Congrats" replayed after a re-import marks fresh
   stock sold; two sales for one number can exist. Medium, touches the database.
4. **A refusal rewrites the offer even after the money landed.** Small.
5. **A private buyer channel fails every minute** with no back-off and no notice. Medium.
6. **The bot's price list is read from one message**; if Telegram splits it, half the buyer's
   countries are delisted every hour. Small.
7. Flood waits stall the worker; one Telethon client per pass churns the session file. Larger.
8. Retention: `sync_runs.prune` is never called; price history grows one row per look. Small.
9. Parser edge cases (`.5$`, `FULL` with no price, `_quantity` fallback). Small.

Left open by the security audit (2026-09-07, 19:56) after §186:

- `allow_remote` is plain HTTP with no TLS; backups cannot be restored on another machine
  (the pepper never leaves this PC) and the keyring fallback is silent; the confirm token is
  not single-use; every browser on this PC shares one lock-out address.

---

## Done today (2026-09-07)

- **§186** — the front door answers this machine, and only about itself (committed `a70a30d`,
  20:58). SESSION entry still owed → step 4 above.
- §182–§185 — UI passes, committed in the morning with their entries.
