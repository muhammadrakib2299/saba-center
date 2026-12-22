# Roadmap

> **The live work list is [TODO.md](TODO.md).** This file records the phases and the
> reasoning behind them; TODO records what is open right now, in order.

Eight phases (P0–P7). Each ends with something the operator can use and an acceptance test that can
fail. Nothing is built before the phase that needs it.

**Ordering principle: build the read-only truth first, the destructive step last.** Everything
before P3 is reversible, so the riskiest code is written last and tested against a corpus that
already exists.

---

## P0 — Foundations, import, inventory · ✅ **shipped**

*Goal: see your real accounts in a clean table, with correct countries.*

- Repo scaffold (`app/server`, `app/web`), CI (ruff, mypy on `domain/`+`services/`, pytest,
  `pip-audit`), lockfiles, **pinned + vendored Telethon**.
- Config, structured logging with the scrubber, the error model, `/health`.
- SQLite + Alembic + first migration; `tasks`, `audit_events`, `settings`.
- Vault layout, atomic writes, secrets envelope (keyring + AES-GCM), `cli doctor`.
- **Importer**: any local path, one pair at a time, duplicate detection **before** copying,
  orphan quarantine **and auto-resolution**, country via `phonenumbers`, proxy extraction,
  canonical credential extraction — ending in the **import report modal**.
- Inventory read model, `GET /accounts`, the Inventory table with filters and drawer.
- Auth: passphrase unlock, lock, auto-lock.

**Acceptance — met.** `D:\SB Pro\TG AC - Session & Json` → **31 found, 31 imported, 0
quarantined**, countries exactly ES 7 · CU 5 · FJ 5 · GB 3 · SY 3 · CV 2 · BA/DE/FR/MX/SR/UA 1.
Then `Accounts files/` → **5 found, 0 imported, 3 duplicates skipped, 2 quarantined** (one
orphan session, one orphan sidecar), reported in the modal. 67 tests passed at P0 (559 now —
the 1,806-test suite of 2026-10-07 was cut to 188 on 2026-10-08, REVIEW §7.1, and has been
rebuilt defect by defect since), including a
redaction test that walks the generated OpenAPI document and asserts no response body can
carry a secret. `cli doctor` clean.

**Not in P0:** any Telegram connection at all.

---

## P1 — Verification, hygiene, and the historical record · ✅ **shipped**

*Goal: the inventory is trustworthy and the money history is correct and queryable.*

- Telegram gateway port + Telethon adapter; `whoami`, error mapping, per-account lease.
- `verify_account`, the nightly sweep, staleness, liveness/availability transitions.
- Hold/release with reasons, quarantine review, bulk actions.
- **Legacy migration** ([`MIGRATION.md`](MIGRATION.md)): config, markers, ledgers, price
  backfill, the four session folders, the reconciliation CLI.
- **Buyer-history reconciliation, moved forward from P3.** Seven of the 31 imported accounts
  were already sold (**N14**) and one orphan sidecar turned out to be the residue of a sale
  (**N15**). Reading each buyer's own confirmations and matching them against inventory is now
  a P1 deliverable: it is the only thing that stops spent stock being offered again.
- Sales read-only screen, summary, CSV export.
- Dashboard v1: sellable, 2FA gap, stale count, alerts.
- Decay measurement starts — it needs a baseline, so it starts as early as possible.

**Acceptance.** The §7 table in `MIGRATION.md` passes: 103 offers, 72 sales, **$45.02**, zero
unpriced sales, classifier replay agreeing with history.

---

## P2 — Buyers, prices, and the selling engine in dry-run · ✅ **shipped**

*Goal: real conversations with real buyers, real prices on screen, and nothing destroyable.*

Safe mode is compiled in: `log_out()` raises. The whole flow runs; only the door is welded. (There is no `--safe-mode` *flag* — it is a setting, and since **D48** the door opens for one confirmed account at a time rather than not at all.)

- **Buyers as configuration** (**D17**): transport, commands, **dialogue interpreter**,
  markers, peer pinning, marker tester with the danger report.
- **The price engine** (**D18**, **D21**): the three parsers with fixtures, the **channel
  listener** pinned by id (**D22**), scheduled `/list` and `/cap` polls, price history,
  staleness, drop alerts, the **Prices** screen.
