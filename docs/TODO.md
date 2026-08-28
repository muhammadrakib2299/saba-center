# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished.

Status: `[ ]` open · `[~]` in progress · `[x]` done this session · `[!]` blocked on the operator

Last updated: **2026-08-28** (price sync split into a 60s channel poll + hourly bot ask; buyer
books now per connected account; a Prices/Inventory/Buyers/profile-drawer UI pass — see the
closed block below. Earlier the same day: SESSION.md §59 — price parser reads the emoji-prefixed
line, Prices alerts panel dropped, 7-day lookback, modern sidebar; §58 forced the import pipeline on)

> **This file describes the workstation it was written on.** `data/` is git-ignored — correctly,
> it holds live credentials — so the database does **not** travel between machines with the code.
> **Three machines now exist and no two agree**, which is why every number below is stamped with
> the machine it came from:
>
> | Machine | Stock | Schema |
> |---|---|---|
> | **This laptop**, `D:\Projects\TG_Sell_Automation` | **0 accounts, 0 proxies, 0 sellers, 4 buyers** — nothing has ever been imported here | `5f1a2c9d6e40` (head) |
> | Office desktop, after §52 | 8 imported → **5 sellable** (DE 1, ES 2, SY 2), **3 dead** (`auth key is not registered`) | head |
> | The older `SB Pro\TG_Sell_Automations` tree | 31 accounts, 9 alive, 21 dead, 1 sold | as of §47 |
>
> Read the machine name before acting on a number. Most of the 🔴 list below was written against
> the third machine and **does not describe the one you are probably sitting at.**

---

## 🔴 Do this first — the order below was wrong until 2026-08-28

**Re-ordered on evidence, not on alarm.** The two secrets in this project are not equally
dangerous, and this list led with the *less* exploitable one for three sessions. Both claims
below were re-verified against `git log --all` on 2026-08-28, not inherited from the log.

- [!] **Rotate the kookeey master password. This is the live one.** It was committed in
      `3de426f "workable logics"` inside `.env`, and `3de426f` is an **ancestor of both `main`
      and `dev`** — so it is reachable by hash on both branches, and it also sits in the Actions
      log of every push made before `e4609a4`. Anyone with repository access can use it directly
      against kookeey.net.

      `e4609a4` untracked the file; **that does not remove it**. Rotation at kookeey is the only
      act that makes the string worthless. Then update `.env` **by hand on both machines** — the
      file no longer travels with the code.

- [!] **Rotate the vault passphrase too — but it is not the emergency this list claimed.**
      `SESSION.md` carries one in clear text, pushed in `f3e3c49`. What changed is the measured
      blast radius:

      - The repository answers **404 unauthenticated** — it is private, and always has been.
      - **No `.session`, `.db`, `vault/`, `credential.enc` or `.enc` file has ever been added
        in any commit on any branch.** Verified again on 2026-08-28 with
        `git log --all --diff-filter=A --name-only` — the result is empty.

      So the passphrase unlocks a vault that has never left the workstation. Still rotate it;
      it is **not** remotely exploitable, and it should never have outranked the credential
      above.

- [ ] **Then purge history, if it is wanted.** `git filter-repo` over `.env` and the `f3e3c49`
      `SESSION.md` line, then force-push. This is hygiene **after** rotation, never instead of
      it. It rewrites shared history: both machines must re-clone or hard-reset afterwards, or
      the next push from the other machine restores the very commits removed.

- [x] **`.env` with `TGSELL_KOOKEEY_MASTER_PASSWORD` — done, per machine.** Placed on the
      office desktop in §52 and present on this laptop. It is machine-local by design, so this
      item returns as `[!]` on every new clone rather than staying closed forever. Without it
      every kookeey exit reports `auth_failed`, honestly.

---

**The five items below belong to the `SB Pro\TG_Sell_Automations` machine and its 31 accounts.**
They are still open *there*. On this laptop there are **0 accounts**, so none of them is a next
action here — the next action here is *connect a Telegram account and import something*.

