# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-10, afternoon

**§200–§206 are on `main`** — PR #23 merged, `dev` was 0 commits ahead when this session began.
The two items this file owed on arrival are both closed: the PR landed, and **a Telegram
account is connected** (`+880 1611 345818`, "Md. Rakib", default, syncing).

**Baseline before today's work:** `run_suite_chunked.py` — **1,795 passed, 5 skipped, green**.

**This session built §207 (money), §208 (UI) and §209 (the missing sidecar).**

* §207 and §208 are **committed and pushed** — `144f6db`, `934dbe2`, `f4ba766`. Suite after
  them: **1,800 passed, 5 skipped**.
* §209 is **written and green on every import test (92)**; the full suite is running over it.
  Not committed until it comes back green.

The operator also asked about the shared numbers mid-session. That one needed no code — it is
a switch, answered below.

---

## §207 — the sale the buyer answered and the books never heard · **committed** `144f6db`

The operator found it on the running app: `+584146320674`, sold to TG-Lion for **$0.90** on
08 Sept, reading *pending · overdue 27h 53m · nothing recorded* — while the buyer's own chat
held `🔴 Deleted +584146320674 No Add`, sent **2026-09-09 03:49:05Z**.

Two independent faults, either one enough on its own:

- [x] **A stored `event_kind` is a snapshot of the parser.** Fixed by re-deriving on every
      pass (`reconciliation.reread_unparsed`), not by a fourth migration. Rule kept from
      `d6a2f04b8e15`: **only ever fill a blank.**
- [x] **`deleted` was not a kind the books acted on.** It now joins `rejected`/`frozen`.
      `refusals.apply` still leaves the *account* alone for anything but spam (**D62**
      unchanged) — widening that is filed in `docs/TODO.md`, not taken quietly.
- [x] **5 new tests**, three verified red first. Neighbouring files: 109 passed.
- [x] **Rehearsed on a snapshot of the real database** (SQLite backup API — the app is running
      on that file): **19 rows gain a late-learned kind, exactly one sale changes** (933 →
      `rejected_at = 2026-09-09 03:49:05Z`). No sale un-verified, no money moved.

**[!] It has not run against the live database yet.** It will on the next reconcile pass after
a restart, or immediately from *Sales → Reconcile*.

## §208 — the UI, as the operator chose it · **committed** `934dbe2`

- [x] **The two wide tables scroll rather than drop.** The operator's call. `hideBelow` is off
      on Sales (2 columns) and Inventory (2); it stays for the six other tables. Verified in
      the running app at an 892px table: Sales keeps all 11 columns, the Sold tab all 13,
      Inventory all 8; the page never scrolls sideways; the pinned Actions column keeps its
      shadow, and at the far end the last column ends exactly where Actions begins.
- [x] **The dead Hold/Release confirm dialog is gone** — removed, not wired up: it was never
      finished, and every action it stood in front of is reversible in one click.
- [x] **Reconcile-by-paste stops writing `source: "paste"`** — the server's `buyer_history`
      stands. No sale on record carried it.
- [x] **A rehearsal stops claiming the buyer answered** — it reads *Not contacted*.
- [x] **The Buyers cards can be read to the end** — four lines, then *Read the rest*, shown
      only when something is actually behind the clamp.
- [x] **The copy pass is closed** — four of its five named areas were already done (measured,
      not assumed); three genuine holdovers fixed, all in the run console: *OTP requested* →
      *The buyer asked for the code*, *Classifying* → *Reading the buyer's reply*, and the
      code panel's *"submitted through the authorized flow"*.
- [x] `tsc -b --noEmit --force` clean · `vite build` clean · every claim checked in the app.

## The shared numbers · **answered: it is a switch, and it is off** `[!]`

**Asked**, 2026-09-10, from Inventory → sellable: *"ready column have shared number … those
number don't have permission to start selling automatically or sell by hand … also make them
like sellable, ready, alive"*.

**Nothing needs building. It is one setting**, and the operator's own call by design:
**Settings → Site Settings → Selling → *"Hand over an account that is still shared"***.

