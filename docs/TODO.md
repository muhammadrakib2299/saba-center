# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished.

Status: `[ ]` open · `[~]` in progress · `[x]` done this session · `[!]` blocked on the operator

Last updated: **2026-08-27** (SESSION.md §50 — Profile management centre built & verified)

> **This file describes the workstation it was written on.** `data/` is git-ignored — correctly,
> it holds live credentials — so the database does **not** travel between machines with the code.
> Numbers below are read from `data/app.db` on the machine at
> `D:\projects\SB Pro\TG_Sell_Automations`: **31 accounts, 9 alive/sellable, 21 dead/quarantined,
> 1 sold.** The other workstation's database holds a different 22. Both are real; neither is the
> other's truth.

---

## 🔴 Do this first — one of them cannot be undone by running a command

- [!] **A vault passphrase is in the pushed git history.** `SESSION.md` records one in clear
      text, in an entry that carries its own warning not to push it — and it went to
      `origin/main` in commit `f3e3c49`. It unlocks a vault of live `.session` files; each one
      is a whole account, not a password that can be reset.

      **In order:** check whether the GitHub repository is public · rotate that vault's
      passphrase regardless · purge the line from history (`git filter-repo`, or a fresh
      squashed history) and force-push. **Deleting the line in a new commit does not remove
      it** — the old commit stays reachable by hash. Do this before pushing any branch.

      Then make it structural, not a note: see *a secret scan before every commit*, below.

- [!] **Create `.env` with `TGSELL_KOOKEEY_MASTER_PASSWORD`.** The proxy fix resolves the
      registrator's `KOOKEEY_AUTHPWD-…` template with your kookeey master password. `.env` is
      git-ignored, so it did not travel; `.env.example` now names the variable as a comment.
      Without it every exit on this machine reports `auth_failed`, honestly.

- [!] **Re-associate this machine's 31 accounts to their own exits.** The per-account proxy
      identity fix is in the code here and has never been applied to *this* data: all 31 rows
      still point at a single collapsed `legacy` proxy row, which is dead
      (`last_code=tcp_only`). Blocked on `.env` above.

      ```
      python -m app.server.cli proxy-refresh <source-folder>            # dry run first
      python -m app.server.cli proxy-refresh <source-folder> --apply
      ```

- [!] **Connect the seller Telegram account.** Settings → Connected accounts. Nothing asks a
      buyer anything without it: no price refresh, no run, no reconcile. Prices on this machine
      were last observed **2026-08-25**.

- [!] **Refresh buyer prices** for the six countries the 9 alive accounts live in —
      `cu ×3 · fj ×2 · ba · de · gb · sr`. Until then readiness reports `blocker=buyer` and
      nothing turns `ready`. Blocked on the seller account above.

- [!] **Reconcile 21 dead accounts with the registrator.** All 31 came from `durianrcs.com`,
      all registered **2026-08-19**; 21 were dead within about a week — **68%**. Nothing in the
      app currently shows this, and `cost_cents` is `NULL` on all 31 (**[Q1]**, open since day
      one), so the loss cannot even be stated in dollars. See *a dead-stock report*, below.

- [!] **Then, and only then: the first deliberate dry run**, and after it the first live one.
      Safe mode is on and `live_runs_enabled = 0` on all three buyers — two independent
      switches, neither of which moves by accident.

---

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


- [ ] **[Q17] The seven "key not registered" scan failures.** The accounts answered `whoami`
      seconds earlier, through the same exit, in the same process. Concurrent use, or key
      revocation between calls? Unexplained, and it is the only unexplained runtime behaviour
      currently in the system.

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

- [ ] **A secret scan before every commit.** A pre-commit hook or CI step that refuses a commit
      containing something shaped like a passphrase or key, with `SESSION.md` in scope. The
      entry that leaked one *carried its own warning not to push it*. A warning in prose is not
      a control.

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

- [ ] **Align the venv with CI.** Local Python **3.14.3** against CI's **3.12** (ruff targets
      `py312`). Decide which way it moves; running the suite on a version CI never sees is how
      a green local run becomes a red pipeline.

- [ ] **The Telethon adapter's `dialogs()` is exercised against stub dialogs only.** Like the
      rest of the adapter it awaits real-Telegram verification — which the 27 Aug run partly
      gave it (10 real scans) and partly did not (**[Q17]**).

- [~] **The two Windows P6 flakes.** §27 added a bounded retry to `vault._replace`, since
      `os.replace` raises `WinError 32` whenever anything holds the target open. **Not confirmed
      fixed:** consecutive clean runs rule one cause out; they are not the same as a clean run
      seen *after* a failure. Leave open.

- [ ] **Two full-suite-only failures on 2026-08-27, and they may be one cause.** Both green in
      isolation, both only in a whole-suite run, neither reproduced on a re-run:

      1. §47 — `test_the_whole_flow::test_import_verify_price_sell_sign_out_and_get_paid` failed
         the D29 assertion (expected one signed-out phone, got none).
      2. §48 — the suite **wedged** at ~86%, inside the login-code tests of
         `test_p6_manual_sales_and_scan.py`, and had to be killed at ten minutes. That module
         runs alone in seconds.

      Different tests, but the same shape: order- or timing-sensitive, and **both on paths that
      wait on the worker** — the sign-out door and the login-code reader. One shared cause (a
      task the previous module left leased, a worker loop not fully stopped between app
      fixtures) explains both better than two coincidences.

      Worth chasing deliberately rather than noting a third time: run with fixed ordering, run
      `test_p6` immediately after `test_the_whole_flow`, and add `pytest-timeout` so a wedge
      fails in ninety seconds with a traceback instead of hanging the run. It sits on the
      sign-out path, which is the one place a wrong answer costs an account rather than a retry.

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