- [!] **Re-associate that machine's 31 accounts to their own exits.** All 31 rows still point at
      a single collapsed `legacy` proxy row, which is dead (`last_code=tcp_only`).

      ```
      python -m app.server.cli proxy-refresh <source-folder>            # dry run first
      python -m app.server.cli proxy-refresh <source-folder> --apply
      ```

      Note: since §51's dial-time fix, a plain re-verify resolves the `KOOKEEY_AUTHPWD-…`
      template on its own. `proxy-refresh` is now only for repairing a *wrong association*, not
      for making a template resolve.

- [!] **Connect the seller Telegram account.** Settings → Connected accounts, or `/profile`.
      Nothing asks a buyer anything without it: no price refresh, no run, no reconcile.

- [!] **Refresh buyer prices** for the countries the alive accounts live in. Until then
      readiness reports `blocker=buyer` and nothing turns `ready`. Blocked on the seller account.

- [!] **Reconcile the 21 dead accounts with the registrator.** All 31 came from `durianrcs.com`,
      registered **2026-08-19**; 21 dead within about a week — **68%**. Nothing in the app shows
      this, and `cost_cents` is `NULL` on all of them (**[Q1]**, open since day one), so the loss
      cannot be stated in dollars. See *a dead-stock report*, below.

- [!] **Then, and only then: the first deliberate dry run**, and after it the first live one.
      Safe mode is on and `live_runs_enabled = 0` on all buyers — two independent switches,
      neither of which moves by accident.

---

## ✅ Closed 2026-08-28 — price sync split, per-account buyer books, and a UI pass

Reasoning in ROADMAP ("Since the phases") and DECISIONS (**D32–D37**). Tests: **477 passed,
5 skipped**.

- [x] **Price sync split by source.** Channels are now a 60-second *incremental* poll
      (`sync_price_channels`: only posts newer than the last parsed one, 180s overlap, 120-msg
      page); the bot ask stays hourly (`sync_prices_all`). `SCHEDULER_EVERY_TICKS` 120 → 40 so
      the minute job is actually reached (**D32**, **D33**).
- [x] **Buyer books are per connected account.** New hourly `sync_buyer_books` reads each
      connected account's own balance/id/counts/rank with every buyer it has an observed route
      to; `buyer_balances` gained `account_id` and `seller_account_id` (migrations
      `a4f1c7e9d2b6`, `b5e2a1c8f3d7`). Buyers cards show **Their account** and **Their balance**
      with a **by account** selector (**D35**, **D36**).
- [x] **`seller_health` 15m → 5m**, still only the operator's own durable accounts, never stock
      (**D34**).
- [x] **The channel parser reads TG-Lion's "no-plus" line** `62 | 🇮🇩 | Indonesia | 0.20$` — a
      dial code printed without a `+`.
- [x] **Verify bounds the dial with a timeout** so one hung exit can't stall a whole import; and
      a conversation scan on a **revoked** session now returns terminally instead of retrying
      three times — the symptom side of **[Q17]** below.