- **Routing** (`domain/routing.py`): best buyer per country with a reason; the matrix shows
  count, price and expected revenue.
- Seller sign-in, several accounts (**B28**).
- Classifier and offer state machine in `domain/`, tested against the corpus.
- Run orchestrator, tasks, leases, transcripts, per-offer journal, pre-flight checks, the OTP
  handover, the run console — which polls, because the WebSocket in §7 of API.md was
  never built (see ARCHITECTURE §9).
- **Mini-app buyer, read side** (**D20**): mirror prices, orders and balances; produce the
  work list; `POST /offers/{id}/record` for operator-completed sales.
- Circuit breaker, proxy health.
- Every verdict implemented **except settlement** — `sold` records the sale and stops at the
  door.

**Gate into this phase: [Q6]** — one real transcript per buyer. **Gate out of it:** a dry run
per active buyer producing real transcripts, every verdict traceable to a marker, `unknown`
under 10%, a killed process recovering with nothing lost and nothing re-sent, and the price
matrix matching what the bots say when checked by hand.

---

## P3 — The one-way door · ✅ **shipped**

*Goal: live selling, recoverable at every step.*

- Confirmation token, `live_runs_enabled`, the typed confirmation modal.
- Settlement: sale first, hash-verified archive, `log_out()`, finalise, journal, rollback
  paths ([`WORKFLOWS.md §6`](WORKFLOWS.md#6-the-one-way-door)).
- Crash recovery on startup; the `needs_attention` queue.
- Country capacity, retarget, child runs.
- Verification pills, receipts, adjustments, **quoted vs paid** reporting.
- Nightly reconciliation including the buyers' own balances and counts (**D24**).

**Acceptance.** A live run of **one** account, watched. Then fault injection: kill the process
after the sale write, after the archive, and after `log_out()` but before finalise — each
recovers to a correct, explainable state, with zero credentials destroyed without a matching
sale row.

---

## P4 — Operations · ✅ **shipped** (the mini-app spike still needs [Q13])

*Goal: it looks after itself, and the third buyer stops being manual.*

- Proxy registry UI, health history, sticky assignment.
- Scheduled jobs: price sync, sweep, reconcile, purge, backup, capacity expiry.
- Encrypted backups + the restore drill; retention purge of revoked sessions.
- Dashboard v2: OTP success per country, decay curve, price history, exposure per buyer.
- Audit log viewer, key rotation, `cli doctor` extensions.
- **The NewOne capture spike** (**[Q13]**, **D20**): one session observing what the mini app
  actually calls via `requestWebView`, then a `MiniAppAdapter` that automates it — reviewed and
  dry-run like any other buyer.

**Acceptance.** A week of unattended nightly jobs, a successful restore drill, the decay curve
producing its first real number, and (if the spike is approved) NewOne selling under the same
gates as the chat buyers.

---

## P5–P6 — The desktop UI, the review pass, and selling by hand · ✅ **shipped**

*Goal: an operator opens the app cold and knows what to do; and the one-off sale that does not
fit a run has a first-class path.*

- The desktop shell, the design system, the connected-account flow, live prices with demand.
- The review pass: one rebuilt `DataTable` (search, a Filters panel, header menus, pinned
  identity + actions columns, SVG flags, country name · dial · ISO, per-table view prefs), a
  darker rail, a Ctrl+K palette, an eleven-stop **site tour**, a getting-started checklist, and
  a Help menu with "how a sale works".
- **Sell-by-hand** — copy the number, read the login code the app fetches from the account's
  own service chat, record the sale; the optional sign-out goes through settlement's one door.
- **Import preview** (a dry scan before copying) and a **post-import health scan** (verify each
  new account, dial the exits).
- Country names/dial codes everywhere, CSV export, an `/onboarding` reading of progress, and a
  `TGSELL_TELEGRAM_FAKE` switch for driving the whole UI without a real account.

**Acceptance.** 245 tests at the time (1,098 now), the whole UI driven in a browser in both themes, and a first real
dry run against the operator's own data — which is what surfaced the two items below.

## What the first live test found — before a real automated run works

Recorded here because it is the honest gate on live automated selling (see SESSION.md §15):

1. **The connected-account session was wired wrong** — a run opened a blank `seller.session`
   instead of `vault/sellers/<phone>.session`, so it never used the connected account. **Fixed.**
2. **Inline buttons are driven on both sides.** `SellerSession.click` presses an inline
   button, and `price_sync` uses it: it clicks **Sell** after `/list` so TG-Lion's payout
   list actually arrives.

   *Superseded 2026-08-25 (see below).* That button is a **deep link**, not a callback, and
   Telethon will not follow one — the press did nothing and the sync read the menu as the
   answer. And the sell side no longer presses anything: `/sell` is the same door with a
   handle on it.
3. **The submission format (Q6) is ANSWERED** (SESSION.md §24, observed 2026-08-25; the wire
   format corrected in §97). Both bots take the number **as plain text rather than a button**,
   in **E.164 with the `+`**, then the **login code as a second message** — TG GET
   replies *"The code sent to number …"*, TG-Lion replies *"Account Received completed …"* with
   the price and the country wait time. Two corrections follow: TG-Lion's flow contains **no
   *Sell Account* button at all**, so the seed's `press` step should be dropped; and nothing yet
   sends the login code, so an automated run would stall after the number.

**Deferred credit is recognised (SESSION.md §19–20).** TG-Lion is not uniformly instant: its
per-country receipt (`Account Received completed … Country wait time: N hrs`) is parsed as a
quoted-with-deadline event, and the later `🎉 Congrats +<phone> Add <amount>$` message finalises the
pending sale — `verified_at` set, credit delta kept as a `SaleAdjustment` (B19). Wire it in via the
same reconcile path used for balances and listing.

**Safe mode now relocks itself around hand sales** (SESSION.md §18): the manual "Sell by hand"
drawer is a single "Record sale and sign out" button; a short, account-scoped release window opens
for the sign-out and re-locks the moment it finishes, so safe mode can stay on by default without
per-sale env surgery. *Superseded by* **D48**: neither the preview nor the start checks safe
mode any more. A confirmed live run opens the same account-scoped window a hand-sale does, one
account at a time, and shuts it after each — so the baseline never has to be off to sell, which
is what stops it being left off.

**All three are now closed** (SESSION.md §24–25): the seller session (1), inline buttons (2), and
the submission format (3), which was observed rather than inferred and the seeded dialogues
corrected to match — TG-Lion's phantom `press` step removed, `read_otp` added to both, since
neither had ever sent the login code both bots wait for.

**No code-level gate remains on an automated run.** What remains is operational: the SOCKS5 exit
rejects our credentials and nothing is verified. Safe mode and per-buyer `live_runs_enabled` stay
shut, and the first automated run should still be one account, watched, after a dry run — an
observed dialogue is a much better starting point than a guessed one, but it is not the same as
TG-Lion actually taking an account.

> *Corrected 2026-08-26.* That sentence was wrong in both directions, and the audit in
> SESSION.md §30 found out how.
>
> There **was** a code-level gate, and it was absolute: `live_runs_enabled` had no setter.
> `buyers.set_live_runs()` existed, no route called it, and every other write set it false —
> so it could only ever go False to False and an automated live run was unreachable through
> the product entirely. It is `PATCH /buyers/{key}` now, behind a typed confirmation on the
> Buyers page.
>
> And three code-level defects stood between a run and a completed sale: a reply about
> *someone else's* number classified as ours and opened the door (**D31**); safe mode
> refused only the sign-out, so a run handed over the number and the login code and then
> could not sign out — the exact deadlock **D29** exists to break; and a dry run was not dry
> (**D30**), which meant the mandatory rehearsal was itself a hand-over. All three are
> fixed and pinned by tests.

### What driving the bot found that reading the transcript could not — 2026-08-25

The seller account was reconnected and TG-Lion was worked directly: command menu opened, every
command sent, every menu button pressed. **TG-LioN showed no prices at all, from three faults
stacked on top of each other, and none of them made a sound.**

1. Its price command was `/start`, which returns the **account menu** — no `$` anywhere, so
   nothing parsed *and* nothing looked enough like a price to be flagged.
2. The sync then looked for a price button in that menu and found **`Sell Account`**, which is
   not *Sell*: it opens the sell dialogue. The bot answered `Send phone number` and waited for
   an account, and the sync read that as the price list.
3. Every line of the real list is `[🇺🇿]+998–UZ: 0.40$` — a **bracketed** flag, which after
   flag-stripping leaves `[]` in front of a pattern anchored on the `+`.

**Its buttons are deep links, not callbacks.** *Sell* is `t.me/TGLionAPI_bot?start=Prices`,
which is why every press shows in the chat as a bare `/start` and why typing `/start` gets a
different reply. Telethon will not follow a URL button, so the adapter now reads the payload out
and sends the command it stands for.

**NewOne had the mirror-image bug.** Its channel posts `+964 | Iraq | 2.00$ | 🇮🇶` — flag last,
where TG-Lion's channel puts the amount last — and the parser counted from the end instead of
finding the fields. It has no price *command*, so that was every price it had. The channel reader
also stopped at the newest post that parsed, which for a channel posting one country per message
meant one country.

Live result: **TG-LioN 184 countries, TG GET 182, NewOne 24, zero unreadable lines**, against 94
"unreadable" alerts before. `/sell` exists and the dialogue now opens with it; the 18-hour wait is
seeded; `This country is full` and the two-step password prompt are read.

**The lesson worth keeping.** All three faults were *silent* — no error, no exception, no alert.
Two of them were assumptions written into the seed from reading a chat log rather than from
driving the bot, and the transcript could not have shown either, because the operator had always
pressed the button. A price command answered with nothing that looks like a price is now an
**error**, which is the check that would have caught all three on day one.

**~~No UI drives a buyer reconcile.~~** Closed 2026-08-26. **Sales → Reconcile** takes a paste of
the buyer's own messages, previews what it *would* change — by running the real ingest inside a
savepoint and rolling it back, so the preview cannot drift from the commit — and then applies it.
Every runbook step that says "run a reconcile" is reachable without the CLI.

---

## P7 — Import repair and the conversation scan · ✅ **shipped 2026-08-27**

*Goal: make the import module tell the truth while it is running, and learn what an account is
made of without reading what it says.*

Ten gated phases, each stopping for approval, each with its own regression suite.

- **Phases 0–4, import repair.** A Phase 0 audit confirmed seven defects against the tree
  (`Reports/import_module.md`) before a line changed. Then: the operator's verify/proxy choices
  became facts on the run row rather than a task payload that dies with its task; fatal failures
  persist a status and an error instead of looking like an empty success; the post-import proxy
  check stopped dialling every exit in the database and now names only the ones that import
  used; live per-pair progress through the existing `progress` callback nobody had wired; and
  `GET /imports/active`, so a browser refresh re-attaches to a running import instead of
  orphaning it.
- **Phases 5–10, conversation scan.** A separate workflow by design — *an import must never fail
  because a scan failed*. Two tables that **cannot hold message content** (a test enforces it),
  a six-way classification, a durable per-account task where a second click is a `409` and a
  retry replaces its own rows, the drawer UI, an import opt-in gated on the account proving it
  signs in, and cancel/retry/CSV.

**Acceptance.** 1,098 tests. And three things that only running it for real could find: Telethon
dialling **direct** without `python-socks`; per-account proxy passwords collapsing into two rows;
and "sellable" being shown without "can actually be sold" beside it. All three fixed. See
[`TODO.md`](TODO.md) for what those fixes left open.

---

## Since the phases — refinements · 2026-08-28

*Shipped work that tunes P2–P6 rather than opening a new phase.*

- **Price sync split by source** (**D32**, **D33**): the near-real-time half of the price engine
  is now a 60-second *incremental* channel poll (`sync_price_channels`) — only posts newer than
  the last parsed one, a 180s overlap, a 120-message page — while the bot ask stays hourly
  (`sync_prices_all`). `SCHEDULER_EVERY_TICKS` dropped 120 → 40 so a minute-cadence job is
  actually reached.
- **Buyer books per connected account** (**D35**, **D36**): a new hourly `sync_buyer_books`
  mirrors each connected account's own balance, id, counts and rank with every buyer it has an
  *observed* route to; `buyer_balances` gained `account_id` and `seller_account_id` (migrations
  `a4f1c7e9d2b6`, `b5e2a1c8f3d7`). The Buyers screen reads them per account.
- **Account status every 5 minutes** (**D34**): `seller_health` tightened 15m → 5m, still only
  the operator's own durable accounts, never stock.
- **The channel parser reads TG-Lion's "no-plus" line** `62 | 🇮🇩 | Indonesia | 0.20$` — a dial
  code printed without a `+` — alongside the bracketed and leading-junk shapes already handled.
- **Two robustness fixes on the real exits:** verify now bounds the dial with a timeout so one
  hung exit cannot stall a whole import, and a conversation scan on a **revoked** session returns
  terminally instead of retrying three times (the `key is not registered` case, **[Q17]**).
- **UI simplifications:** Prices dropped the Held/Wanted demand columns and the *Held only*
  toggle; Inventory gained a **Dead** tab (quarantined + banned); the profile conversation drawer
  and the connect picker were reworked (**D37**). See [`UI-UX.md`](UI-UX.md).

## Since the phases — the buyer record · 2026-08-29

*Also a refinement of P2–P6 rather than a phase: the evidence layer the next features read.*

- **Known price channels attach themselves** (**D38**): the seeds carry each buyer's channel by
  its bare id; a connected account's scan attaches any it follows, audited, and never guesses
  from a title. A never-pinned buyer gains its id from an exact `@handle`.
- **The buyer record** (**D39**): ninety days of every buyer bot's conversation with each
  connected account (`buyer_messages`, annotated sold · received · frozen …) and every post of
  the buyers' price channels (`buyer_channel_posts`, with the parsed prices; those prices also
  run back into `buyer_price_history` under their posted dates). Read on connect by
  `seller_history_sync`, topped up six-hourly by `sync_buyer_history`, paged back to the window
  floor when a chat is busier than one read, and left behind by every channel pass of the price
  sync. Migration `d9a4c2e7b1f3`.
- **On the profile**: a fourth connect stage, a card that says which buyers an account reaches
  and how much is on record, a *Buyer history* tab. The parser reads NewOne's `3.10` lines.
- **First live run** (2026-08-29, the operator's restart): 6,389 messages and 633 posts across
  two accounts in under a minute, 431 of them a buyer saying *sold*.

**Still a placeholder:** `reconcile_all` runs on its 6-hour schedule and mirrors each buyer's
*balances and counts* (**D24**), but it is not yet sale-**event** reconciliation — matching a
buyer's own per-account confirmations back to individual offers. The record now holds those
confirmations with their real dates; the ingest has to learn to use them. Tracked in
[`TODO.md`](TODO.md).

---

## Since the phases — the automated path sells · 2026-09-02

Twelve sessions (§106–§117) between the buyer record and the first automated sale. **P3's
acceptance criterion — a live run of one account, watched — is met**, seventeen times over,
against real buyers, for $8.20 (recounted from the database in §130).

**What was actually in the way.** Not the gate. `otp_attempts=3, otp_received=0` on every
offer: the run read the login code with a live update listener alone, three times, while the
hand-sale beside it had always asked the account's own Telegram service chat first. With the
exit resetting the connection every few seconds the push never arrived, and the code sat in the
chat the whole time. The run now reads the chat first and after every miss, and says which of
three things happened when there genuinely is no code (**D50**).

**The rest, in one line each.**

| | |
|---|---|
| **Site Settings** (§106) | Seven values that needed a file edit and a restart become switches, stored in the `settings` table behind an allow-list, audited on change. Safe mode among them |
| **The feed tells the truth** (§111–§113) | A sale reconstructed from a buyer's own chat stopped being reported as work owed (168 false criticals); quarantine is counted in numbers everywhere; and both the quarantine and a dead task can be cleared without deleting anything |
| **Exit retirement** (§112, **D52**) | 97 accounts sat beside 254 exit rows and the sweep dialled all of them — 6 min 18 s, the app answering in 7.9 s. `retired_at` takes the leftovers out of service without deleting a row that holds a sealed credential |
| **One timestamp formatter** (§114) | `iso_millis` serves both the database and the wire. The guard written to enforce fixed-width timestamps had never fired for a `response_model` route, which is nearly all of them |
| **One selling dialog** (§115, **D53**) | Three surfaces became one. The typed buyer name stays; the *Dry run* button goes, because it was never a gate. The checklist drops to five steps |
| **The console holds still** (§116) | The timeline is bounded and scrolls; a settled account reads *Signed out · session deleted*; the login-code hold has a 0.5 s floor (**D51**) |
| **One reset per conversation** (§117, **D49**) | TG GET's `/start` is a reset, and a reset is worth doing once per run rather than once per number |
| **CI** (§110) | The `server` job went from 23 minutes back to 7. Not a new test — a patient wait spinning in real time against a fake with no clock |

**Still open, and named honestly.** NewOne remains read-and-assist (**[Q13]**); BOT - STAR
and NewOne rehearse nothing; and the two security items blocked on the operator — the
git-history purge and the passphrase rotation — are unchanged. See [`TODO.md`](TODO.md).

*NewOne stopped being read-and-assist on 2026-10-04 (§272 built the selling half, §274 verified
it, §275 gave the switch a handle and the operator turned it on). **[Q13]** is closed. It has
still never completed an automated sale — the rehearsal and the first watched sale are the next
step, and three of the buyer's four order requirements are read and not yet enforced
(**[Q19]**).*

*The worker's serial queue used to be on that list, against §4 of ARCHITECTURE's promise of
4–8 wide. §148 made verification four wide and **D74** (§204) replaced the batch with lanes,
because the batch fixed the throughput and left the thing that was actually costing the
operator: an import and a selling run could not overlap in either direction.*

## Since the phases — the workflows close their own loops · 2026-09-15

Nine sections (§220–§228) with one theme: **work that used to stop and wait for a person now
finishes on its own**, and the things that cannot safely be automated are the only things that
ask. Every one was found by measuring this installation rather than by reading a checklist — the
audit log said where the operator's 647 actions actually went.

* **The cloud-password path runs end to end** (§222). `twofa_sweep` is the step that was
  missing: `locked_2fa` → Telegram's seven days → **2FA Waiting** → asked again on the day →
  **Active Stock**, re-verified. Five accounts here had never been started down it, and then
  collected 32 clicks across 19 accounts once they were.
* **A *Waiting* fate always carries a date** (§220, **D81**). Without one it was invisible to the
  only job that releases it — the most permanent fate in the system, reachable from a one-click
  button. *2FA* and *Waiting* became one tab.
* **A bad number does not stop a batch** (§223, **D82**). The breaker now asks *whose* failure it
  was; a run over 500 numbers finishes.
* **A run signs out our device and nobody else's** (§227, **D83**).
* **Work that dies gets an answer** (§224) and **the database is asked nightly whether it still
  agrees with itself** (§225).
* **The edges are harder** (§226) and **`GET /state`** says how the installation is in one
  document (§228).

The reasoning for all of it, and for what was deliberately *not* built, is in
[`ASSESSMENT.md`](ASSESSMENT.md).

## Since the phases — Account Lab through the exit · 2026-10-20

Reviewed end to end, then rebuilt the same day (`docs/TODO.md`, T1–T5; **D94**). One exit for the
GUI and every dial; no launch around it; *Close* that ends one account's Telegram; search over every
account; and one-click *Open* — a port per account kept for good (the proxy prompt once), the
*connected through the exit* light, the code onto the clipboard as it arrives, the APK only when
missing or older. Next is the operator's list; the P2 proposals wait on it (batch open, signing the
GUI session out, a default filter).

## Since the phases — the UI redesign · 2026-11-04

One neutral design system on every screen, held by a contrast check and a style gate (**D96**,
superseding D47); Frozen and Banned as one Inventory tab; one line of copy per control, and the
explanations in tooltips; Settings and Audits & Logs pinned to the rail's foot. Frontend only.
Windowed tables (plan Task 30) wait for a page that needs them.

## Since the phases — the gate, the pins and the record · 2026-11-01 → 2026-11-09

The 2026-11-01 repository review (`docs/REVIEW-2026-11-01.md`) found the suite cut by 88 %,
the audit step unable to fail, the secret gate looking only at HEAD and the Actions allowance
spent on double runs; its first phase is done: one run per ref, blocking `pip-audit` and `npm
audit`, Dependabot weekly, `scripts/check.py` as the one gate on a desk, a PR template, the
root `SECURITY.md`. The 2026-11-03 alignment pass closed 60 defects with 122 tests; the UI
redesign (D96) followed on 2026-11-04; the 2026-11-08 dependency groups (Python, Vite 8 /
TypeScript 7, Electron 45) were verified locally and merged. On 2026-11-09 the documents were
brought back to the code — the counts, the versions, the routes and tables nobody had written
down, the template that had gone missing — and the tree lost its stale generated commit ledger.
The same evening, on a second machine (*Combosoft*): BOT - STAR's price list, unread since its
`/cap` changed shape, read again; NodeMaven's two gateway doors dialled without a choice; one
proxy account made the default (**D97**); a proxy account with no balance said in the bell and
at an import; and the launcher's installs made `npm ci`, so a start no longer rewrites the
lockfile.

## Since the phases — Saba Center, Hub fleet, AI & self-update · 2026-11-12 → 2026-11-29

- **Gateway sign-in & Saba Center rebrand (D112–D124, 2026-11-12–13):** identity moved to `sabamobela.com` / `center.sabamobela.com`, red neutral token palette with Archivo titles (**D117**), recovery key + per-person screen PIN (**D80**), **Account Lab** & **App settings** (**D123**), one topbar close control (**D124**).
- **Hosted server & Hub fleet (`app/hub/`, D125–D236, 2026-11-18–25):** Docker deployment (`center.sabamobela.com` + `hub.sabamobela.com` on PostgreSQL 18 w/ RLS across `h001`–`h014`), two-step & browser PKCE/DPoP sign-in (**D207**, **D208**, **D210**), reverse tunnels removed (**D219**), `client-desktop/` (*Saba MoBeLa Desktop* **D225**), sealed delivery/lease/kill-switch/daily-anchor fleet (**D220–D235**), AI Assistant + Remote MCP (**D221**, **D233**), and server-only feature split (`onAServer.ts`, **D236**).
- **Windows Electron installer & self-update (D180, D237–D247, `v0.2.0`–`v0.2.3`):** signed/verified CI artifact pipeline (`windows-desktop.yml`), Electron fuses (**D240**), and automatic self-update from `v0.2.3+` (**D247**).
- **2026-11-29 reliability, selling & UI upgrades (PRs #142–#147):** buyer-history FloodWait/busy deferral + Imports copy-completion guard + hub job lane wiring (`11f5e43e`), immediate removal for held 2FA passwords & cross-computer hub offer marks + multi-select Inventory filters & `GET /accounts/facets` (`bbd2c4d5`), redesigned Live Runs & fast SSE streaming AI Assistant (`POST /api/v1/ai/ask/stream`, `734ade45`), Inventory column-header filtering + single unified footer (`56f83cf1`), and hairline sidebar dividers (`c8992f8c`). CI skipped Python `pytest` and `client-desktop` tests after `380aad73` until `a648b248` restored them the same day.
- **0.2.4 on `dev` (2026-11-29, afternoon):** the data folder becomes `%LOCALAPPDATA%\Saba Center`, moved whole from `TG Sell Automations` at first start with stored paths rewritten (**D251**), and a held cloud password is removed at once again (the verification task no longer counts as *another task*).
- **The server closed; local mode (D261, 2026-12-22):** the one server behind `center`, `hub` and `sabamobela.com` was switched off over a bill, with a server from another provider planned and no date. Until then the project runs from source on a PC: `start.bat` gained **local mode** — a PC checks its own sign-ins while the gateway gives no answer — and a first start that shows what it is doing, mends a start that was cut short, is not held by a click, and does not take another program on its port for the app. Next: the new server and the old one's data (`docs/OPERATIONS.md` §13), then `0.2.4`'s release (`todo.md` §41).

## Later, only when a real need appears

| Trigger | Then build |
|---------|-----------|
| A fourth or fifth buyer | Nothing — a form, a marker set, a dry run (**D23**) |
| A buyer publishes a sell-side API | A third adapter behind the same port |
| Cost data arrives (**[Q1]**) | Margin reporting, per-country profitability |
| ~~The 113 locked accounts are worth unlocking~~ | ~~A clear-2FA workflow~~ — built 2026-09-05 (**D59**): Telegram's seven-day reset from the drawer, the account waiting with the date and coming back on its own |
| A second person needs access | Roles, login, TLS — the seam exists |
| Stock exceeds a few thousand | Postgres, a separate worker process |
| Stock is reliable enough that runs are routine **and** sales are being lost overnight | The **schedule page** the operator asked for on 2026-09-11 — researched and written up in [`TODO.md`](TODO.md), nothing decided. One object, three triggers (a time · a country reopening · a price at or above a figure), consent bounded and armed once, and the confirm token still minted and spent at fire time so **D48** is not weakened. Not before the stock is worth scheduling: 1 sellable of 2,292 the day it was asked |

---

## What should NOT be built

The most valuable section here. Each line is something that would sound reasonable in a
planning meeting and would be waste.

| Not this | Because |
|----------|---------|
| A registrator, number purchasing, captcha solving, fingerprint generation | It exists, it is a separate concern, and this app starts at a finished pair — even though TG-Lion's API would make it easy (**D1**) |
| Celery / Redis / RabbitMQ | One operator, one machine, sequential conversations. A leased tasks table gives durability and resume with nothing to install |
| Kubernetes | One copy on a PC, one on a server; nothing to orchestrate |
| ~~Docker Compose, a deploy pipeline~~ | **Taken up on 2026-11-18 for the server's copy only (D125)**: `Dockerfile`, `deploy/`. On a Windows desktop `start.bat` is still the deployment |
| Microservices, or splitting selling from inventory | They share the account lease, the vault and the transaction boundary; splitting them puts a distributed transaction around an irreversible operation |
| Event sourcing, CQRS | `account_events` + `audit_events` give the history; the framework costs more than it returns |
| GraphQL | Eight screens, known queries |
| An ML or fuzzy classifier | Regex markers are auditable, testable and explainable to the person whose account was destroyed. "The model was 0.87 confident" is not a defence |
| A headless browser to drive the mini app | `requestWebView` + `httpx` is smaller, faster and less fragile (**D20**) |
| Automating the mini app *before* the capture | Driving an undocumented API blind next to a `log_out()` is the exact combination this design prevents |
| SSO, a generic RBAC matrix | Team identity lives on `sabamobela.com` (**D115**, **D185**, **D210**); authorization uses **22** verb-named permission keys (`services/permissions.py`) rather than an arbitrary nouns × verbs grid. |
| A generic plugin system for buyers | Buyers are rows: transport, commands, dialogue, markers, prices |
| Hosted error tracking | Traces carry phone numbers and buyer text (**T4**) |
| A public open webhook/feed for raw inventory | External endpoints are strictly authenticated (`center.sabamobela.com`, `hub.sabamobela.com`) and optional server-only anchor webhooks (`TGSELL_HUB_ANCHOR_WEBHOOK`) emit chain hashes only |
| Auto-retry of failed offers | Each retry spends an OTP and can double-sell. Retries are an operator decision |
| Bulk sign-out, "clean up dead accounts", any destructive bulk action | There must be exactly one path that loses an account |
| Importing `Privious_AC` (451 pairs) | Dormant credentials, zero revenue, maximum blast radius |
| Gaming buyer VIP/leaderboard programmes | Record the tier; do not build strategy around a counterparty's incentive scheme |
| Charts beyond the four that answer a decision | Dashboards nobody acts on are maintenance with no return. The fourth (2026-09-05, **D58**) is a country's price over time against what was paid there — it answers *is this country still worth selling into, and to whom* |
| i18n | One operator, one language. The requirement is UTF-8 correctness (**V6**), which is not the same thing |

**Build the seam, not the feature:** a second worker process, Postgres, remote access,
cost/margin reporting, a sell-side buyer API. (Roles were the first seam to be cashed in, on
2026-09-05; clear-2FA the second, the same day, once the Waiting rows showed it was stock and
not an edge case.) Each is one adapter or one column away, and none earns its keep on day one.
