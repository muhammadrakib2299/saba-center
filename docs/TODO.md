# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished. **Closed work is not kept here**: the
dated entries in `SESSION.md` are the record of what was done and why.

Status: `[ ]` open · `[~]` in progress · `[!]` blocked on the operator

Last updated: **2026-08-31** (SESSION.md §68–§71 — the import path audited end to end: five
bugs fixed, and inventory now admits only accounts Telegram accepts (**D41**); then the
inventory table itself, where the tab badges disagreed with the tabs; then the hand-sale
panel, which now says what the row already knew before the number reaches a buyer. Earlier
that day, §67 — a connected account can be deleted from its card
with everything recorded through it; every conversation exports as a workbook, CSV or JSON with
the rest of the dialog read; the drawer downloads ninety days of a chat, live; and the
conversations table holds the latest scan only — the 388 was four scans of 97).

> **This file describes the workstation it was written on.** `data/` is git-ignored — correctly,
> it holds live credentials — so the database does **not** travel between machines with the code.
> Read the machine name before acting on a number.
>
> | Machine | Stock, read from `data/app.db` | Schema |
> |---|---|---|
> | **The laptop**, `D:\Projects\TG_Sell_Automation` (`DESKTOP-IPQ2GLC`) | **50 accounts** — 4 sellable, 1 held, 7 sold (all by hand, 28–29 Aug), 7 unverified, 31 dead · 2 seller accounts connected · both price channels attached · **6,389 buyer messages and 633 channel posts on record** | `d9a4c2e7b1f3` — `e2f7a9c14d58` (head) applies at the next restart (§67) |
> | **Office desktop** (this one), `D:\projects\SB Pro\TG_Sell_Automations` (`DESKTOP-1USL5GS`) | reset to **0 accounts** again on 2026-08-31 (§71) — no accounts, no sales, no exits, no seller connected. Backup at `..\TGSell_data_backup_20260831_161530`; source pairs at `..\Sellable-7` | `e2f7a9c14d58` — at head |
> | The older `SB Pro\TG_Sell_Automations` tree | 31 accounts, 9 alive, 21 dead, 1 sold — as of §47; retired | — |

---

## 🔴 Now — security, then this machine's stock

