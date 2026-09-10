# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## Where this stands — 2026-09-10

**§201–§203 are committed** (`d265e5b` and the four before it). **§204, §205 and §206 are
built and green, not committed yet** — two things the operator asked for in one sitting, and
the nine red tests that verifying them turned up:

| § | What | Decision |
|---|------|----------|
| 204 | **Two workflows at the same time.** An import and a selling run now overlap, and so does every other kind of work. The queue runs in **lanes** — one width per kind of work — with a **balancer** on top: free connected accounts, a spread over exits, and a flood wait that halves the lane it was met in | **D74** |
| 205 | **Another project can read this one.** API keys for a program on this machine, scoped by the same permission matrix people are held to, plus `GET /prices/best` — who pays most for each country right now, independent of stock | **D75** |
| 206 | **Nine tests were red before any of this started**, all the same gap in **D69**'s landing — and one real bug behind two of them: `GET /imports` counted a set-aside account as *admitted*, so a wholly refused delivery read *"Imported 11 · Admitted 11 · Refused 11"* | **D69** |

**New endpoints:** `GET /lanes` · `GET /prices/best` · `GET`/`POST /api-keys` ·
`GET /api-keys/scopes` · `DELETE /api-keys/{id}`.
**New settings:** seven lane widths on a **workers** section of Site Settings.
**Migration:** `c4e8a1f60b93` (`api_keys`). Reversible — the audit log names a key by string,
not by id, so history survives a downgrade.
**New screens:** *Settings → Lanes* and *Settings → API keys*.

---

## Done today

- [x] **§204** the batch scheduler becomes seven lanes (`app/server/lanes.py`), and the loop
      waits on `FIRST_COMPLETED` instead of `gather`. **A full lane contributes no kinds to the
      claim**, which is what makes head-of-line blocking structurally absent rather than merely
      unlikely
- [x] **§204** the balancer (`services/balancer.py`): a run is claimed only while a connected
      account is free to take it — *and only while accounts exist*, so a run with none connected
      is refused by name instead of held for ever; dials spread over exits; a flood wait halves
      the lane and widens it back a slot at a time (AIMD)
- [x] **§204** two live bugs that had to go first: `_seller_lock` hung off the running event
      loop and every task gets its own loop, so **it protected nobody**; and the thread pool was
      narrower than the lanes total, which would have made them configured wide and silently
      narrow
- [x] **§204** `GET /lanes` and a Lanes tab — *queued* apart from *later*, done/h, and the
      reason a lane is narrow printed in words
- [x] **§205** API keys: table, service, four routes, a tab. Read-only by default, and
      read-only is what holding no permissions *means*. A key cannot mint a key. The loopback
      guard is untouched — **nothing is exposed to the network**
- [x] **§205** two bugs found in testing: the token parser split on every underscore, and
      `token_urlsafe` emits them (a key worked or not depending on its random bytes); and the
      audit log named the wrong actor for a keyed request, because the contextvar can only be
      set in the ASGI middleware
- [x] **§205** `GET /prices/best`, the routing answer without owning stock
- [x] **New tests: 33 green** across three new files; the docs-match test green after API,
      DATABASE, ARCHITECTURE, WORKFLOWS, env, `.env.example` and README were brought up to date
- [x] **§206** nine pre-existing red tests fixed, every one verified red at `d265e5b` in a
      `git worktree` **before** anything was changed — `test_an_import_finishes_its_unreachable_accounts`,
      `test_p1_verification`, `test_import_active`, `test_sellable_means_it_can_receive_a_code`,
      `test_the_bell_carries_news`. Two now go through `inventory.refuse_account` instead of
      staging the old world by hand, which is how they drifted
- [x] **§206** `admitted` on `GET /imports` excludes the two fates Telegram hands down, and
      only those — an account the *operator* parked was admitted and is still stock. A test
      asserts `admitted + refused == imported`
- [x] **§206** `scripts/run_suite_chunked.py` — the suite in groups of thirty files, one
      process each. A single pytest over all 162 is killed for memory on this machine
- [x] `ruff check` / `ruff format` clean · `tsc --noEmit` clean · `vite build` clean
- [x] Migration `c4e8a1f60b93` rehearsed **up and down on a copy of the real database** —
      294 accounts and 972 sales intact both ways, table and both indexes correct

## Next, when the work resumes

- [ ] **1 · `[!]` Commit and push**, then PR into `main` with §200–§206.
- [ ] **2 · `[!]` Connect a Telegram account.** `seller_accounts` has been empty since
      2026-09-09 16:34 (`seller.deleted`), so a run refuses with `run.no_seller` and the
      hand-sale watcher has no chat to read. **The Lanes panel now says this in words** — the
      sell lane reports *"no connected Telegram account can sell"* rather than looking idle.
- [ ] **3 · `[!]` TG GET is under maintenance.** That is what §203 was found on. Nothing to
      fix; the run stops cleanly and says so until the bot is back.
- [ ] **4 · One real clear, watched.** The Telethon half of `scrub()` has only ever run against
      the fake. Do the first one on a number that is not going to a buyer today.
- [ ] **5 · Watch the lanes under a real import.** Everything in §204 is proved against fake
      handlers and an in-memory Telegram. The numbers worth reading on the first real delivery:
      does the verify lane hold four, does the import lane keep moving beside it, and does
      anything narrow itself (the note on the row says why).
- [ ] **6 · From §200:** NewOne's selling path (`send-code` → `sign-in` → `check-password`),
      routing on `high_freeze_risk`, the per-country verification delays, `GET /dashboard`.
- [ ] **7 · From before:** the Dashboard still scrolls; Inventory and Sales are wider than a
      laptop window.

## Owed to the operator

`[!]` **PR into `main`.** `dev` is ahead by everything since `e61efc0` (PR #19), including
§200–§206.

`[!]` **`data/app.db` is already on `c4e8a1f60b93`.** Building this ran the app against the
real data directory a few times, and `ensure_schema()` migrates on start — so the `api_keys`
table is already there rather than arriving at your next start. Nothing else was touched and
nothing is lost: the migration only creates a table, and the same one was rehearsed up and
down on a **copy** (294 accounts, 972 sales, intact both ways). Worth knowing only because
the schema moved without you starting the app.

`[!]` **The first API key is minted by hand.** *Settings → API keys → New key*, leave every
scope off for a read-only one, and copy it then — it is shown once and stored only as a hash.
The other project sends it as `X-API-Key`. Nothing on the network can reach it: the loopback
guard applies to keys exactly as it does to the browser.

**Last saved** 2026-09-10, with the full suite running.