Rehearsed on a snapshot of the real database:

| | ready | blocked | first blocker |
|---|---|---|---|
| as it stands (off) | **6** | **10** | `other_sessions` × 10 |
| with the switch on | **16** | **0** | — |

- **Selling by hand was never blocked.** `manual_sales` lists only *already sold* and *this
  availability cannot be sold* as blockers; other devices are a **warning** on the drawer. What
  the *Ready* column's `shared` pill means is "an automated run will skip this", not "you
  cannot sell it".
- **What the switch costs.** A buyer that requires sole possession — TG GET and TG-Lion both
  do — refuses to credit a number that still has another device on it, and waits a day. That
  is what the setting is for: it is off so the refusal is not bought by accident.
- **The free alternative is a few hours away.** Telegram lets a session sign the others out
  once it is a day old, and the app does it automatically right before the hand-over
  (**D57**). All ten clear themselves between **11 Sep 00:09** and **12:55 local**: four before
  02:00, six after 05:00. Left alone they become ready with no refusal risk at all.

**Not switched on.** It changes live selling on real stock with a money consequence, and it is
one click on a page the operator was already looking at.

## §209 — a session with no sidecar is rebuilt and asked · **done, awaiting the suite**

**Asked for**, 2026-09-10, from the Imports page: import #11 admitted 12 and shelved one —
`58414…064`, *broken · sidecar missing*. **297 numbers were in that queue** on this machine.

- [x] A lone `.session` is rebuilt rather than shelved: number and country from the filename
      (**B4**), `api_id`/`api_hash` **borrowed from the delivery's own sidecars**. Nothing is
      invented — a delivery with nothing to learn from still waits, which keeps **B2**'s
      waiting room honest and left `test_an_orphan_resolves_when_its_other_half_arrives`
      untouched.
- [x] Staged in `data/inbox/rebuilt/<import_id>/` so `store_pair` puts a real sidecar in the
      vault, marked
      `rebuilt_by_tgsell` with a sentence saying what it is; a note on the row too.
- [x] **It admits nothing** — the account is created `unverified` and Telegram decides
      (**D41**, **D69**). `test_telegram_still_decides` says so.
- [x] The pre-scan stopped saying *"would wait in quarantine for it"*, which is now untrue.
- [x] **7 new tests**, six watched fail first. **Two existing tests described the world this
      replaces** and were rewritten (`test_orphans_are_quarantined_and_visible`,
      `test_every_artefact_appears_in_the_report`) — the same shape as §206's nine. Every
      import test file: **92 green**. `ruff` and the secret scan clean.
- [x] **Rehearsed read-only on the operator's own delivery**: `TG-08-New-Fable-10-09-26`
      previews **13 new** where it previewed 12 new and 1 orphan, and the lone session's row
      names the api_id it will borrow (`6`).

### The two faults a review of §209 found before it was committed

Both live on the same path — a lone session that turns out to be **unreadable**, which is
exactly the population §209 opens the door to. Both were watched fail first.

- [x] **It quarantined its own file.** A rebuilt sidecar is scratch this app wrote. On a bad
      session it was copied to the Quarantine page as though the operator had supplied it,
      sourced from a staging path deleted moments later, for a number whose registrator wrote
      no `.json` at all. Now only the session — theirs — is held.
- [x] **The staging file leaked.** Five paths leave the import between the rebuild and the
      copy into the vault (bad session, bad sidecar, no credentials, duplicate, crash) and
      only the last was cleaned up. A delivery of the 297 that mostly failed to read would
      have left 297 synthesised files under `data/`. The sweep is now **one `finally` on the
      run**, not a line repeated at each exit, and stages into `inbox/rebuilt/<import_id>/`
      so two imports at once cannot sweep each other's.
- [x] **2 new tests**, both red first. §209's file: **9 green**. Import, orphan and
      quarantine files: **77 green**. `ruff check`, `ruff format` and the secret scan clean.