- [!] **Purge the two leaked secrets from git history, now that rotation is done.** The kookeey
      security identity was rotated at kookeey.net on 2026-08-29 (both halves; the pass that sat
      in `3de426f`'s `.env` and in every CI log before `e4609a4` is now worthless), and the new
      values are in `.env` on this laptop, verified by dialling all exits. What remains is hygiene:
      `git filter-repo` over `.env` and the `f3e3c49` `SESSION.md` line, then force-push — and
      **every machine re-clones or hard-resets afterwards**, or the next push restores the very
      commits removed. Procedure: [`kookeey/SECURITY.md`](kookeey/SECURITY.md#purging-history).

- [!] **Rotate the vault passphrase** — the one in `SESSION.md` at `f3e3c49`. Not remotely
      exploitable (no `.session`, `.db`, `vault/` or `.enc` file has ever been committed on any
      branch — re-verified 2026-08-28 with `git log --all --diff-filter=A --name-only`), but it
      should never have been written down. Rotate, then purge together with the item above.

- [ ] **A rotation should be one edit, not an inventory-wide repair.** The security identity
      rotated again by 2026-08-31 and every exit on the desktop went `auth_failed` at once — the
      second total outage from the same cause. `SECURITY.md` says the security pass "is
      substituted at runtime and is never written back", but `importing._upsert_proxy` resolves
      both halves *before* storing and `proxies.get_or_create` encrypts the **resolved** password
      into `proxies.password_enc`; the dial path (`proxies._as_value`) then reads it back
      verbatim. So `.env` alone fixes nothing for accounts already imported, and recovery needs
      `tgsell proxy-refresh <folder> --apply` — which is **CLI-only, with no UI at all**. Store
      the sidecar's *template* and resolve in `_as_value` at dial time, and the documented
      behaviour becomes the real one. Details:
      [`kookeey/SECURITY.md`](kookeey/SECURITY.md#editing-env-is-not-enough).

- [ ] **The current kookeey name and pass are two different strings** (the 08-29 pair, where one
      half revealed the other, is dead). `D:\Projects\Kookey\kookey.txt` still carries an old
      identity; update it by hand or stop trusting it. Every rotation still means editing `.env`
      on **both** machines.

> **The machine state below was reset on 2026-09-01** (SESSION §94, OPERATIONS §5). Items that
> were counts of rows on this laptop — seven unconfirmed sales, 31 dead accounts, five dead proxy
> rows, four stale `+972` price alerts — went with the database and are struck from this list.
> What survives is the *gap each one exposed*, which a fresh import will meet again.

- [ ] **Nothing reads a buyer's confirmation back into `sales`.** Six hand-sales settled on
      2026-08-31 and exactly **one** was ever marked verified by anything other than the operator
      clicking it. TG GET credits within the hour and TG-Lion within 18, and both say so in
      writing — the lines arrive in the buyer record and stop there. Until reconciliation reads
      them (below), `verified_at` means *a person looked*, not *the money landed*, and the Sales
      page cannot tell the two apart.

- [ ] **A refused sale reads `overdue`, not `blocked`.** `sales.blocked_at` and the *blocked ·
      sign out* Window exist (§81) and `parse_event` handles TG GET's refusal exactly — verified
      against both real messages: `kind=blocked`, right phone, `verification_seconds=86400`. But
      nothing ingests the buyer's words automatically, so the column stayed `NULL` on the two
      sales it was built for and the page told the operator to chase the buyer instead of naming
      what was owed. One more thing reconciliation would fix.

- [ ] **The first deliberate dry run, and after it the first automated live one.** Safe mode is on
      and `live_runs_enabled = 0` on every buyer — two independent switches, neither of which
      moves by accident. Selling by hand is now proved end to end, twice over and with the
      failures documented; the automated path has still never signed anything out on this machine.

---

## 🟠 Next code work

### The buyer record is stored; nothing reads it yet (SESSION §66)

- [ ] **Point reconciliation at the record.** `reconcile_all` is still the P2 placeholder
      ("nothing to pull yet") while `buyer_messages` now holds 431 messages read as `sold`,
      478 as `received`, 26 as `frozen`, each with its phone and its **real date**. Feeding them
      to `reconciliation.ingest` as it stands would book every old sale at *today's* date
      (`sold_at = utcnow()`), so the ingest must learn to take a message's own timestamp first.
      Then the seven unconfirmed sales above verify themselves, and a sold account nobody
      recorded gets noticed (**D24**, **D39**). *Now also carries the sale's window and its
      blocked state (§81):* the seller reading buyer history would drive those automatically
      instead of the operator pasting into the Reconcile modal.

- [ ] **Other sessions are counted but nothing can clear them (D46).** `accounts.other_sessions`
      now records what a buyer refuses to pay for, and the readiness check says so before the
      number is handed over. What an operator still cannot do from the app is *act* on it —
      **Q10** answered *no* to resetting an account's other authorizations, and the forensics
      say why: after a sale the buyer's own session is one of the "others". The open question is
      whether there is a safe moment **before** the hand-over to offer it, with the buyer's
      agreement. Until then the count is advice, and the operator's remedy is to sell that number
      to a buyer that does not check.

- [ ] **A blocked sale has no sign-out action (SESSION §81).** When TG GET answers a hand-sale
      with *"active session … Please wait 24 hours"*, the Sales row now reads **blocked · sign
      out** — but there is nowhere on the page to *do* it. The account was marked `sold` by the
      hand-sale, so it is not sellable-by-hand, and `settlement.settle` refuses a non-destructive
      verdict (the reconcile set the offer to `blocked`). The clean fix is a **Sign out** action
      on a blocked sale that resumes settlement for that offer through the one-way door — but that
      touches the safety-critical `log_out` path and wants its own careful session. Until then the
      operator signs out by other means; the Window at least says the sign-out is what is owed.

- [ ] **BOT-STAR is not "connected, never used".** The connected account had **1,500 messages**
      with `@STTAR1_BOT` since 10 Aug — real traffic with a buyer the seeds mark inactive and
      the docs call dormant. Read its replies out of the record, write its markers and
      dialogue, and decide whether it joins the active three (**D23**: a form, a marker set, a
      dry run). *The stored copy went with the 2026-09-01 reset; the chat itself is still in
      Telegram, and `sync_buyer_history` pulls ninety days back on connect.*

- [ ] **[Q15] NewOne's status words, from the record.** *Open*, *Open again*, *Risk control
      active for this country* and *Time 2h* now sit in `buyer_channel_posts.text` under the
      price they qualify. Read them: a country NewOne has closed still shows a price today, and
      routing can send stock to a buyer that will refuse it.

- [ ] **[Q16] TG-LioN's 7-day spam recovery.** Its channel says an account rejected as spam can
      be recovered from *More → Record buy and sell* within 7 days. Our `rejected` verdict is
      terminal and tracks no such window — recoverable money discarded on a timer nobody is
      watching. The record now carries the dates to watch it by.

- [ ] **A bare-integer price without a `$`.** `+964 | Iraq | 3 | 🇮🇶` is left unread on purpose
      (a bare integer is also what a dial code looks like — `62 | 🇮🇩 | Indonesia`). If NewOne
      keeps dropping the mark on whole-dollar prices, a flag beside the number is enough
      context to allow it. Wait for one real case.

- [ ] **Watch the first heavy top-up.** `sync_buyer_history` runs every 6 hours with a
      500-message page per chat; a chat that produces more than that between passes would lose
      the middle. The busiest chat here runs ~170 messages a day, so there is headroom — but
      confirm it on the logs (`buyer_history.synced`, `pages`) before trusting it.

- [x] **A sighted check of the new screens.** Done 2026-09-01 (SESSION §95): every screen in
      both themes, driven headlessly against a seeded throwaway instance — `scripts/serve_demo.py`
      plus Playwright on the installed Chrome, which is the way round the browser extension not
      rendering `127.0.0.1`. The profile card's buyers and history rows and the *on record*
      panel were among them.

### Fresh exit for unreachable accounts (SESSION §82)

- [ ] **The header "Fresh exit · N" acts on the current page only.** It hands the *rows in view*
      to the re-proxy (a fresh import's unreachable accounts land together, so this covers the
      common case), but an import whose unreachable accounts span pages needs a click per page. A
      server-side "re-proxy every `unreachable` account" — a small endpoint over
      `verify_result = 'unreachable'`, no phone list — would make it one action whatever the
      paging. The per-row and bulk-selection actions already cover any account.

- [x] **An import retries its own unreachable accounts** (done §84). The import's proofs carry
      `retry_unreachable`, so an `unreachable` verdict queues exactly one `reproxy_and_verify` —
      bounded by an idempotency key per (import, phone) *and* by the retry calling verification
      directly, so its result cannot queue another. A manual *Verify now* and the nightly sweep
      deliberately do not, to keep a provider outage from becoming a stampede.

- [ ] **Dead stock is still on no screen as a number.** Since **D41** an account Telegram refused
      has no inventory row — its pair is in `quarantine_items` — so `/inventory?liveness=dead`
      is empty *by design*, and the operator asking "where are my 53 dead accounts?" is asking a
      fair question with no good answer today. The quarantine tab lists the *files*. What is
      wanted is a **dead-stock view**: a query over `quarantine_items` (`dead_session`,
      `banned_account`) joined to the import, grouped by provider/batch/registration date with
      the verdict Telegram gave, exportable, and counted in dollars once `cost_cents` exists
      (**[Q1]**). Decide at the same time whether the *inventory* should keep a tombstone row for
      a refused account — reversing part of D41 — or whether the report is the right home.

### Found by the first real import of 40 accounts (SESSION §74)

- [ ] **The worker runs one task at a time; the docs promise 4–8.** `run_once` claims and
      runs exactly one task, so a 40-account import verified serially at ~20s each — about
      thirteen minutes. `WORKFLOWS.md:59` and `:503` both say "concurrency 4–8", and
      `schedule_scan`'s own docstring implies it. Either make it true or stop claiming it;
      per-account leases (**B23**) already make concurrency safe.

- [ ] **`check_proxies` queues behind every verification.** It is the cheap diagnostic that
      *explains* the verifications — 40 exits dialled in seconds — and it is claimed last,
      so for the whole scan every screen said "exit not working" about exits the preview had
      just proved reachable. Put it ahead of the batch it belongs to, or run it before the
      verify tasks are enqueued.

- [ ] **Quarantine counts files, not accounts.** A rejection under **D41** quarantines a
      *pair*, so 21 refused accounts became 42 rows and a sidebar badge reading 42. Group
      `dead_session` / `banned_account` rows by phone in the list and the badge; the other
      reasons are genuinely per-file and should stay as they are.

- [ ] **The import history still counts custody as success.** The row reads *Found 40 ·
      Imported 40* for an import where 21 were refused minutes later. The report modal was
      taught custody-vs-admission in §68; the table beside it was not.

- [ ] **The fourth report tile stops saying "Awaiting proof" once the queue drains.** It is
      keyed on `pending` (queued tasks), so when the last task finishes it flips to "Already
      held 0" even though four accounts have no verdict and are precisely awaiting proof.
      Key it on accounts without a verdict instead.

### Found by the first real *live* run against TG-Lion (SESSION §77)

- [!] **Safe mode is off on this machine.** `TGSELL_SAFE_MODE=false` was added to `.env` for
      the first live run. Put it back to `true` — nothing resets it, and it is the guard that
      stops an accidental run signing out real stock.

- [ ] **Make the guard dynamic instead of a session-wide switch** (the operator's idea, and a
      better design than either the `.env` dance or removing it). The mechanism already
      exists: `safety.defuse(phone)` / `safety.relock(phone)` open an account-scoped window,
      and the manual sale already uses it. Wire it to automated runs — a run defuses exactly
      the accounts it is about to sell, for as long as it is selling them, and re-arms on
      completion, stop or crash. Safe mode then needs no `.env` edit and no restart, and it
      is never off for anything the operator did not just ask to sell.

- [ ] **Three numbers were handed to TG-Lion with no code and left pending** (`5978908652`,
      `5978714812`, `5978682913`) when the run was halted. They are back to `sellable` here,
      but the buyer may still be holding them; `/cancel` in the chat clears its side. A run
      that stops should tell the operator which numbers are mid-conversation.

### Found by the first real dry run against TG-Lion (SESSION §76)

- [ ] **A dry run always ends `unknown` — "no marker matched".** It is the right answer (no
      receipt can come when no number was sent) and it still reads as a failure on every
      screen that shows a verdict. A dry run's result is its *transcript*; give it a verdict
      of its own — `rehearsed` — rather than borrowing the one that means "the buyer said
      something we could not classify".

- [ ] **`expects_otp` is a dead column.** Nothing in `app/server/` reads it: the OTP
      behaviour comes from the buyer's dialogue (`{"step": "read_otp"}`). TG-Lion has
      `expects_otp = 0` and a dialogue that reads one, so the flag currently states the
      opposite of what happens. Wire it or drop it; a switch that controls nothing is worse
      than no switch.

- [ ] **The transcripts a dry run produces still have nowhere to be read.** The blocker now
      says where the live-runs switch is, but "read the transcripts" remains a step with no
      surface — `api.reviewOffer` exists in the client and no component calls it. This is the
      same gap as *the transcript-review gate* below, and the dry run has now made it
      concrete: there are real transcripts sitting in the database that the operator can only
      reach through SQL.

- [ ] **The seller connection reconnect-loops during a run.** `run.logs` fills with "Server
      closed the connection: 0 bytes read" / "Closing current connection to begin reconnect"
      against `149.154.175.58:443` while a run is in flight. It recovers and the run
      completes, so it is noise rather than failure — but it is the only unexplained network
      behaviour in the selling path, and worth understanding before a long live run leans on
      it.

### Opened 2026-08-28 — the Sell page removal left two things without a UI (SESSION §57)

- [x] **Run monitoring has a home** (done §83). Starting a run opens the **console**
      (`RunConsole`), which polls `GET /sell/runs/{id}/live`: a row per account with its live
      stage, the account it is on with its four dimensions and elapsed time, the timeline from
      the transcript, and **Stop after this account** wired to `POST /sell/runs/{id}/stop`.

- [ ] **The console is opened by starting a run, and cannot be re-opened later.** It finds the
      run by watching the run list after the click, so closing it (or a reload mid-run) leaves a
      run in flight with no way back to it. A **Runs** entry — a small list on the Dashboard, or
      a row action — that opens the console on any run id would close that gap; the endpoint
      already takes one.

- [ ] **The transcript-review gate has no durable home, and it should land before any live run.**
      The *Needs reading* tab was where a dry run's transcripts are read before
      `live_runs_enabled` is turned on for a buyer — the safety step the whole selling workflow
      assumes. The console now shows a dry run's transcript *while it happens*, and
      `api.reviewOffer` still has no caller, so nothing marks a transcript read. Re-home it (an
      Inventory or Buyers drawer) **before** anyone enables a buyer's live runs.

### Open from the account page (SESSION §50, §55)

- [!] **Click one conversation row on the real account.** The live reader
      (`GET /sellers/{phone}/conversations/{id}/messages`) is proven through the fake gateway;
      the Telethon `read()` has met real Telegram only through the history backfill, which uses
      the same call for bots and channels. A *person* chat has not been opened yet. One click
      settles it; a failure there is a mapping bug (`_peer_for`), not a design one.

- [ ] **A scan stops at 500 dialogs (`DIALOG_LIMIT`), and the export inherits it.** Both
      connected accounts are under a hundred chats, so nothing is missing today; an account past
      five hundred would export a truncated list with no warning. The 500 is a cost decision for
      *inventory* verification (`DIALOG_SCAN_LIMIT`), not for the operator's own accounts — raise
      it for the seller scan, and say on the scan row when the bound was hit. (§67)

- [ ] **The account-side conversations endpoint is still limit-only.** The seller side has the
      paged/searchable/type-filtered `GET /sellers/{phone}/conversations`;
      `GET /accounts/{phone}/conversations` should get the same `Page[T]` + `q` + `type`.

- [ ] **The inventory-side conversations table has `member_count` / `unread_count` and no UI
      for them.** `AccountConversation` is shared; the inventory drawer still draws the old row.

- [ ] **`serve --reload` orphans its child on Windows.** Uvicorn's reloader runs the server as a
      multiprocessing child; kill the parent and the child keeps the port with the *old* code.
      Either drop `--reload` from every launcher and the docs, or make the CLI's single-instance
      check kill a stale child instead of refusing to start.

### Operating the thing

- [ ] **The DEAD *reason* is not persisted.** `verify.done` records the outcome, not the detail
      — so `run.logs` reads `dead` where the gateway said *"auth key is not registered"* or
      *"Telegram holds no authorisation"*. The distinction is commercial: a revoked `.session`
      is **not** a dead phone number, and nothing on any screen lets the operator tell them
      apart. Surface it as a log field and in the account drawer. (31 accounts on this laptop
      are exactly this case.)

- [ ] **A dead-stock report.** Since **D41** a refused account has no row, so this is a query
      over `quarantine_items` (`dead_session`, `banned_account`) joined to the import it came
      from: group by provider, batch and registration date with the verdict Telegram actually
      gave, and export it. The Quarantine tab lists the files but says nothing about *stock* —
      31 of 50 dead on the laptop still appears on no screen as a number. Pair it with filling
      in `cost_cents` (**[Q1]**) so the loss can be stated in dollars.

- [ ] **A rejected account's own history goes with its row.** `account_events` cascades on
      delete (**D41**), so what remains is the audit trail keyed by phone and the quarantined
      pair. Enough to explain *why* a number left, not enough to reconstruct its life. If the
      dead-stock report needs more, copy the events onto the quarantine row before deleting.

- [ ] **Price staleness that cannot be missed.** Readiness already knows. Surface it: a banner
      on Dashboard and Prices — *"prices last seen 2 days ago · 9 accounts waiting"* — one
      button to refresh, and a plain reason when it cannot.

- [ ] **The account drawer shows no offer history.** What an operator wants when an account
      looks wrong is *which buyers have seen this number and what they said*. `offers`,
      `transcripts` and now `buyer_messages` are all keyed by phone.

- [ ] **A machine check on the dashboard.** `tgsell doctor` exists and nothing surfaces it in
      the UI. Widen it — every pin in `requirements.txt`, whether `dist/` is older than `src/`,
      whether `.env` holds what the code reads, schema against models, the Telethon *"no
      library called ssl"* warning — and put it on the dashboard as a strip that goes amber.
      The project moves between machines, and every move has cost a session so far.

- [ ] **Generate the status block instead of writing it.** `tgsell status --markdown`, printing
      the "Where this stands" table straight from the database. It is hand-written today and
      has been wrong for a day more than once — describing another machine's data.

- [ ] **`run.logs` is JSON.** It mirrors `app.jsonl` line for line — right for machines, wrong
      for the person the file exists for. A formatter, not a second pipeline.

- [ ] **Channel prices in the *table* are still stamped when read.** The record now carries the
      posted date (`buyer_price_history`, `source = channel_post`); carrying it through to
      `buyer_country_prices.observed_at` would make a country last posted in July read as July.
      Defensible either way (**D26**); decide before the freshness banner above is built.

- [ ] **TG-LioN's HTTP API is real, and D25 still says no.** The bot's `APIKEY` menu carries a
      key, `Change key` and `Documents API` against `www.TG-Lion.net`. The operator's report
      that it does not work stands — but every price bug so far was a chat-parsing bug an API
      would have avoided. Worth one read of those documents before the next parser is written.

### The CI file

- [ ] **The dependency audit cannot fail.** `.github/workflows/ci.yml` runs
      `pip install pip-audit && pip-audit --strict || true`. The `|| true` swallows every
      finding. Either let it fail, or make it honestly a reporting step that surfaces what it
      found.

- [ ] **No `concurrency` group, so superseded runs keep going.** Add
      `concurrency: { group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`.

- [ ] **No wall on the suite.** `pytest-timeout` is not installed and the job has no
      `timeout-minutes`; the suite runs about five minutes and has wedged for ten once. A wedge
      should fail in ninety seconds **with a traceback**: `pytest-timeout` in
      `requirements.txt`, `timeout = 90` in `pytest.ini`, `timeout-minutes:` on the job.

---

## 🟡 Smaller, and the known-unproven

- [ ] **`FROZEN` at *verification* still reads as `ALIVE`.** `VerifyOutcome` has no
      representation for Telegram's frozen-but-not-banned state, so a `whoami` against a frozen
      session does not flag it. Needs one real observation before the error class is guessed at —
      a wrong guess mislabels healthy stock. *Partly closed by §79:* an operator who meets the
      freeze while selling (TG GET's *"frozen by the company"*, which is parsed) can now mark the
      account **frozen** by hand — a reversible `disposition` (**D42**). What is still open is
      *automatic* detection at verification time, so a frozen number is caught without a sale
      attempt.

- [ ] **[Q17] The seven "key not registered" scan failures (2026-08-27).** Accounts that
      answered `whoami` seconds earlier, through the same exit, in the same process. The scan
      now returns terminally on a revoked session instead of retrying three times, so the
      symptom is cheap — but the cause is still the one unexplained runtime behaviour in the
      system.

- [~] **The two Windows P6 flakes.** §27 added a bounded retry to `vault._replace`
      (`WinError 32`). Not confirmed fixed: consecutive clean runs rule one cause out; they are
      not the same as a clean run seen *after* a failure. Leave open.

- [ ] **The Telethon adapter's `dialogs()` against real Telegram** has the 27 Aug run's 10 real
      scans and this laptop's 8 seller scans behind it, and **[Q17]** against it.

- [ ] **Probe duplicates too.** Preview skips the exit probe for pairs already in inventory, so
      a folder of known numbers reports nothing about their exits. Arguably it should.

- [ ] **Three orphan `.session` halves sit in quarantine** on this laptop, each waiting for its
      `.json`. Working as designed; recorded so it is not rediscovered as a bug.

- [ ] **Re-open per machine:** the venv against CI's Python (this laptop: **3.12.10**, matching
      CI and `ruff`'s `py312`; the desktop ran 3.14.3), and `.env` — it is machine-local by
      design, so both `TGSELL_KOOKEEY_*` values return as `[!]` on every fresh clone.

---

## 🔵 Open questions — need observation, not code

- [ ] **[Q13] The NewOne mini app.** Automated settlement stays off until its API is observed
      rather than guessed (**D20**). The record now holds its channel and its bot's welcome
      messages; the app itself is still unread.

- [ ] **[Q2] TG-LioN's withdrawal flow past the network choice.** `/withdraw` answers *Select
      the network to pull:* with TRC-20 | TRX and BEP-20 | USDT. What it asks for next —
      address, amount, minimum, confirmation — is not captured, and nothing should be built
      against a guess. One observed payout settles it. **You cannot take money out through the
      app until this is known.**

- [ ] **[Q1] What an account cost.** `cost_cents` is `NULL` on every account ever imported, so
      no loss and no margin can be stated in dollars. One number per batch from the registrator
      would do.