- [x] **UI pass.** Prices dropped the **Held**/**Wanted** columns and the *Held only* toggle (the
      grid is the price matrix again); Inventory gained a **Dead** tab (quarantined + banned)
      after Sold; the profile conversation drawer got a readable `.txt` download, a wider panel,
      a jump-to-newest button, a per-chat meta strip and softer bubbles; the connect picker
      auto-recognises and pre-selects the operator's own buyers (**D37**). See
      [`UI-UX.md`](UI-UX.md).

## ✅ Closed 2026-08-28 — the CI race, and what it says about the harness

Recorded in full in SESSION.md §54. `dev` → `main` had merged cleanly; what was red was the
`server` job on GitHub, and it had nothing to do with the merge.

- [x] **The suite raced its own background worker, and only lost on CI.** `lifespan` started the
      durable worker in **every test process**, while the `client` fixture's docstring had always
      claimed the loop was off. Nothing turned it off. Two workers then competed for one lease
      table: when the background loop claimed the import, the test's `_drain()` found nothing
      claimable, returned, and the assertion that followed read a **half-finished import**.

      Seen as `test_selling_a_selection.py::test_a_sale_is_only_finished_when_the_buyer_confirms_payment`
      erroring in setup with `963970000002 did not import`. The proof is in the run's own log:
      `POST /api/v1/imports` answered `202` and no import task ever completed before the assert,
      while the seven scheduled jobs finished between two fixture calls made back to back.

      Fixed by `Settings.worker_enabled` (default **true** — production is untouched), a
      `lifespan` that honours it, and the `data_dir` fixture turning it off. `443 passed,
      5 skipped`.

- [x] **This also closes "two full-suite-only failures … and they may be one cause."** That entry
      guessed the shared cause as *"a task the previous module left leased, a worker loop not
      fully stopped between app fixtures."* That is exactly what this was. Both symptoms sat on
      paths that wait on the worker — the sign-out door and the login-code reader — which is
      precisely where a competing claimant does its damage. **Kept under observation rather than
      declared dead:** neither original symptom was reproduced on demand, so if either returns,
      it is a *second* cause and not this one.

- [x] **Nothing tested the harness's own invariants.** The docstring was wrong for as long as it
      existed and no test could notice. A regression test now asserts `/health` reports
      `worker_running: false` under the suite — verified to fail with the loop turned back on, so
      it is a control and not a comment.

- [x] **23 tracked files were deleted in the working tree** — all of `docs/`, `Reports/` and one
      root `.md`, as unstaged deletions, which broke four doc-drift tests locally while CI stayed
      unaffected. Restored from `HEAD`.

## ✅ Closed 2026-08-27 — the environment this machine came back with

Found by verifying the pull rather than trusting the session log. Five of six were the cost of
moving a project between two machines.

- [x] **`python-socks` was not installed here**, so two tests failed —
      `test_runtime_dependencies_are_actually_importable` and
      `test_a_configured_proxy_with_python_socks_is_allowed`. It is pinned in
      `requirements.txt`; the virtualenv was never updated after the pull. Fixed by installing
      the manifest. **The guard did its job**: Telethon would have dialled direct, and instead
      the app refuses to dial at all.
- [x] **`cryptg` was missing** — every account was doing AES in pure Python through a SOCKS5
      exit. Installed (0.6.0).
- [x] **`python-multipart` was 0.0.32 against a 0.0.20 pin.** Now matches.
- [x] **The built UI was a day older than the source it serves.** `dist/` was built 26 Aug
      20:50; four frontend files changed 27 Aug 12:39, so the served app had no Ready column,
      no conversation-scan section, no import progress, cancel, retry or CSV. Rebuilt.
- [x] **`SESSION.md`'s "Where this stands" block described another machine's database** — 22
      accounts where this one holds 31. Rewritten from this machine's `data/app.db`, read-only.
- [x] **The documentation drift test was blind in one direction.** It asserted
      `listed − real` (documented-but-absent) and never `real − listed`, so it stayed green
      over **17 endpoints that existed and were written down nowhere** — every route of two
      whole features. The table check had always run both ways, which is exactly why
      `DATABASE.md` was the one document that stayed current on its own. Second assertion
      added; `API.md` brought to 90/90 both directions.

## ✅ Closed 2026-08-27 — import repair (Phases 1–4)

Seven defects confirmed against the tree in a Phase 0 audit (`Reports/import_module.md`), then
fixed one gated phase at a time.

- [x] **`verify_after=false` left the health scan spinning forever.** With verification off no
      `verify_account` tasks existed, so `checked` never reached `total` and `done` was never
      true. The operator's choice lived only in a task payload, which dies with its task — so
      the backend could not even *know* verification had been skipped. `ImportRun` now records
      `verify_after` and `check_proxies`, and the screen says **"Verification skipped"**.
- [x] **`ImportRun.error` was read and never written.** A fatal import looked exactly like an
      empty successful one in history. Now: `status` (`running`/`completed`/`failed`), a
      sanitized one-line error, `finished_at`, an audit row — and the exception re-raised so the
      worker's own retry accounting still runs.
- [x] **The post-import proxy check ignored its own payload** and dialled *every* exit in the
      database. It now names exactly the exits that import's accounts use (`check_ids`);
      `check_all` stays as the explicitly-named hourly job.
- [x] **Preview always probed proxies synchronously**, with no way to turn it off, under a
      checkbox that implied there was. `check_proxies` is now a real request field.
- [x] **`Importer.run(progress=…)` existed and nothing passed a callback.** Now a throttled
      writer (≤1 per 0.8 s, always the final frame) puts `status, total, processed, imported,
      duplicate, quarantined, failed, percentage` on the task row, and the screen shows
      *"Importing 14 of 22 · 64%"* instead of a spinner.
- [x] **A browser refresh lost the running import.** `GET /imports/active` returns unfinished
      runs with their live task, matched on the task payload — `result.import_id` is written
      only at the end, so it cannot link a *running* task to its run. The page re-attaches on
      mount. An abandoned run comes back with `task_id: null` rather than invisibly.
- [x] **Two validation gaps**: `note` was unbounded (now ≤500), `limit` accepted negatives
      (now `ge=1, le=200`).

## ✅ Closed 2026-08-27 — conversation classification scan (Phases 5–10)

A new workflow, built as six gated phases. Documented in
[`WORKFLOWS.md §12b`](WORKFLOWS.md#12b-workflow-i--classify-an-accounts-conversations).

- [x] **Foundation** — two tables, two enums, migration `3c7e9f1a5b82`, API contract. **No
      message content is storable**: a test fails if a column named `content`, `body`, `text`
      or `transcript` ever appears on either table.
- [x] **Classification** — `DialogMeta` on the gateway port, the Telethon mapping as a pure
      function, and the six-way rule. Supergroup is decided before broadcast channel, because a
      megagroup answers yes to both.
- [x] **Worker + API** — durable per-account task; a second click is a `409`, not a second
      task; a retry reuses its own `scan_id` and replaces its rows wholesale, so duplicate
      execution cannot duplicate data; failures persist per account and are re-raised.
- [x] **The drawer UI** — status pill, six counts, per-chat rows, "never scanned yet" as a real
      state rather than an error.
- [x] **Import opt-in, off by default** — and gated: a scan is queued only after that account's
      verification comes back `sellable`, so a dead account is never dialled twice.
- [x] **Cancel, retry, CSV** — soft cancellation reusing `DEAD` (a worker mid-item finishes;
      stored rows are never deleted), retry, and downloadable import and conversation reports
      with phones masked and a formula-injection guard.

**Proven live, and the failure mode is the interesting part:** 17 scans queued by an import
opt-in → **10 completed** with real counts, **7 failed** with *"the key is not registered"* on
accounts that had answered `whoami` seconds earlier. Scan rows recorded `failed`; the import
stayed `completed`; no account's availability moved. → **[Q17]** below.

## ✅ Closed 2026-08-27 — three things running it for real found

- [x] **Telethon silently ignores `proxy=` without `python-socks`** — it warns to stderr and
      dials **direct from the operator's IP**. Every "alive" verdict in the first end-to-end run
      was obtained over a direct connection. Through the real exits the honest count was **10
      alive, not 17**. Fixed: the dependency, a `doctor` check, and `_require_proxy_support()`
      which raises rather than allowing a configured exit to be bypassed.
- [x] **Proxy deduplication collapsed per-account passwords.** Identity was
      `(kind, host, port, username)` — the password excluded on the documented assumption that
      one endpoint and one username means one credential. The real stock has **one username and
      22 different passwords**: 22 sidecars became 2 rows and 20 accounts pointed at a
      credential that was not theirs. Identity is now a SHA-256 fingerprint of
      `username\0password`; a rotated credential is a new row, never an overwrite.
- [x] **"Sellable" was not "can actually be sold", and the screen said only the first.** 17
      rows showed as sellable while **0** could be sold. `AccountSummary` now carries `ready`
      and `blocker`, computed server-side, one price index and one capacity pass per page.

---

## 🟠 Next code work

### Opened 2026-08-28 — reconciliation is still balance-only

- [ ] **`reconcile_all` is a placeholder for sale-EVENT reconciliation.** It runs on its 6-hour
      schedule and mirrors each buyer's *balances and counts* (**D24**), but it does not yet
      match a buyer's own per-account confirmations back to individual **offers** — the check
      that catches a sold account we never recorded, or a recorded sale the buyer never
      acknowledged. The deferred-credit path (TG-Lion's `🎉 Congrats +<phone> Add $` finalising a
      pending sale, ROADMAP P5–P6) is the first concrete case that needs it, and the per-account
      books (**D35**) are now the raw material for it.

### Opened 2026-08-28 — the Sell page removal left two things without a UI (SESSION §57)

- [ ] **Run monitoring has no home.** Removing the Sell page retired the streaming per-account
      run console and the only control that called `POST /sell/runs/{id}/stop`. The backend
      still runs and still stops on request; nothing on screen watches or halts a run. A small
      **Runs** panel — on the Dashboard, or an Inventory drawer keyed to the active run — is the
      natural place. Until then a run in flight is invisible and can only be stopped by hand.

- [ ] **The transcript-review gate has no home, and it should land before any live run.** The
      *Needs reading* tab was where a dry run's transcripts are read before `live_runs_enabled`
      is turned on for a buyer — the safety step the whole selling workflow assumes. The offers
      and transcripts are still recorded (`offers`, `transcripts`); the review surface is gone.
      Re-home it (an Inventory or Buyers drawer) **before** anyone enables a buyer's live runs.


### ✅ Closed 2026-08-27 — Profile as an account-management centre (SESSION.md §50)

The whole §49 design, built and verified in a browser. `434 passed / 5 skipped`.

- [x] **The dead-session bug, the four Phase-0 defects.** `DialogPicker` draws the `409` error
      and a **Reconnect** now; *Reconnect* prefills the number; `no_seller` and the onboarding
      seller step point at `/profile`; "connected" is `authorized` in both places, with a
      separate *"all paused"* notice. A password-reveal toggle on the cloud-password step.
- [x] **The port has a seller half.** `SellerSession.whoami/snapshot/dialogs`, a `LoginSession`
      protocol, real adapter + fake, and `services/sellers.py` off raw Telethon. The
      `FakeTelegramClient` monkeypatch is deleted; the dead session is a real test.
- [x] **A 15-minute health sweep** (`seller_health`) — a DEAD session flips to *reconnect*,
      UNREACHABLE never demotes, a flood wait cools down, and a sign-out is never how it is
      fixed. **Multi-account means it**: `sellers_for(role)` for prices and offers.
- [x] **Three-day channel lookback** replaces `CHANNEL_LOOKBACK = 40`.
- [x] **The schema** — `5f1a2c9d6e40`: seven seller columns, `sync_runs`, the nullable
      conversation owner + one-owner CHECK. Verified on a copy of the real DB.
- [x] **The Profile page and the `/profile/:phone` detail route** — card grid, health banner,
      tiles, state-driven actions; Overview · Conversations (paged/searchable/type-filtered) ·
      Bots & channels · Sync history. Every pass writes a `sync_runs` row.
- [x] **`buyer_seller_bindings` doc corrected** — it is not, and need not be, a table.

Still open from that area:

- [ ] **The account-side conversations endpoint is still limit-only.** The seller side got the
      paged/searchable/type-filtered `GET /sellers/{phone}/conversations`;
      `GET /accounts/{phone}/conversations` should get the same `Page[T]` + `q` + `type`.


### Open from 2026-08-28 — the account page (SESSION.md §55)

- [!] **Click one conversation row on the real account.** The live reader
      (`GET /sellers/{phone}/conversations/{id}/messages`) is proven through the fake gateway
      end to end; the Telethon `read()` itself has not yet met real Telegram. It uses the same
      `get_messages` call the price sync makes, but the peer construction from an unmarked id
      plus the stored type (`_peer_for`) is new. One click settles it; a failure there is a
      mapping bug, not a design one.

- [ ] **`serve --reload` orphans its child on Windows.** Uvicorn's reloader runs the server as
      a multiprocessing child; kill the parent and the child keeps the port with the *old*
      code, while `netstat` still names the dead parent. Found serving a schema one migration
      behind. Either drop `--reload` from every launcher and the docs, or make the CLI's
      single-instance check kill a stale child instead of refusing to start.

- [ ] **Rescan once so `member_count` / `unread_count` fill in.** Rows from before
      `7b2e4c9f1a35` carry null in both; the table shows "—" for them until a rescan.

- [ ] **The inventory-side conversations table has the same two new columns and no UI for
      them.** `AccountConversation` is shared; the inventory drawer still draws the old row.

### Opened 2026-08-28 — from reading the UI screenshots (SESSION §58)

- [x] **The price parser marks a clear line unreadable — fixed 2026-08-28 (SESSION §59).** The
      culprit was a leading glyph (`💩IL +972 → $0.20`): not a flag, not a code, and it broke the
      `^ISO` anchor. A leading-junk trim now handles it, pinned by a test.

- [ ] **Attach NewOne's price channel.** NewOne publishes prices in its channel
      ("NewOne Receiver News"), the parser reads the format, but `buyer_channels` is empty so the
      sync never opens it — hence "no prices yet". One operator action fixes it for good: the
      connected account's *Bots & channels* → attach that channel to NewOne. Not auto-attached on
      purpose (which channel is a buyer's price source is a decision, and a fuzzy title match
      mis-prices stock).

- [ ] **Frozen-account detection — still awaiting one real observation.** `banned` is caught;
      Telegram's frozen-but-not-banned state reads as `ALIVE`. The standing decision holds: do not
      guess the Telethon error class until a frozen account is seen, because a wrong guess
      mislabels healthy stock. Kept here so it is not forgotten, not so it is rushed.

- [ ] **A sighted UI polish pass.** Spacing, type scale and section rhythm want a browser. The
      structural scroll/overflow fixes are in (SESSION §58); the fine tuning is a real-browser job
      that could not be done from screenshots.

### Never tracked until now — found 2026-08-28 by reading §51–§53 against the tree

**§51, §52 and §53 all landed after this file's last update, so nothing they left open was ever
written down here.** Three more came from reading the tree itself.

- [ ] **`cryptg` is not in `requirements.txt`, so the §47 fix never travelled.** §47 closed
      *"cryptg was missing"* by installing 0.6.0 into that machine's virtualenv — the manifest
      never learned. This laptop therefore has it missing again, and `tgsell doctor` says so:
      Telethon is doing AES in pure Python for every account, *"slower still through a SOCKS5
      exit."* Pin it. This is the identical shape to the `python-socks` finding, which **was**
      pinned and consequently **did** travel. A fix applied to a venv is not a fix.

- [ ] **Telethon logs `Failed to load SSL library: no library called "ssl" found`** on every
      start here, and `doctor` never mentions it — it reports only the `cryptg` half. Two
      half-signals for one condition; fold the second into the doctor check.

- [ ] **The DEAD *reason* is not persisted (§52).** `verify.done` records the outcome, not the
      detail — so `run.logs` reads `dead` where the gateway actually said *"auth key is not
      registered"*. The distinction is commercial, not cosmetic: a revoked `.session` is **not**
      a dead phone number, and nothing on any screen or in any log lets the operator tell them
      apart. Surface it as a log field and in the account drawer.

- [ ] **Three dead sessions may still be good numbers (§52).** CV 1, FR 1, SY 1 returned
      `auth key is not registered`. Those numbers may still take an OTP on a fresh sign-in;
      re-registering is an operator step outside this app, and a re-import verifies whatever
      arrives. Today they are indistinguishable from genuinely dead stock.

- [ ] **Two orphan halves sit in quarantine (§51)** — `34643850914.session` and
      `34696370814.json`, each waiting for its partner. Working as designed; recorded so it is
      not rediscovered as a bug.

- [ ] **`run.logs` is JSON (§51).** It mirrors `app.jsonl` line for line — right for machines,
      wrong for the person the file exists for. A formatter, not a second pipeline.

### The CI file itself, read 2026-08-28

- [ ] **The dependency audit cannot fail.** `.github/workflows/ci.yml` runs
      `pip install pip-audit && pip-audit --strict || true`. The `|| true` swallows every
      finding, so the step is green whatever it discovers and nobody has ever read its output.
      A security gate that cannot fail is decoration — either let it fail, or make it honestly a
      reporting step that surfaces what it found.

- [ ] **No `concurrency` group, so superseded runs keep going.** Every push on every branch
      starts a full `server` + `web` run and nothing cancels the one it replaced. With rapid
      pushes to `dev` planned, add:

      ```yaml
      concurrency:
        group: ${{ github.workflow }}-${{ github.ref }}
        cancel-in-progress: true
      ```

- [ ] **CI installs no `pytest-timeout` and sets no `timeout-minutes`.** See the item in
      *Smaller* below — the suite runs 5m01s and has wedged for ten minutes once already.

- [ ] **[Q17] The seven "key not registered" scan failures.** The accounts answered `whoami`
      seconds earlier, through the same exit, in the same process. Concurrent use, or key
      revocation between calls? Unexplained, and it is the only unexplained runtime behaviour
      currently in the system. *(2026-08-28: the scan now returns terminally on a revoked session
      instead of retrying three times, so the symptom no longer wastes three dials — but the root
      cause is still open.)*

- [ ] **[Q15] NewOne's channel status words.** Posts quote a price and add `Open`, `Open again`
      or `Risk control active for this country`. The price is read; the status is not — so a
      country NewOne has closed still shows a price, and routing can send stock to a buyer that
      will refuse it.

- [ ] **[Q16] TG-LioN's 7-day spam recovery.** Its channel says an account rejected as spam can
      be recovered from *More → Record buy and sell* within 7 days, after which it is deleted
      for good. Our `rejected` verdict is terminal and tracks no such window — that is
      recoverable money being discarded on a timer nobody is watching.

- [ ] **[Q2] TG-LioN's withdrawal flow past the network choice.** `/withdraw` answers
      `Select the network to pull:` with TRC-20 | TRX and BEP-20 | USDT. What it asks for next
      — address, amount, minimum, confirmation — is not captured, and nothing should be built
      against a guess. One observed payout settles it. **You cannot take money out through the
      app until this is known.**

- [ ] **A dead-stock report.** Group `quarantined` accounts by provider, batch and registration
      date with the verdict Telegram actually gave, and export it. Today the single largest
      number in the project — 21 of 31 dead in a week — appears on no screen. Pair it with
      filling in `cost_cents` (**[Q1]**) so the loss can be stated in dollars.

- [ ] **A machine check on the dashboard.** `tgsell doctor` exists and nothing surfaces it in
      the UI. Widen it — every dependency in `requirements.txt`, whether `dist/` is older than
      `src/`, whether `.env` holds what the code reads, schema against models — and put it on
      the dashboard as a strip that goes amber. Five of the six findings that opened this
      session were exactly this, and the project moves between machines.

- [ ] **Generate the status block instead of writing it.** `tgsell status --markdown`, printing
      the "Where this stands" table straight from the database. That block is hand-written today
      and was wrong for a day — describing another machine's data. A status block that can drift
      is worse than none, because it is trusted.

- [x] **A secret scan before every commit — done 2026-08-28.** `scripts/scan_secrets.py`
      (stdlib only, so it runs with no virtualenv), a `secrets` job in CI that runs first and
      needs no dependencies, and `.githooks/pre-commit` — enable with
      `git config core.hooksPath .githooks`.

      Two rule sets: paths that are never safe to track (`.env`, `.session`, `.db`, `.enc`,
      private keys, `vault/`) and a short list of unambiguous content patterns. `SESSION.md` is
      in scope. It never prints a matched value, only where it is.

      **Verified against the commit it exists for:** `--rev 3de426f` reports the tracked `.env`
      and its populated assignment, and exits 1. The false positives its first run produced —
      prose wrapping a variable *name* in backticks, and `TEST_PASSPHRASE` — are now regression
      tests in `tests/test_secret_scan.py` (32 tests), because a scanner that cries wolf gets
      disabled, and that is worse than none.

      The hook can still be skipped with `--no-verify` and is absent on a fresh clone until the
      config line is run; **CI is the control**, the hook is the convenience.

- [ ] **Price staleness that cannot be missed.** Readiness already knows. Surface it: a banner
      on Dashboard and Prices — *"prices last seen 2 days ago · 9 accounts waiting"* — one
      button to refresh, and a plain reason when it cannot. The routing gap ($0.63 achieved
      against $1.40 published) closes on price freshness, and stale prices are currently silent.

- [ ] **The account drawer shows no offer history.** What an operator wants when an account
      looks wrong is *which buyers have seen this number and what they said*. `offers` and
      `transcripts` are both keyed by phone already.

- [ ] **TG-LioN's HTTP API is real, and D25 still says no.** The bot's `APIKEY` menu carries a
      key, `Change key` and `Documents API` against `www.TG-Lion.net`. The operator's report
      that it does not work stands (**Q4**, **D25**) — but all three price bugs fixed in §28
      were chat-parsing bugs an API would have avoided. Worth one read of those documents
      before the next parser is written.

- [ ] **Channel prices are stamped when read, not when posted.** Defensible — a price stands
      until the buyer posts a new one — but a country last posted in July reads as freshly
      observed. Carrying the post's own date through would be truer.

---

## 🟡 Smaller, and the known-unproven

- [ ] **`FROZEN` account state.** `VerifyOutcome` is `ALIVE / DEAD / BANNED / NEEDS_2FA /
      UNREACHABLE`; Telegram's frozen-but-not-banned state has no representation and currently
      reads as `ALIVE`. Needs one real observation before the error class is guessed at.

- [x] **Align the venv with CI — already aligned on this laptop.** This item recorded local
      Python **3.14.3** against CI's **3.12**; this machine runs **3.12.10**, which is the same
      minor CI uses and what `ruff` targets (`py312`). The 3.14 venv is the other machine's.
      Re-open per machine if a clone lands on a different interpreter — running the suite on a
      version CI never sees is still how a green local run becomes a red pipeline.

- [ ] **The Telethon adapter's `dialogs()` is exercised against stub dialogs only.** Like the
      rest of the adapter it awaits real-Telegram verification — which the 27 Aug run partly
      gave it (10 real scans) and partly did not (**[Q17]**).

- [~] **The two Windows P6 flakes.** §27 added a bounded retry to `vault._replace`, since
      `os.replace` raises `WinError 32` whenever anything holds the target open. **Not confirmed
      fixed:** consecutive clean runs rule one cause out; they are not the same as a clean run
      seen *after* a failure. Leave open.

- [x] **Two full-suite-only failures on 2026-08-27 — cause found 2026-08-28.** Both sat on paths
      that wait on the worker, and the guess recorded here (*"a worker loop not fully stopped
      between app fixtures"*) was right. See *Closed 2026-08-28* above. Left under observation:
      neither was reproducible on demand, so a recurrence means a second cause, not this one.

- [ ] **`pytest-timeout` is still not installed, and CI still has no wall.** This was buried
      inside the entry above and outlived it. The suite takes **5m01s** on CI and a wedge has
      already cost a ten-minute kill once. A wedge should fail in ninety seconds **with a
      traceback**, not hang the runner. `pytest-timeout` in `requirements.txt`, a
      `timeout = 90` in `pytest.ini`, and a `timeout-minutes:` on the CI job.

- [ ] **Probe duplicates too.** Preview skips the exit probe for pairs already in inventory, so
      a folder of known numbers reports nothing about their exits. Arguably it should.

- [ ] **Two orphan `legacy` proxy rows** on the other workstation, 0 accounts attached.
      Harmless; delete when convenient.

---

## 🔵 Open questions — need observation, not code

- [ ] **[Q13] The NewOne mini app.** Automated settlement stays off until its API is observed
      rather than guessed (**D20**).

- [x] **Q6 — the submission format. ANSWERED 2026-08-25 (§24).** Both bots take the **bare
      number as plain text**, then the **login code as a second message**. Observed live: TG GET
      `+963992400915` → *"The code sent to number …"*; TG-Lion `+4915157863848` → `92541` →
      *"Account Received completed … Sell price: 1.3 USD … wait time: 18 hrs"*.

---

## ✅ Earlier, still worth knowing

- [x] **The UI wiring audit** (§31–32) — three controls with a door and no handle, then the same
      defect one layer deeper in the thing built to catch it. Every screen driven in both
      themes; the shared table was crushing columns instead of scrolling; `pin: "right"` was
      declared and did nothing.
- [x] **A real narrow viewport** (§33) — found a bug simulation could not, and the money that
      still disagreed in the two places nobody had looked.
- [x] **Inventory became where a sale starts** (§34), and **the log said nothing had been sold
      while the database disagreed** (§35).
- [x] **The whole-project audit and its 42 defects** (§30). The four that could lose money or an
      account: a confirmation for someone else's number signed our account out · safe mode
      stopped the sign-out but not the hand-over · a "dry run" was not dry · backups were
      plaintext.
- [x] **An automated run had never signed out of anything, and could not have** (§29) —
      settlement accepted only `sold`/`duplicate`, and neither buyer's real receipt classifies
      as either. Every completed sale in this system's history went through the manual path.
- [x] **Nothing compared a document to the thing it describes** (§30, **N26**) —
      `tests/test_docs_match_the_build.py`. It found three undocumented tables on its first run,
      and on 2026-08-27 its own blind spot found seventeen endpoints.
