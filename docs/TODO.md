# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished.

Status: `[ ]` open · `[~]` in progress · `[x]` done this session · `[!]` blocked on the operator

Last updated: **2026-08-26** (SESSION.md §30)

---

## 🔴 Blocking everything — fix first

- [!] **Reconnect the seller Telegram account.** The live database says
      `+8801611345818` is `authorized=0, active=0` — it is **not** connected, whatever the
      line further down this file used to claim. Without it there are no prices and no runs
      at all. Settings → Connected accounts.

- [!] **31 verify tasks are sitting `dead` with "The vault is locked".** They died seven
      seconds after an import, ninety seconds before the operator unlocked (SESSION §30).
      The cause is fixed — a locked vault now *defers* a task rather than killing it — but
      those rows are still dead. The next `verify_sweep` re-queues those accounts; nothing
      needs doing but letting it run with the vault unlocked.

- [!] **The SOCKS5 exit rejects our credentials.** `gate.kookeey.info:1000` answers
      `auth_failed` — *"SOCKS5 authentication failed"*. **All 31 accounts share this one
      exit**, so nothing can be verified or sold until it is fixed. Renew or re-issue the
      kookeey subscription, then hit **Settings → Exits → Check** and look for `reachable`.
      Found 2026-08-25 by the new probe; the old TCP-connect check reported this exit as
      healthy because port 1000 still accepts a socket (**R5**).

      *Prices are no longer affected* — they come through the connected seller account, not
      through the accounts' own exits, and all three buyers now report.

- [!] **Verify the 31 re-imported accounts.** They are all `unverified` after the vault
      reset. Several were sold in the previous database and will come back dead — that is
      information, not a failure. Blocked on the exit above.

      This now gates more than liveness: the profile photo and the chat counts are taken
      during verification (**D28**), so every account drawer reads *"never looked inside"*
      until the exit works.

- [!] **~~Reconnect the seller Telegram account.~~** ← **this was wrong.** It read as done
      on 2026-08-25 and the live database says `authorized=0, active=0`. Moved to the top of
      this file. It did pull 438 price lines that day; it is not connected now.

---

## ✅ Closed this session — TG-LioN, read from the bot rather than from the transcript

- [x] **TG-LioN showed no prices at all.** Three separate faults, none of which made a
      sound. Its price command was `/start`, which returns the *account menu* — no `$`
      anywhere, so nothing parsed **and** nothing looked enough like a price to be flagged.
      The sync then found `Sell Account` on that menu, pressed it, and read
      `Send phone number` as the price list. And every line of the real list is
      `[🇺🇿]+998–UZ: 0.40$` — a bracketed flag, which after flag-stripping leaves `[]` in
      front of a pattern anchored on the `+`. Fixed: `prices` is `/list`, `sell account` is
      no longer a price-button alias, the flag takes its brackets with it, and a price
      command answered with no price in the reply is now an **error** instead of a silence.

- [x] **TG-LioN's buttons are deep links, not callbacks.** *Sell* is
      `t.me/TGLionAPI_bot?start=Prices`, which is why every press shows in the chat as a
      bare `/start`. Telethon hands a URL button back rather than following it, so the
      adapter now reads the payload out and sends the `/start <payload>` the button stands
      for. Confirmed live: `telegram.button_is_deep_link label=Sell resolved=/start Prices`.

- [x] **NewOne showed no prices and 68 unreadable lines.** Its channel posts
      `+964 | Iraq | 2.00$ | 🇮🇶` — flag last, where TG-Lion's channel puts the amount last.
      The parser counted from the end instead of finding the fields, so one of the two
      shapes always failed. NewOne has no price *command*, so that was every price it had.

- [x] **A channel that posts one country per message was read one country deep.** The
      reader stopped at the newest post that parsed. It now reads the window as a single
      list — which also stops months of historical price moves being replayed as today's
      news, one "fell 38%" alert per step.

- [x] **TG-LioN's `verification_seconds` was null**, so every hand sale was booked with no
      deadline it could be late against. It is 18 hours, stated on the receipt and confirmed
      end to end: `+380969539213` received 16:58, credited 11:02 the next morning.

- [x] **`/sell` exists.** The bot's own command menu lists it; the earlier note said there
      was none because no `/sell` appeared in the chat history — the operator had always
      used the button. The dialogue now opens with it instead of pressing anything.

- [x] **Two replies that stop a sale are now read**: `This country is full` (refused at the
      door, account untouched) and `[⚠️]-Send Password [two-step]` (the run stops rather
      than improvising a secret — watched going wrong on `+491717460714`).

