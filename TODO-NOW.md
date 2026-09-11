# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-11

**Everything is on `main`, and `main` is the only branch.** PR #24 (§207–§211) was merged on
the 10th; the operator pulled it here on the 11th and asked for the pulled code to be verified
end to end, anything wrong fixed, and `dev` deleted. That is §212, and it is done:

* **The full suite completed over the pulled tree** — the check §210 and §211 were owed.
  `run_suite_chunked.py`: **1,856 passed, 5 skipped, all six groups green**,
  including the twenty-four files whose two batches were killed for memory on the 10th. Plus
  **3 new** this session, run on their own. **1,859 tests across 168 files.**
* `ruff check`, `ruff format --check`, `scan_secrets.py --tracked` clean; `npm run build`
  (`tsc -b && vite build`) clean. Alembic: **55 revisions, one head `b7c5e91a04d2`**,
  no forked `down_revision`.
* **PR #24's code was read line by line** — `reconciliation`, `settlement`, `selling`,
  `worker`, `verification`, `importing`, `manual_sales`, `sellers`, `hand_sale_watch`,
  `inventory`, both migrations, and the six web files. **No functional fault found.** What was
  checked and held: `EventKind` is a `StrEnum`, so the reopen query's `str(kind)` filter
  matches the stored value; `PRAGMA foreign_keys=ON`, so folding a stray reconstructed offer
  cascades its transcript; `Importer()` is built per task, so the borrowed credentials are per
  delivery; `data/inbox` is created at startup and scanned by nothing; `recover_stale_leases`
  runs once, at startup, before the worker; `claim_one` leaves tasks with no `account_id`
  alone; a run's `settle` renews the hold and never releases it.
* **Fixed:** the scrub's username step (`[!]` item 2 below — done); `SESSION.md`'s two §201s
  (item 4 — done, the second series is **§203a–§203d**); **§210 had no entry in `SESSION.md`**
  at all — the session that built it committed the code and this checkpoint and never
  appended the record — written now, from the commit and this file; **D77** records §210's
  rebooking rule, which had no decision; stale test counts in `README.md` and
  `docs/TECHNOLOGY.md`; `docs/DECISIONS.md`'s head line said 41 migrations.
* **`dev` is deleted**, locally and on `origin`. It was level with `main` (`git diff main dev`
  empty). From here, commit to `main`.

**Live data on this machine, read read-only from `data/app.db` on 2026-09-11 (app not
running):** 388 accounts — **2 sellable**, 50 sold, 2 unverified, 334 quarantined. **976 sales /
$596.22**, 974 verified, 2 refused; TG-LioN 473 / $329.65, TG GET 358 / $266.22, BOT - STAR 145
/ $0.35; `app` 5, `buyer_history` 971. **No sale without a sentence, no sold account without
its offer** — §210's migrations ran. One connected account (`+880 1611 345818`, default).
Quarantine: 394 `dead_session`, 2 `bad_sidecar`, **0 `orphan_session`**. 398 exits, 9 imports.
Queue: 2,295 done, 5 dead, 1 pending, **2 leased and 1 account lease left standing** — the
power-cut shape §211 guards; both are given back at the next startup.

`[!]` **The app is not running.** Start it to pick up §211 and the scrub fix; then *Sales →
Reconcile* runs §210's rebooking (it needs a process that carries the fix).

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

## §209 — a session with no sidecar is rebuilt and asked · **committed and pushed** `63ab3d2`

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

## §210 — the hand sale nobody could see, and the buyer that actually had it · **committed and pushed** `5c2225a`

**Found by the operator**, 2026-09-10, on `/inventory?availability=sold` and `/sales`.
`+584244951134` was sold by hand into **TG-LioN**, and in the drawer the operator picked
**NewOne** by mistake. Confirmed against a snapshot of the live database:

* sale **943** — buyer NewOne, $1.20 (NewOne's own VE rate), quote 120, still pending;
* offer **1292** — `source=manual`, **`seller_account_id` NULL**;
* offer **1294** — `source=buyer_history`, buyer **TG-LioN**, quote **90**, **no sale on it**;
* TG-LioN's chat holds all three messages (out `+58…`, `Send Code`, the receipt at 06:42:36).

Four faults, all on the hand-sale path:

- [x] **1 · A hand sale names no account.** `manual_sales.record` never set
      `offer.seller_account_id`, and `/sales` follows the connected account, where
      `earned_here` excludes exactly that. That is why the number is on no page the operator
      can reach. Now `sellers.connected_account` — one rule, and `hand_sale_watch._seller`
      delegates to it, so the watch and the books cannot disagree about whose Telegram it was.
      Stamped on the reservation at `start`, filled at `record` only if still blank.
- [x] **2 · The books cannot be corrected.** Every lookup in `reconciliation._apply` is scoped
      to the buyer *our row* names, so TG-LioN's own receipt could not reach a sale filed under
      NewOne — it wrote a second offer instead. `_mistaken_hand_sale` + `_rebook` now move the
      sale, its offer and the quote onto the buyer whose own message proves it, folding the
      offer this bug wrote. Six conditions, all required; the price the operator typed is left
      for the credit to settle (**B19**), and every move is `sale.buyer_corrected` in the audit.
- [x] **3 · A run sale records no sentence.** `settlement` wrote `raw_price_line=None` while
      the buyer's receipt sat in the transcript, so *Buyer said* read **nothing recorded**.
      Now `_what_the_buyer_said` reads that transcript; the RECEIVED branch fills a blank sale
      too, and the **credit replaces the receipt** — the column asks what the buyer's word *is*.
- [x] **4 · `sold_offer_id` is never set by a hand sale**, though settlement and
      reconciliation both set it. `inventory.record_manual_sale_state` sets it.

Plus the screens, as the operator asked today, **all four done and checked in the running app**:
the **Note** column off the Sold tab, the order **Verified · Sold · Window · Buyer said**,
*pending* → **waiting** (on Sales too — the tile, the slice control and the toasts; the API's
`status=pending` is a contract and is untouched), and *Buyer said* reading **account received**
and then the credit. A new test reads the column order out of `InventoryPage.tsx` so it cannot
drift back.

### Reaching the rows already written

A message is applied once — `reconciled_at` — and TG-LioN's receipt was applied six hours
before the fix existed. So `reopen_mistaken_hand_sales` unapplies exactly the messages that
name a number whose hand sale is filed under a buyer with no record of it, and the ordinary
pass applies them again through the one implementation. Two migrations fill what the record
already held: `a3f6d20b8c41` (the sentence, from the offer's own transcript) and
`b7c5e91a04d2` (`sold_offer_id`, from the sale).

### The second one — `+447368218319`

**The fix found a mistake the operator has not seen yet.** Same shape, four hours later: the
drawer opened at 10:43:37, the login code was read at 10:43:46, **TG-LioN's receipt landed at
10:43:57**, and at 10:44:46 the sale was recorded to **TG GET** — which has never mentioned the
number in its own chat. (Run 22's own offer to TG-LioN, 1297, was **aborted before contact** on
a proxy failure, so it is not that run's hand-over; it stays on the books as the failed attempt
it was.) The rebooking moves it to TG-LioN with the rest.

### Rehearsed on a snapshot of the live database

**949 sales, $574.12, 942 verified, 2 refused, 0 adjustments — every one unchanged.** What
moved: NewOne −1 sale (−$1.20), TG GET −1 (−$0.40), **TG-LioN +2 (+$1.60)**. Offers 1299 → 1298
(offer 1294 folded). Sales with no sentence 6 → 0. Sold accounts naming no offer 1 → 0. A
second pass rebooked nothing, so it settles. Both numbers land on `/sales` under *Md. Rakib*.

`[!]` **The migrations have already run on the live database** — the app was restarted at
17:14 local and `schema.upgraded revision=b7c5e91a04d2` is in `run.logs`. Live now: the three
run sales read *account received* instead of *nothing recorded*, and no sold account is missing
its offer. **The rebooking has not run**: it needs a reconcile pass. The running process also
predates the last two guards in `_mistaken_hand_sale`, so **restart the app first, then press
*Sales → Reconcile***.

## §211 — the run that dialled a number somebody else was already on · **committed and pushed** `ed65884`

**Found by the operator**, 2026-09-10, from *Inventory → sellable*. One row in the run console:
`58424…984`, **Done**, **Failed**, *"could not connect through its exit: database is locked"*,
timeline one line long. Nothing sent, nothing spent — **and the exit was fine.**

`run.logs` has the minute: a `read_login_code` on that number ran 11:43:02 → 11:45:09, and at
11:44:00 run 24 opened the account's **own** Telethon client on the same `.session` file. SQLite
answers the second connection *"database is locked"*. (Bare, with no `(sqlite3.OperationalError)`
prefix and no SQL — which is how you know it is Telethon's session store and not our database.)

The operator had a hand sale open on the number, asked for its code, got none, closed the sale —
which puts the account back to `sellable` — and started a run. The code read was already leased,
and `_abandon_code_reads` leaves a leased one to finish because nothing can interrupt a task
mid-dial.

**Two guards should have caught it and neither could.** The **account lease** is what every
dialler takes before it connects; a run never took it, and neither did settlement. And
**`claim_one`** — whose docstring says it skips a task "whose account is already leased" — read
*task* leases, so it could not see a `sell_run`, which names no account because it is a batch.
`verify_lease_seconds` already spells out the stake: two clients on one `.session` can **corrupt
it**, which loses the account. A lock was the lucky outcome.

- [x] **`selling.hold_for_the_offer`** — the run holds each number for its turn, under `run 24`.
      A number somebody else is on is an ordinary pre-flight stop: **Skipped**, naming the job to
      wait for, nothing sent, still sellable, and **B6** has not spent it. Live offers only.
- [x] **Given back** beside `safety.relock`, and again in the run's outer `finally`.
- [x] **`settlement.settle` holds it too**, *before* the sale is written — a busy number refuses
      cleanly (`settlement.account_in_use`) instead of leaving a sale on the books with no
      sign-out. A run passes its own owner, which renews rather than fights.
- [x] **`claim_one` reads the account lease as well**, so a task for a number a run is on simply
      waits — still due, no attempt burned — instead of failing three times into a dead task.
      Tasks with no `account_id` are untouched, so `watch_hand_sale` still polls (**D74**).
- [x] **Startup gives every held number back** — `recover_stale_leases` now clears account leases
      whatever their expiry. **This one is for this machine:** the hold is released in a
      `finally`, so only a power cut leaves one, and a stale one would keep that number off the
      queue and out of a run for up to twenty-two minutes with no way to see why.
- [x] **The message stops blaming the exit** for a lock on the session file.
- [x] **16 new tests** in `test_a_run_holds_the_number_it_is_dialling.py`, including the
      operator's own case end to end. Three existing `settle` spies updated for the new keyword.
- [x] Written up as **§211** in `SESSION.md` and **D76** in `docs/DECISIONS.md`.

`[!]` **Nothing here needs a migration and nothing touches the running database.** It takes
effect on the next app restart. Until then a run can still collide — so if a hand sale's code
read is in flight, wait for it before starting a run.

## §213 — the hand-sale drawer said everything twice · **in the tree, not yet seen**

**Asked**, 2026-09-11, from Inventory → *Sell by hand*: *"in that drawer have lots of duplicate,
like button same button multiple button"*, organise it, and think about what it should be
showing the operator at all.

- [x] **17 button elements → 9**, and about twelve controls on opening → **five**. The four
      duplicates were: the login code read (four buttons, four names, one call → one button,
      verb always *read*); *Sign the other devices out* (three identical *Try again* buttons in
      three branches of the possession note → one note, one action); the two fate grids (the
      same twenty lines of markup under two headings → one `FateGrid`); and the footer's *Close*,
      which was the header's ✕ again (→ gone; the space says **why the primary is grey**, which
      four disabling conditions never had).
- [x] **One fact, one place.** *No cloud password stored* was on screen **three** times — a
      preview warning, the readiness panel's **2FA** row, and step 2's own panel — in three
      wordings. *Never verified* twice. A preview warning is dropped where the drawer already
      carries the fact nearer the control that fixes it.
- [x] **The number and the code come first.** The buyer is a one-line strip (it locks to the
      reservation a second after opening, so a form field with a two-line hint was prime space
      spent on a control that cannot be used) and it carries the **verification window**, which
      step 3 had been drawing as a `Field` with no input in it. *Didn't sell?* is folded shut —
      the same five fates are on the row's `…` menu and over a ticked selection. Roughly
      **400px** back above the fold.
- [x] **Two faults found while reading it.** *"Sent 2m ago — watching TG-Lion for the code
      request"* was read off `stage_at`, which is stamped when the reservation **opens** as well
      as when the number is copied — so it appeared over a number nobody had touched and a watch
      nothing had started. It waits for the copy now. And **no step was ever lit when it
      mattered**: each card judged itself, step 1 was never `active`, and the buyer asking — the
      one moment to act on — moved nothing, because `otpRequested` is the watcher's answer while
      the reader is still `idle`. One `step` for all three.
- [x] `tsc --noEmit` clean · `npm run build` clean. **One file**
      (`app/web/src/features/inventory/ManualSell.tsx`), no server code, no API, no schema, no
      behaviour on the wire. `SESSION.md` §213 and `docs/UI-UX.md` written.
- [ ] `[!]` **Not seen on screen.** The app is not running, so this is verified by the compiler
      and by reading only. **Run one hand sale through it** — open the drawer on a sellable
      number, watch the step highlight move when the buyer asks, read a code, record it.

## §214 — *Registered* and *imported* are two columns · **in the tree, not yet seen**

**Asked**, 2026-09-11, from Inventory → sellable: split the joined first column; keep
**Registered** leading; put **Imported** after *Worth* and before *Note*; and say on the row
whether the account was **adopted** or **registered**.

- [x] **The column is split.** `dates` (*Registered & imported*, 150px, two stamps stacked,
      sorted on the import while its heading led with the registration) is now `registered`
      (146px, first) and `imported` (132px, after *Worth*, before *Note*). On the **Sold** tab
      *Imported* rides in the slot *Worth* vacates, so the reading order is the same on both:
      the number, then the sale. The old `dates` key is left behind in whatever the View menu
      saved against it — both new keys are unknown to that store, so both default to shown.
- [x] **The `reg`/`imp` prefixes are gone.** They existed to tell two stamps apart inside one
      cell; with a heading over each column they were the same word twice on every row.
      Both, and the `#N`, are still on the hover.
- [x] **The row says how the number became an account.** `reg_outcome` has been on the account
      *drawer* since P1 and on no list — the wrong way round for a fact about stock, which is
      chosen from a table. It is on `AccountSummary` now and drawn as a small stamp under the
      registration date: **adopted** (info) · **registered** (neutral) · **2fa** /
      **2fa_workable** (warn) · nothing at all when the delivery never said.
- [x] **It is a real distinction, not a label.** On this installation: 100 adopted, 57
      registered, 67 `2fa`, 1 `2fa_workable`, and `reg_outcome` is set on **exactly** the rows
      that carry a `register_time`. Ten of the adopted last verified as *shared* against two of
      the registered, and the books say buyers pay for the difference — **58 adopted sales
      averaged $0.73 against 17 registered at $0.47**.
- [x] **`register_time` is a sortable key** (`SORTABLE`), because the list is server-paged and
      a browser sort reorders the fifty rows the server already chose. NULL sorts smallest, so
      `-register_time` puts the 2,054 rows with no registration date last.
- [x] **The CSV carries the outcome too**, beside `registered_at`. A column the table shows and
      the export drops is a spreadsheet that cannot answer what the screen just taught the
      operator to ask.
- [x] **One fault found while doing it, by the tests.** `reg_outcome` moving up to
      `AccountSummary` made `AccountDetail(**base.model_dump(), reg_outcome=…)` the same
      keyword twice — **every account drawer 500s**. The identical note was already in that
      call about `notes`; it now names both. Caught by `test_api.py::TestInventory` and the
      three drawer tests, not by reading.
- [x] **7 new tests** (`test_registered_and_imported_are_two_facts.py`), **6 verified red
      first** — the seventh is the control that says the two dates genuinely disagree. One
      existing test relaxed: `test_the_note_column_is_off_the_sold_tab` pinned the other tabs'
      column list letter for letter, so it failed for a column *arriving*; it asserts membership
      now.
- [x] `ruff check` · `ruff format --check` · `tsc -b --force` · `npm run build` all clean.
- [ ] `[!]` **Not seen on screen.** The interface is built, but the **running server is the old
      Python** — it was started before this change, and `reg_outcome` will be absent from the
      API until it is restarted. **Close the run.cmd window and click it again**, then Inventory
      → sellable.


### Found while reviewing the page end to end — four faults, all fixed

The operator asked for the whole screen to be re-read after the split: tables, spacing, the
search box, the filter bar, paging, the drawers. These are the things that were actually
wrong, as opposed to matters of taste.

1. **The holder's name was searchable nowhere.** §185 took it off the row on the promise —
   written into the column's own comment — that *"`?q=` looks at it server-side"*. It did
   not: `_apply` matched `phone` and `username` only. Those are the wrong two fields for this
   stock — **158 accounts carry a first or last name, 13 carry a username** — so the fact
   the operator was told to search for was the one the search could not see, and it is on no
   column either. `first_name`/`last_name` join the clause (`ilike`, because a name is typed
   as it is remembered); the placeholder now reads **Number, name or username**.
   **6 new tests, 4 verified red first.**
2. **Every keystroke in the search box was a full server query.** No debounce anywhere: typing
   a twelve-digit number fired twelve requests, each a `LIKE '%…%'` over all 2,292 accounts
   (leading wildcard — no index can help), a `COUNT` of the same, a readiness pass and a sales
   join; eleven were thrown away before they landed, and each one also cleared the row
   selection. The box now keeps up with the typing and the **request waits 220ms for a pause**.
   Clearing is never delayed. In `components/table.tsx`, and only for tables whose parent
   handles the search — a search the browser answers stays instant.
3. **A page number past the end was a dead end.** `page` is in the URL, `pages` comes from the
   answer, and they part company whenever the answer shrinks: stock sells, a fate is applied,
   a poll returns fewer, a yesterday's link is opened. The table then went empty and *every*
   part of the screen misreported it — the empty state blamed the filters and offered to clear
   them, `PageRange` read `101–20 of 20 accounts`, and **the stepper was gone**, because it
   draws nothing at one page. There was no control left to get back with. It now walks back to
   the last page that exists.
4. **A sort was being counted as a filter.** `hasFilters` excluded `page`/`sort`/`size` but not
   `col.sort` (the browser-side sorts — *Worth*, *Ready*) or `run` (the console open over the
   table). Either one present on a tab that is legitimately empty turned *"No accounts yet"*
   into *"No accounts match these filters · Try clearing a filter"*, with a button that throws
   away the whole view and changes nothing about why the table is empty.

**And one stale comment, which is a fault in a file this heavily annotated.** The block above
`readyRows` was headed *"what the page ticks"* and said the ready rows *"are ticked on
arrival"* — eight lines above the note recording that the operator had exactly that taken out
on 2026-09-07. The file told a reader the opposite of what it does, about the one behaviour
the operator had reversed by name.

### What the split costs, measured

The table's scroll threshold goes from **1,290px to 1,400px** (+110). Widths are floors, not
caps — `border-collapse` with no `table-fixed` — so nothing clips; the table simply starts
scrolling sideways sooner, which is the trade §208 settled in favour of scrolling over
dropping columns. *Registered* is 138px and *Imported* 122px, down from the 146/132 first
drafted, which is 18px of that cost handed back.

## §215 — the run that stood live for nineteen hours · **in the tree, not yet seen**

**Asked**, mid-session: *"/runs from yesterday started 19h ago running maybe it stuck hangable
fix this also"*.

- [x] **It was stuck, and the row was the only thing left.** `sell_runs` **25**, state
      `stopping`, `stop_reason` `stop_requested`, `ended_at` NULL, started 12:47:44 on the
      10th. Its four offers had all finished — three `sold`, one `unknown` — the last settling
      at **12:49:59**, and all four accounts are long resolved (three sold, one set aside
      `dead`). **No task pending or leased, no account lease held.** Nothing was hanging: the
      work was done and the bookkeeping was not.
- [x] **Why it could never end.** A run's ending is written by the run's **own task**, after
      its loop. A process that dies mid-run never reaches it — a power cut here, or the window
      closed — so the row keeps its live state for ever. §211 recovered the leases and §212 the
      half-finished settlements; the run row had no owner at all.
- [x] **It was not cosmetic.** The board and the console poll a live run every 1.5s, Inventory
      badges a pulsing *Live runs · 1*, and **`sellers.delete` refuses to remove the connected
      Telegram account** while one stands. Neither escape works: *Stop* asks a process that is
      gone, and `request_stop` on a run already `stopping` sets it to `stopping` again.
- [x] **Fixed as a third startup recovery**, `selling.recover_abandoned_runs()`, beside
      `worker.recover_stale_leases()` and `settlement.recover()` in `main.py`. Safe there for
      the same reason those are: one app, one data directory, one port.
- [x] **Closed honestly, which is the half with the detail in it.** The counters are
      recomputed from the offers — run 25's row reads **0 sold / 4 unknown over three settled
      sales**, because the final tally is the closing block's job — and `ended_at` is the
      newest offer, **not** `utcnow()`, which would draw a nineteen-hour run on the board.
      `stop_reason` becomes **`interrupted`**; the audit keeps `run.stop_requested` and gains
      `run.interrupted`. `STOP_REASON_WORDS` gains *"stopped — the app closed while it was
      running"*.
- [x] **One list, not four.** `{queued, running, paused, stopping}` was written out in the runs
      route, in `sellers.delete` and in the web. It is `selling.LIVE_RUN_STATES` now.
- [x] **One trap, hit and fixed.** `main.py` already imports a `selling` — the *router*. The
      service under the same name shadowed it and **the whole app failed to build**. Aliased.
- [x] **8 new tests, 7 verified red first** — the close, the reason, the recomputed counters,
      the honest `ended_at`, a completed run left alone, a second pass finding nothing, and the
      connected account being deletable again. **D78** records the decision.
- [ ] `[!]` **Nothing to do by hand.** Run 25 closes itself the next time the app starts and
      the board will read *stopped — the app closed while it was running*, ended 12:49 on the
      10th, **3 sold** rather than 0. Worth one look to confirm.

## Next, when the work resumes

- [x] **1 · §209 is on `main`** — PR #24 merged 2026-09-10; the full suite over it came back
      green on 2026-09-11 (above).
- [x] **2 · The scrub's username step** — done 2026-09-11. The adapter looks first
      (`get_me().username`) and returns early when there is nothing to clear, and treats
      `UsernameNotModifiedError` as the account already being where the step leaves it.
      `test_a_clear_with_no_username_is_not_a_failure.py` drives the real adapter's `scrub`
      with a stub client.
- [ ] **3 · `[!]` No sellable stock.** 2 sellable of 388 here. The 09 Sept delivery
      (`TG-2FA-03-84-07-SEPT-26`, 1,533 pairs) came back **1,484 dead, 42 unreachable, 0
      alive**. Telegram answered, so this is the stock, not the exits.
- [x] **4 · `SESSION.md` has two §201s** — settled 2026-09-11: the second series is
      **§203a–§203d**, nothing after it moved, and a note above `## §203a` says which is which.
- [ ] **5 · Watch the lanes under a real import** (from §204) — everything in it is still
      proved only against fakes.
- [ ] **6 · From 200 (2026-09-09, the BOT - STAR price list):** NewOne's selling path, routing
      on `high_freeze_risk`, the per-country verification delays, `GET /dashboard`.
- [ ] **7 · Still open on screens:** the Dashboard scrolls (the one UI area not chosen on the
      10th); the account drawer's twelve sections want tabs.

## Owed to the operator

`[!]` **TG-Lion's $0.00 balance is not lost money.** The record explains it, in a message that
had never been parsed either: a **$14.20 withdrawal** on 09 Sept (BEP-20, $0.20 fee, VIP1
nine-hour access) and another request submitted today at 13:00 local. TG GET holds **$9.25**
against 63 sold.

`[!]` **The first API key is still to be minted by hand** — *Settings → API keys → New key*,
every scope off for a read-only one. Shown once, stored as a hash. Nothing on the network can
reach it; the loopback guard applies to keys as it does to the browser.

**Last saved** 2026-09-11. §212 is committed on `main` and pushed; `dev` is gone. §213 is
committed (`7f616be`). §214 and §215 are in the tree.

The app **is running** on :8765 — the operator started it at 12:57 local, and run.cmd's own
preflight rebuilt the interface on the way up because `dist` predated §213. That build is
**older than §214**: the bundle has been rebuilt since, but the *server* is still the Python
that started, so `reg_outcome` is absent from the API until it is restarted. **Close the
run.cmd window and click it again.** Then: Inventory → sellable for §214, *Sell by hand* on a
sellable number for §213, and *Sales → Reconcile* for §210's rebooking.
