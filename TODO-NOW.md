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

**This session built §207 (money) and §208 (UI). Both are done and green; neither is
committed yet.**

---

## §207 — the sale the buyer answered and the books never heard · **done, uncommitted**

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

## §208 — the UI, as the operator chose it · **done, uncommitted**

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

## §209 — a session with no sidecar is rebuilt and asked · `[~]` **tests red, code not written**

**Asked for**, 2026-09-10, from the Imports page: import #11 admitted 12 and shelved one —
`58414…064`, *broken · sidecar missing*. *"when improt aCCOUNTS if found if have sidecar
misising issues, then our systam fix the issues and verfiy again then import the accounts if
there have no others issue"*.

**Worth more than one account: 297 numbers are sitting in `orphan_session` quarantine** on this
machine — a good 28 KB Telethon session each, shelved for want of a registrator JSON.

- [x] **7 tests written and watched fail** (`test_a_session_with_no_sidecar_is_rebuilt_and_asked.py`);
      the seventh, which asserts today's behaviour where nothing can be learned, passes.
- [ ] **The code.** In `importing.py`, before the `ORPHAN_SESSION` quarantine
      (`~line 1146`): rebuild the sidecar rather than shelve it.
  - phone from the filename, country from E.164 (**B4** — the only trustworthy source);
  - `api_id`/`api_hash` **borrowed from the delivery's own readable sidecars**, commonest
    pair wins. Measured across all ten folders here: api_id `6` (Telegram Desktop) is ~90% of
    every one. **Nothing invented** — a delivery with no sidecar to learn from keeps today's
    quarantine, because a credential we made up produces a row no run can ever dial;
  - written to a temp file so `store_pair` copies a real sidecar into the vault, marked
    `rebuilt_by_tgsell: true` so the account page cannot mistake it for the registrator's;
  - a note on the account saying so;
  - then the ordinary path — verify, and **Telegram decides** (**D41**, **D69**).
  - `preview()` must stop saying *"would wait in quarantine for it"*, which will be untrue.
- [ ] **Knowingly lost: the cloud password.** A rebuilt sidecar has no `twoFA`. Verification
      already corrects `twofa_present` from Telegram's own answer
      (`verification.py:397`), so the *flag* self-heals; the password does not, so such an
      account parks as `locked_2fa` and D59's seven-day reset is the way out.

## Next, when the work resumes

- [~] **1 · The full suite is running** (`run_suite_chunked.py`) over §207 and §208. When it is
      green: commit those two, then build §209 above, then the suite again, then push and PR.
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

**Last saved** 2026-09-10, with the full suite running over §207 and §208.