- [x] **The account drawer shows what is inside an account.** Profile photo, chat counts by
      kind, the whole device fingerprint, and the stored `api_hash` behind a deliberate,
      audited reveal. Verification fills the first two, because that is the only moment the
      account is legitimately open.

---

- [x] **An automated run had never signed out of anything.** `settle()` accepts only a
      `sold` or `duplicate` verdict, and neither buyer's receipt classifies as either — both
      read `unknown`. So the account stayed live, TG GET answered *"you have an active
      session you haven't logged out from"*, and nothing was ever paid; every completed sale
      in this system went through the manual path. There is now a second door, opened by the
      buyer's own acknowledgement of the number plus its `requires_sign_out` flag (**D29**).
      TG-LioN is now marked as requiring one, and both dialogues stopped waiting out a
      verdict that is hours away.

- [x] **`Cannot verify the number +…` matched nothing.** The short form of TG GET's failure —
      no reason given, no money — read as `unknown`, so the only way to notice it was a
      `Congratulations` that never arrived. Parsed as a rejection now, with its own marker,
      and kept distinct from the active-session form, which is ours to fix.

---

## ✅ Closed 2026-08-26 — the audit, and the 42 defects it found

Full write-up in SESSION.md §30. The four that could lose money or an account:

- [x] **A confirmation for someone else's number signed out our account.** `classify()`
      never compared the phone in the buyer's reply to the offer's. Both bots confirm
      accounts unprompted, so an unrelated `Congrats +<other> Add 1$` landing in our await
      window read as our sale, settled, and destroyed the wrong credential — proven end to
      end. `classify(..., expect_phone=)` now refuses to judge a message about a different
      account, and settlement re-reads the stored reply as a second gate.
- [x] **Safe mode did not stop the hand-over, only the sign-out.** A live run sent the
      number *and the login code* and was then refused at the door, leaving the buyer
      holding a live credential nobody had signed out of — the exact deadlock D29 exists to
      break. `run_offers` now refuses before the first message.
- [x] **A "dry run" was not dry.** The interpreter never learned a run was dry; only
      settlement did. So the rehearsal every document prescribes handed the account over.
      It now stops before the number and the code — which also means a dry run no longer
      blocks the live run of the same account, and `retry_tried` (documented since P1,
      implemented nowhere) exists.
- [x] **Backups were plaintext.** SECURITY T6 names "encrypt before writing"; `backup.py`
      wrote a plain zip of 31 live `.session` files. Now AES-GCM under the vault key, with
      `tgsell backup --restore` as the other half, and a locked vault skips rather than
      downgrades.
- [x] **`live_runs_enabled` could never be turned on** — the service function existed and no
      route called it, so automated selling was unreachable. `PATCH /buyers/{key}`, and a
      switch on the Buyers page behind a typed confirmation.
- [x] **A locked vault killed tasks instead of deferring them.** Three retries in seven
      seconds against a condition that takes a person minutes.
- [x] **The notification feed had D29 backwards** — the designed happy path raised
      *"destroyed and nothing was paid"*, and a genuinely handed-over-but-unsigned-out
      account raised nothing.
- [x] **`account.sold_offer_id` was written twice and was not a column.** Migration
      `c1d7e4a90f56`, backfilled from the offers that signed each account out.
- [x] **The hand-sale sign-out was one click with no confirmation**, while the *automated*
      path made you type the buyer's name. It now asks, and the sign-out is a choice driven
      by the buyer's own `requires_sign_out` rather than a hard-coded `true`.
- [x] **A run could not be stopped.** `POST /sell/runs/{id}/stop`, checked between accounts.
- [x] **There was nowhere to read a transcript**, retire a marker, mark a reply read,
      acknowledge a price alert, adjust a sale or verify one — all endpoints or controls
      that the workflow depends on. All six now exist.
- [x] **A network blip during an import blanked the whole app** — an unguarded
      `problem.problem.detail` with no ErrorBoundary anywhere.
- [x] **The Sales screen silently stopped at 200 rows**, so every figure on the money screen
      was computed from a slice.
- [x] **The run targeted a different account set than the one confirmed** — `SellPage`
      re-queried at click instead of reusing the previewed list.
- [x] **`otp_attempts`/`otp_received` were never written**, so the OTP success report (R3,
      and an OPERATIONS §7 threshold) was permanently empty.