- [x] **Two more existing tests described the world §209 replaces** — five in all now. The
      first suite run found `test_api.py::TestImportFlow::test_import_runs_as_a_task…`, and
      reading around it found `test_p6_…::test_preview_finds_duplicates_orphans_and_unreadables…`
      before its group ran. Neither is an "import test file", which is why the earlier sweep of
      those missed them. Both use a lone **sidecar** as their orphan now, the same fix as
      §209's other two: the halves stopped being symmetrical. `test_api.py` and
      `test_p6_…`: **47 green**.
- [x] **Rehearsed for real, not previewed** — a *copy* of `TG-08-New-Fable-10-09-26` imported
      into a throwaway data directory (the live database untouched, no network). **13 found,
      13 imported, 0 quarantined**, counts reconcile. `584149155064` is on the books
      `unverified` with api_id **6**, country **ve**, the note on the row, and a real sidecar
      in the vault carrying `rebuilt_by_tgsell` and the borrowed `api_hash`. Run the same
      folder a second time — 13 duplicates — and **the staging directory is still empty**,
      which is the leak, on the exit that used to hit every number in a re-import. The
      delivery copy came out byte-for-byte unchanged (**B20**).

`[!]` **The 297 already in quarantine are not reached by this.** §209 repairs a lone session
*at import*. To pick the shelved ones up, point the importer at the original delivery folders
again — the rebuild runs, and the closing step already resolves any open orphan row for that
number. Filed in `docs/TODO.md` as worth one action on screen instead.

## Next, when the work resumes

- [~] **1 · The final full suite is running** over exactly the tree that will commit.
      The run before it came back **1,808 passed, 5 skipped** with a single failure —
      `test_api.py`'s import flow, since fixed — and every other group green, `test_p6`
      included. §207 and §208 are already committed and pushed. When this one is green:
      commit §209, push, open the PR (dev → main, carrying §207, §208, §209).
      The commit message is drafted in the session scratchpad.
- [ ] **2 · `[!]` The scrub's username step.** The first real *Clear all data* ran today and
      files itself as *incomplete* over a step that did nothing wrong:
      `UpdateUsernameRequest(username="")` on an account with **no username** raises
      `UsernameNotModifiedError`. Most registrator stock has no username, so most clears will
      report this. `photos()` two functions above already has the shape — look first, return
      early. Filed in `docs/TODO.md`. **Small.**
- [ ] **3 · `[!]` No sellable stock.** 2,256 accounts: 2,200 set aside, 51 sold, 5 locked 2FA.
      The 09 Sept delivery (`TG-2FA-03-84-07-SEPT-26`, 1,533 pairs) came back **1,484 dead, 42
      unreachable, 0 alive**. Telegram answered, so this is the stock, not the exits.
- [ ] **4 · `[!]` `SESSION.md` has two §201s.** The numbering collided on 2026-09-10 —
      `## 197`…`## 203`, then `## §199`…`## §202`, then `## §204`. Every cross-reference
      written from here is ambiguous until it is settled. Filed in `docs/TODO.md`.
- [ ] **5 · Watch the lanes under a real import** (from §204) — everything in it is still
      proved only against fakes.
- [ ] **6 · From §200:** NewOne's selling path, routing on `high_freeze_risk`, the per-country
      verification delays, `GET /dashboard`.
- [ ] **7 · Still open on screens:** the Dashboard scrolls (the one UI area not chosen today);
      the account drawer's twelve sections want tabs.

## Owed to the operator

`[!]` **TG-Lion's $0.00 balance is not lost money.** The record explains it, in a message that
had never been parsed either: a **$14.20 withdrawal** on 09 Sept (BEP-20, $0.20 fee, VIP1
nine-hour access) and another request submitted today at 13:00 local. TG GET holds **$9.25**
against 63 sold.

`[!]` **The first API key is still to be minted by hand** — *Settings → API keys → New key*,
every scope off for a read-only one. Shown once, stored as a hash. Nothing on the network can
reach it; the loopback guard applies to keys as it does to the browser.

**Last saved** 2026-09-10, with the *final* full suite running. Nothing is committed beyond
`f4ba766`; all of §209 is the working tree — `importing.py`, one new test file, and four
existing tests that described the world it replaces.
