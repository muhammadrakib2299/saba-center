# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog and holds **the
build sequence**; `SESSION.md` is the history. **This file is only what is happening right
now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## There is one machine, and you are on it

An earlier checkpoint said this work sat unpushed on *the office desktop, DESKTOP-1USL5GS*.
**That was wrong.** `hostname` is **DESKTOP-IPQ2GLC** at
`D:\SB Projects\Master TG-Sell\TG_Sell_Automation`; the path that note named does not exist
here; `git reflog` shows §186–§188 were authored in this working copy; and `.venv/pyvenv.cfg`
records the venv as created at this path. `git fetch` confirms **`dev` == `origin/dev` ==
`e2cd8d4`** — nothing to push, nothing to pull. `dev` is **4 commits ahead of `main`**; that
merge is still owed. Full reasoning in `SESSION.md` §189.

---

## Right now

| | |
|---|---|
| **Doing** | `[~]` **Phase 1.1** — Phase 0 is committed and green |
| **Next** | `docs/TODO.md` → **The build sequence** → **Phase 1.1**, BOT - STAR's button price |
| **Last saved** | 2026-09-08 00:45 (+06) |
| **Branch** | `dev`, level with `origin/dev`, 4 ahead of `main` |
| **App** | **stopped** for the gate; restart with `run.cmd` |

### The gate, as it stands

```
price_sync in the live app       10 of 10 COMPLETED  ← was 50 consecutive FAILED
tests/test_a_session_path_…      4 passed (all four fail on the old code)
neighbours (66 tests)            passed
ruff check / format --check      clean, 224 files
scan_secrets.py --tracked        clean
pytest -q (full 1,548)           1,543 passed · 5 skipped · 0 failed — GREEN
```

---

## Phase 0 — what it was, in one paragraph

`data/` is git-ignored and is carried between machines by hand, and it brought an absolute path
with it. `seller_accounts.session_path` held
`D:\Projects\SB Pro\…\vault\sellers\8801351643115.session` — the *other* machine's path — and
three call sites in `app/server/services/price_sync.py` trusted that column while everything
else in the codebase derives the path. So `seller_health`, `sync_buyer_history` and
`seller_conversations` kept completing while **every** `price_sync` failed
`unable to open database file`, fifty times in one evening. It went ahead of Phase 1 because
Phase 1 *is* price sync: step 1.3 is *"a bot that stopped answering is not a failed sync every
hour"*, which cannot be verified while every sync already fails for another reason.

The suite could not have caught it: `FakeGateway.seller_session` drops its `session_path`
argument and every test seeds the column with `"ignored-by-the-fake.session"`. The new tests
subclass the fake to record the path it is actually asked for.

---

## Done this session (2026-09-07 23:45 → 2026-09-08)

- [x] **Measured the machine** and corrected the handover (above, and `SESSION.md` §189).
- [x] **Restored `.github/workflows/ci.yml` and `.githooks/pre-commit`** — deleted in the
      working tree and uncommitted, while `core.hooksPath` still pointed at `.githooks`, so the
      pre-commit gate was silently off.
- [x] **Phase 0.1, test first.** Four tests, all four failing on the old code, including a NULL
      column degrading to `Path("")` — the working directory.
- [x] **Phase 0.1, the fix.** Nine lines: `sync_all`, `sync_buyer_books` and `sync_one` derive
      with `seller_session_path(phone)`; three now-unused `from pathlib import Path` came out.
- [x] **Confirmed in production.** Restarted on the fix: 10 of 10 `price_sync` COMPLETED.
- [x] **Records written.** `SESSION.md` §189 and its *Where this stands* block, `docs/TODO.md`
      (Phase 0 added — the sequence is **eight phases** now), and this file.

## Open, and why

- [ ] **Phase 0.2 — `accounts.vault_path` carries the same stale path** on all 226 rows.
      **Cosmetic**: its only readers are the account-detail response and the importer that
      writes it; every real file access derives through `vault.session_path(phone)`.
- [!] **`scripts/rekey_vault.py` is untracked.** The vault passphrase was lost at 23:11 and
      re-keyed at 23:23; the tool that did it is not in git. It names no secret.
- [!] **The kookeey identity in `.env` is the pre-rotation one** — 208 of 222 exits answer
      `auth_failed`. This, not the code, is what blocks selling. **Phase 1 does not need it.**
- [ ] **Phase 1** — five steps, starting at 1.1: the `buyer_messages.buttons` JSON column and
      its migration. This is what turns BOT - STAR's 144 sales from $0.00 into real money.

## The machine bites

8 GB. **One suite at a time, and not beside the app** — two pytest runs alongside the server
took it down at 23:55. Close Chrome before `npm run build` (§164).

## If you are resuming after another power cut

1. Read the **Right now** table. A step marked `[~]` is where it stopped.
2. `git status`. Files marked `M` are the unfinished work — **do not discard them**.
3. `.venv/Scripts/python -m pytest -q` and `ruff check` before touching anything.
4. Continue from the `[~]` step.