- [x] **`doctor` reported "no problems found" under Telethon's own warnings.** It only
      import-checked, and Telethon does not raise when it cannot find a crypto library — it
      prints and carries on in pure Python. The *condition* is checked now, not the message.
- [x] **Six more endpoints that existed and nothing called**: `offers/{id}/settle` (the
      Settings panel advertised the recovery and offered no button), `PATCH /accounts`
      (notes, held reason and **[Q1]**'s `cost_cents` could not be entered, and notes were
      not even displayed), `pin-peer` (OPERATIONS §3 has a playbook entry for it),
      `offers/{id}/review`, `prices/alerts/{id}/ack`, `sales/{id}/adjust` and `/verify`.
- [x] **`attempt_no` never incremented**, so a deliberate re-offer looked like a first one.
- [x] **Escape closed every stacked overlay at once** — dismissing the command palette also
      discarded a fetched login code in the drawer behind it.
- [x] **Inventory's "Worth" totalled sold, held and quarantined rows**; Sales counted
      overdue money as "inside the verification window".
- [x] Plus: readiness and routing disagreeing about stale prices; the reconcile preview
      hardcoding zeros; reconciled offers turning into false "needs attention" at every
      restart; `verify_sweep` bypassing per-account exclusivity; a `sold` with no price
      booking a silent $0.00; `signout_on_duplicate` never being read; a fresh clone having
      no UI; table selection spanning filters; the marker tester arming Save for an untested
      pattern; shallow audit redaction; three swallowed UI errors; and the documentation
      drift (27 endpoints and 15 columns that were specified and absent).

## 🟠 Next code work

- [x] **~~Nothing compares a document to the thing it describes~~** (**N26**). Done
      2026-08-26: `tests/test_docs_match_the_build.py`, five exact checks in CI — endpoints
      against the OpenAPI document, tables against `Base.metadata` in both directions,
      TECHNOLOGY.md's table rows against the dependency manifests, cited source paths, and
      markdown links. It found three undocumented tables on its first run.

      **Not covered, deliberately:** column lists. They are prose — enum values,
      cross-references and types all appear in backticks — so that check could only be
      approximate, and an approximate check that cries wolf gets muted. Eleven phantom
      columns were fixed by hand this session; the next ones will have to be found the same
      way.


- [ ] **[Q2] TG-LioN's withdrawal flow past the network choice.** `/withdraw` answers
      `Select the network to pull:` with TRC-20 | TRX and BEP-20 | USDT over the current
      balance. What it asks for next — address, amount, confirmation, minimum — is not
      captured, and nothing should be built against a guess. One observed payout settles it.

- [ ] **[Q15] NewOne's channel status words.** Posts quote an earlier price and add `Open`,
      `Open again` or `Risk control active for this country`. The price is read; the status
      is not, so a country NewOne has closed still shows a price and routing can send stock
      to a buyer that will refuse it.

- [ ] **[Q16] TG-LioN's 7-day spam recovery.** Its channel says an account rejected as spam
      can be recovered from *More → Record buy and sell* within 7 days, after which it is
      deleted for good. Our `rejected` verdict is terminal and tracks no such window.

- [ ] **TG-LioN's HTTP API is real, and D25 still says no.** The bot's `APIKEY` menu carries a
      key, `Change key`, and `Documents API` against `www.TG-Lion.net`. The operator's report
      that it does not work stands (**Q4**, **D25**) — but all three price bugs fixed this
      session were chat-parsing bugs an API would have avoided. Worth one read of those
      documents before the next parser is written.

- [ ] **The account drawer shows no offer history.** `UI-UX.md` claimed “offer history
      with transcripts” and `API.md` claimed the detail endpoint returned it; neither
      was ever true, and both are now corrected. What an operator actually wants when
      an account looks wrong is *which buyers have seen this number and what they
      said* — `offers` and `transcripts` are both keyed by phone already.

- [ ] **Channel prices are stamped when read, not when posted.** Defensible — a price
      stands until the buyer posts a new one — but it means a country last posted in July
      reads as freshly observed. Carrying the post's own date through would be truer.

- [x] **~~No UI drives a buyer reconcile.~~** Done 2026-08-26. **Sales → Reconcile** takes a
      paste of the buyer's own messages, previews what it *would* change — the real ingest
      inside a savepoint, rolled back, so the preview cannot drift from the commit — and then
      applies it. Every runbook step that says "run a reconcile" is reachable without the CLI
      now: finalising a wait-time sale when `Congrats … Add $X` lands, mirroring `/settings`
      into `buyer_balances`, and seeing the numbers a buyer paid for that we never held.

