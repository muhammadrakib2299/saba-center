# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## The build sequence is finished — all 26 steps

| Phase | | |
|---|---|---|
| **0** | the session path the database brought from another machine | §189, §193 |
| **1** | BOT - STAR's button price reaches the record and the books | §191 |
| **2** | the ledger stops counting money it gave back | §192 |
| **3** | prices stop flipping; a dead channel backs off | §192 |
| **4** | one account is opened once at a time; a flood wait is written down | §193 |
| **5** | six screens, from a dead endpoint to a locked buyer select | §193 |
| **6** | the record stops growing for nothing | §193 |
| **7** | the remote flag, the backup, the confirmation, the lockout | §193 |

Outside the sequence, also done: **§190**, the kookeey probe fix — `.env` was never wrong; the
*probe* dialled the raw `KOOKEEY_AUTHPWD-…` template and blamed the credential.

**Migrations added:** `a7c3e5b91d24` buttons · `b8d4f6a20c37` one sale per number per buyer ·
`c1a7e3f95b62` channel back-off · `d2f8b6c41e93` price-history index. The chain is linear —
one root, one head, no forks.

---

## Right now

| | |
|---|---|
| **Done** | `[x]` §195 — the *Account* column on the Sales table and the Inventory **Sold** tab. **Confirmed drawing in the browser** at 14:26: the two numbers sold today read *Md. Rakib*, the reconstructed ones read `..`, the second connected account |
| **Done** | `[x]` §196 — the **Sold tab opens on the newest sale**, not the newest import. Server sort key, client default, tab-switch fix. **26 tests pass** (6 new); `tsc`, `vite build`, `ruff`, `ruff format`, docs gate all clean |
| **Next** | `[!]` **sign in at `127.0.0.1:8765`** — the restart locked the vault, so nothing can be seen on screen until you enter the passphrase. Then `.venv/Scripts/python -m pytest -q` with the browser closed — the one gate still owed |
| **Last saved** | 2026-09-08 15:00 (+06) |
| **Branch** | `dev` — **committed and pushed.** `2277a01` carries §195 and §196 with the documents; `origin/dev` is level with it. **ahead of `main` by everything since `e61efc0`** (PR #19) — PR #20 is still owed, and is yours. A count is not written here: every commit that records one moves it |
| **Nothing is unpushed** | the working tree is clean apart from this line's own commit |

**§195 needed no restart after all.** The app was already restarted at 14:20, after the 13:49–13:58
source edits, so it was serving the new fields when the browser was pointed at it. The checkpoint
line that said *running the old code* was written before that restart and was stale.

**The app is running the new code** — restarted 14:33, PID 4848, `127.0.0.1:8765`, started
directly as `.venv\Scripts\python.exe -m app.server.cli serve` (no `--open`). `dist/` was rebuilt
at 14:40, after the tab-switch fix, and the server reads it from disk, so a browser reload is
enough — no second restart.

**The restart locked the vault.** The sign-in page asks for the passphrase as well as the
password, and that is yours to type; nothing on either screen can be confirmed by eye until it
is entered. The change itself is proven without the browser — see the paging test below, which
is the assertion that fails if the ordering ever moves into the browser.

## §196 — what changed, in three places

| Where | What |
|---|---|
| `app/server/services/inventory.py` | `SORTABLE["sold_at"]` — a **correlated `max(sold_at)`** over `sales`, so the ordering happens in SQL *before* paging |
| `app/web/.../InventoryPage.tsx` | `SERVER_SORT.sold_when → "sold_at"`; the *Sold* column marked `serverSort`; `sortParam` defaults to `-sold_at` **only on the Sold tab**; `setStateFilter` now clears the sort, so each tab opens on its own default |
| `docs/API.md` · `docs/UI-UX.md` | the whitelist now names `sold_at`, and the Sold view says why it opens where it does |
| `tests/test_the_sold_tab_opens_on_the_newest_sale.py` | 6 tests — newest first, the reverse, ascending, unsold trails, a re-sale sorts by its *latest* sale, and paging proves it is not a browser sort |

**Why not sort it in the browser.** The sale is on another table and is joined *after* the accounts
are chosen and paged. A browser sort would only reorder the 50 rows the server had already picked
by import date — the wrong 50 the moment there are more than 50 sold numbers. There are 32 today,
which is exactly why the bug would have looked fixed and come back later.

**One thing found on the way.** `setStateFilter` copied the whole query string when the tab
changed and deleted only the filters, so a `?sort=` set by clicking a header followed the
operator from tab to tab. It would have silently beaten the new Sold default — and it was
already wrong before this: *Worth* is a Sellable column, and sorting by it then switching to
Sold left the table ordered by a column that tab does not have. The tab switch now clears both
`sort` and `col.sort`.

---

## The documents, brought level (this commit)

| File | What it now says |
|---|---|
| `SESSION.md` | **§196** appended in full. **§195's closing corrected** — it said the app had not been restarted and the column was not on screen; the app *was* restarted at 14:20, before anyone looked, and both screens were then read in the browser. **The *Where this stands* block replaced** — the one that stood there was written on the other machine and described 226 accounts and 904 sales, none of which is here |
| `docs/API.md` | the `?sort=` whitelist named, `sold_at` explained, and the sorting row now says an unknown key falls back rather than erroring |
| `docs/UI-UX.md` | why the Sold tab opens where it does, why it is a server key and not a browser sort, and that switching tabs clears the sort |
| `docs/TODO.md` | header moved to §196; the *two tables are wider than the window* item stands, unchanged and still the operator's call |
| `TODO-NOW.md` | this file |

**There are two machines, and the log had lost track of it.** A ⚠️ block near the top of
`SESSION.md` concluded *"there is one working copy"*. It was written on **DESKTOP-IPQ2GLC**
(`D:\SB Projects\…`) and was right about itself. `hostname` here is **DESKTOP-1USL5GS** at
`D:\Projects\SB Pro\…` — the path that block called non-existent. Both exist; §194 already said
so in words. Every figure in the new status block is *this* machine's and is labelled as such.

**One number was wrong and is now right:** the migration chain is **50 revisions**, not 48 —
counted by walking `down_revision` rather than by trusting the earlier note. Still one root, one
head `d2f8b6c41e93`, no forks.

## What was checked on this machine after the pull (§194)

| Check | Result | Note |
|---|---|---|
| `git status` | clean | nothing modified, nothing untracked |
| `ruff check app/ tests/` | passed | — |
| `ruff format --check` | 241 files formatted | — |
| `scan_secrets.py --tracked` | clean | — |
| Migration chain | 48 revisions, **one head** `d2f8b6c41e93` | this machine's database is already at head |
| Test collection | **1,618 tests · 146 files · 0 errors** | the pulled tree imports cleanly |
| `test_docs_match_the_build.py` | 5 passed | — |
| `app/web/dist` | rebuilt 12:53 today | the running app is serving it |
| **Full `pytest -q`** | **not run** | see below — this is the only thing outstanding |

## The one thing that is not finished: the full gate

A suite that was killed is not a suite that passed, so, plainly: **no single pytest run has
covered the whole tree since Phase 4 began.** Four attempts on the first machine were killed by
memory pressure, reaching 53%, 57%, and two of six chunks.

**Every one of them was at zero failures.** Phases 1–3 have a complete green gate of their own
(1,587 passed · 5 skipped · 0 failed), every phase's own tests were written before its fix and
pass, and the regression neighbours pass after each change. `tsc`, `vite build`, `ruff`,
`ruff format` and the secret scan are all clean, on both machines. The evidence is strong; it is
not the gate this project's own rhythm asks for.

**First thing next session:** close the browser and run `.venv/Scripts/python -m pytest -q`.
Adding the pytest temporary directory to Windows Defender's exclusions would take that run from
~25 minutes to the ~9 the documents describe.

---

## What this machine's database actually holds — read 2026-09-08 13:32

**The counts moved while they were being read** — a verify-and-reconcile sweep was running, so
treat these as a snapshot, not a total.

| | Count | Note |
|---|---|---|
| Accounts | **77** — 25 alive · 28 sold · 24 unverified · 1 held | 52 have never been verified |
| Exits in service | **76 reachable · 1 auth_failed** of 77 | **the kookeey question is answered — they work** |
| Sales | **920** | tglion 429 · $291.45 — tg_get2 346 · $260.07 — botstar 145 · $0.35 |
| Sales reading $0.00 | **144**, all BOT - STAR | the 145th now carries a price — §191 is working live |
| `disposition` / `twofa_present` | still NULL / 0 on all 77 | nothing has got far enough through a sign-in to record one |

**This is not the database the earlier sections describe.** `docs/` was written on the first
machine, where there were 226 accounts and 187 unproven numbers. Data does not travel between
the two machines; only code does.

---

## Three decisions taken without asking, worth reading

**4.1 shipped in half.** The plan asked for *one long-lived Telethon client per connected
account*. `worker._run` calls `asyncio.run(func(payload))` — a new event loop per task, closed
when the task ends — and a Telethon client belongs to the loop that made it. A long-lived
client needs the worker on a single persistent loop first, which is a bigger change than this
phase and sits in the component §187 has just stabilised. What shipped is the **per-account
lock**, which removes the corruption risk; the churn that remains is a cost, not a hazard. The
rest is filed in `docs/TODO.md` as its own *Large* item rather than reported as done.

**7.1 deleted `allow_remote` rather than gating it on TLS.** Plain HTTP, set by nothing on any
screen, and it turned off the loopback host check — a bigger hole than the one §186 closed,
reachable by a typo in a `.env` file. There is nothing to gate it *on*: the vault key comes
from a passphrase held by one machine and the session cookie is not `secure`.

**7.2 makes backups restorable, and that is a trade-off.** The DEK is now wrapped a second time
under the **passphrase alone**, so a backup can be opened on a replacement PC — which none of
them could before, on an installation that has already had to recover its vault once. **A
copied database is therefore only as strong as the passphrase**: still Argon2id at the same
cost, but no longer impossible without this machine's keyring. Say so if you would rather have
it the other way; it is one commit to revert.

---

## Open, and needing you — none of it is code

- [x] ~~**The kookeey exits are unproven**~~ — **proven, and fine.** 76 of 77 exits in service
      read `reachable` here, and the verify log says it in words: *"the exit is fine
      (gate.kookeey.info:1000 answered in 337 ms) — Telegram did not finish the sign-in within
      45s"*. §190 was right: the probe was the problem, not the credential.
- [!] **`unreachable` still never meant dead.** With the exits proven, what is left is what you
      always said it was — sold, banned, frozen or 2FA-locked at Telegram. 52 numbers here have
      never been verified. `disposition` is NULL and `twofa_present` 0 on all 77 rows, because
      nothing has yet got through a sign-in to record one.
- [!] **Purge the two leaked strings from git history** — `git filter-repo`, then a
      force-push, after which every machine re-clones or hard-resets. Destructive to shared
      history; yours to run.
- [!] **Merge `dev` into `main`** when you are ready — PR #20. `main` has not moved since §185,
      and all 17 commits are already on `origin/dev`.
- [!] **BOT - STAR's 144 old sales** fill in as their receipts come back. The recent ones do it
      themselves — one already has. The rest need one `sync_seller_history(rescan="botstar")`,
      which nothing runs automatically; it is one deliberate read per buyer.
- [ ] **A duplicate refusal names no number.** `⚠️ ⚠️ Error, the number is already registered.`
      parses as `duplicate` with no phone — it is only in the *preceding outgoing message* — so
      `_apply` drops it. Found in your own chat export; filed in `docs/TODO.md`.
- [ ] **Four small code items** are all that is left of the four audits: the duplicate refusal
      above, the parser edges (`.5$` reads as 500 cents), the dead Hold/Release confirm dialog,
      and `source: "paste"` — a word the sale vocabulary does not know. The long-lived Telethon
      client is the one *Large* item.

## The machine bites

8 GB, and **0.6 GB of it free with the app and a browser running**. **One suite at a time, and
not beside the app.** Windows Defender scans every temp database the suite creates, which is why
a full gate takes ~25 minutes here rather than the documented ~9; an exclusion for the pytest
temp directory would fix that. `npm run build` worked with Chrome open, but §164's warning
stands for a cold build.

## If you are resuming after another power cut

1. Read the **Right now** table. A step marked `[~]` is where it stopped.
2. `git status`. Files marked `M` are the unfinished work — **do not discard them**.
3. `.venv/Scripts/python -m pytest -q` and `ruff check` before touching anything.
4. Continue from the `[~]` step.