- [x] **~~A "record only" escape hatch for hand sales.~~** Done 2026-08-26. The sign-out is
      a checkbox again, defaulted from the buyer's own `requires_sign_out` rather than
      hard-coded — so a buyer that does not need one no longer has the account destroyed
      anyway, and a sale for an account signed out elsewhere can be recorded. It also asks
      for a typed confirmation now, which it never did.

---

## 🟡 Phase 3 and smaller

- [ ] **`FROZEN` account state.** `VerifyOutcome` is `ALIVE / DEAD / BANNED / NEEDS_2FA /
      UNREACHABLE`; Telegram's frozen-but-not-banned state has no representation and
      currently reads as `ALIVE`. Needs one real observation before the error class is
      guessed at.

- [x] **~~`doctor` should fail on Telethon's own warnings.~~** Done 2026-08-26. Capturing
      the message is not reliable — it fires at first import, long before `doctor` runs — so
      the *conditions* are checked instead: `cryptg` and `ssl`. It now reports
      **1 problem: cryptg is not installed**, which is true and worth fixing
      (`pip install cryptg`): every account is doing AES in pure Python through a SOCKS5
      exit.

- [ ] **Align the venv with CI.** Local Python **3.14.3** vs CI's **3.12** (ruff targets
      `py312`); `python-multipart` **0.0.32** installed vs **0.0.20** pinned. Decide which
      way each moves.

- [~] **The two Windows P6 flakes.** §27 added a bounded retry to `vault._replace`, since
      `os.replace` raises `WinError 32` on Windows whenever anything holds the target open —
      the operation §16 named. **Not confirmed fixed:** three consecutive full-suite runs
      passed without reproducing it, so the cause is still unproven and this only rules one
      cause out. Leave open until a clean run is seen *after* a failure, not instead of one.

- [ ] **Probe duplicates too.** Preview skips the exit probe for pairs already in inventory,
      so a folder of known numbers reports nothing about their exit. Arguably it should.

---

## 🔵 Open questions — need observation, not code

- [x] **Q6 — the submission format. ANSWERED 2026-08-25 (§24).** Both bots take the **bare
      number as plain text**, then the **login code as a second message**. Observed live:
      TG GET `+963992400915` → *"The code sent to number …"*; TG-Lion `+4915157863848` →
      `92541` → *"Account Received completed … Sell price: 1.3 USD … wait time: 18 hrs"*.
      Two corrections fall out of it, both now code work below.

- [ ] **Q13 — the NewOne mini-app.** Automated settlement stays off until its API is
      observed rather than guessed (**D20**).

---

## ✅ Done recently

- [x] **Phase 2 — the admission report** (§26) — `services/readiness.py` gathers the six facts
      that decide whether an account can be sold, ordered by dependency so the **first** failure
      is the one worth acting on; a verdict panel on the import screen and a per-account
      checklist in the drawer. Found and fixed a regression from §23: `check_proxies` is a
      *scheduled* job and now decrypted the proxy password, so it threw `LockedError` whenever
      the vault was locked — unattended exit monitoring had been silently broken.

- [x] **Everything §24 turned up, built** (§25) — TG-Lion's phantom `press` step removed and
      `read_otp` added to both dialogues (the capability already existed; no seed used it, so
      an automated run would have stalled right after the number); TG-Lion's price command
      switched to `/start`; **price delisting** added (`delisted_at` + a sweep on complete
      lists only) so a buyer that stops listing a country stops winning it; and a data
      migration that updates the already-seeded buyers **only where the operator has not
      edited them**.

- [x] **The three buyers observed directly** (§24) — every command, menu and reply captured;
      **Q6 answered**; balances read live (TG-Lion 27/$17.65, TG GET 32/$18.53, **$36.18 held**);
      all 31 accounts priced at both buyers (**$20.55 ceiling** if every one still signs in).
      Prices proved **stable intraday** — capacity is what moves.

- [x] **Import admission checks, Phase 1** (§23) — sidecar completeness (`api_id`/`api_hash`
      required, undialable pairs quarantined instead of imported) and a real SOCKS5
      handshake probe replacing the TCP connect, wired through preview, the ops check, and
      the circuit breaker. Found the live exit outage above.
- [x] **Fresh vault + new passphrase** (§22) — 31 accounts preserved through the reset;
      28 of them existed nowhere but the vault.
- [x] **CI back to green** (§21) — `ruff format --check` had never been run.
- [x] **Four defects in the inline-button / safe-mode / wait-time work** (§21).
