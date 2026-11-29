# Analysis

What the inherited documentation gets right, where it contradicts itself or the evidence,
what nobody wrote down, and what is still unknown.

**Method.** All four audit reports read in full. The `.json` sidecars and `.session`
databases in `D:\SB Pro\TG AC - Session & Json` (31 pairs) and `Accounts files` (5 stems)
parsed directly. The audit's own arithmetic re-added. The buyer screenshot `ref image.PNG`
read. The TG-Lion API documentation and the public @TGLion_API channel fetched. The
predecessor codebase (`D:\Saba Mobela working`) is **not on this machine**, so every
statement about its code is the audit's, not mine — a gap that is itself a finding (**Q3**).

---

## 1. Verdict on each inherited document

| Document | Quality | Disposition |
|----------|:-------:|-------------|
| `00_README.md` | Good | **Retired as the repo readme** — it is an audit cover page. Frozen at `audit/2026-08-23/00_overview.md`; the root [`README.md`](../README.md) replaces it. |
| `01_account_lifecycle.md` | **Best of the set** | Preserved as reference. Domain content → [`PRODUCT.md`](PRODUCT.md); file-format content → [`MIGRATION.md`](MIGRATION.md). One factual error (**C4**). |
| `02_data_audit.md` | Accurate, perishable | **Should never have been Markdown.** Every number rots. Replaced by generated views; kept frozen as the migration baseline. |
| `03_selling_system.md` | Good, one critical ambiguity | **The primary spec of the domain**, rebuilt as [`WORKFLOWS.md`](WORKFLOWS.md). Carries the conflated-clients problem (**C5**). |
| `04_findings_risks.md` | Strong | **Kept and acted on** — every F and R has an owner in §7. |

**What the set does well:** it documents the destructive step honestly, in the same sentence
as its mitigation; the atomic file discipline is precise enough to reimplement; the
classification ordering rationale (duplicate before failed, and *why*) is the single most
valuable paragraph inherited; risks are named with evidence rather than generically.

**What it does badly:** counts and money are hand-typed into prose; there is no cost side, so
profitability is unknowable; `status` answers two questions at once and the folder layout
holds a third copy of the same state; the documented safety defaults are not the live ones;
and there is no runbook — the dry-run ritual survives only as recommendation 5 inside a
findings report.

**What it never mentions at all:** that buyers publish prices. Which is where the money is.

---

## 2. Conflicts, and the chosen resolution

### C1 — Dry-run: documented default vs live value

`00` and `03 §2` say selling defaults to a dry run; `02 §5` shows `selling_dry_run = false`
while its own *Meaning* column still claims "Dry-run default". The safest-sounding claim in
the documentation is false in the running system.

**Resolution.** Safety stops being a config value. A live run requires (a) per-buyer
enablement earned by a reviewed dry-run transcript under the current rules, and (b) a
server-issued confirmation token naming the exact accounts. `dry_run` is an explicit per-run
argument with no global default.

### C2 — Batch limit: documented cap vs `sell_all`

`00`/`03` present `selling_batch_limit = 1` as a safety mechanism; `02 §5` calls it legacy
because the GUI ships `sell_all`, and `03 §3.5` confirms the dialog sends the whole offerable
set. The cap is inoperative.

**Resolution.** Explicit `limit` per run, small default, typed confirmation above a
threshold. "Sell everything" stays possible; it is never the accidental option.

### C3 — Status vocabulary vs actual data

`01 §5` defines the vocabulary; `02 §1.1` reports `adopted` as a *status* (it is a
`reg_outcome`) and `02 §1.2` reports 7 `Free` accounts inside `2fa/` (**F7**). Nothing
validates the field.

**Resolution.** Two constrained enums — `liveness` and `availability` — plus a one-time
legacy mapping ([`MIGRATION.md`](MIGRATION.md#4-status-mapping)).

### C4 — The `proxy` field is documented with the wrong shape

`01 §6` shows an object. **Verified: all 31 sidecars carry a six-element array**
`[2, "<host>", 1000, true, "<user>", "<pass>"]` — the PySocks/Telethon tuple
`(type, addr, port, rdns, user, pass)`, type `2` = SOCKS5. Code written from the document
would fail on every account.

**Resolution.** A typed `Proxy` value object with a tolerant parser, tested against a real
sidecar fixture.

### C5 — Two Telegram clients described as one

`03 §5.2`: *"open the client as the seller with the account's device fingerprint and proxy"*.
Those are two identities. The seller sends the command; the account being sold owns the
fingerprint, the proxy and the incoming login code.

**Resolution.** Two explicit clients — a long-lived seller client and a short-lived leased
account client per offer. The exact dialogue remains **[Q6]**, and it blocks live selling.

### C6 — Counts mix their units

`02 §1.2`: "113 pairs (113 `.session` + 128 `.json`)", followed by status counts summing to
128 in a row whose *Pairs* cell says 113. Both numbers are right; the row is not.

**Resolution.** Counts are generated and always state their unit.

### C7 — 72 sales vs 29 archived pairs

`02 §3.4` explains the gap with `Privious_AC`, while `02 §1.5` says that archive is not part
of the pipeline and never claims it holds sold pairs. The explanation is plausible and
unverified; the conclusion ("trust the ledgers") is right regardless.

**Resolution.** Keep the conclusion, drop the reasoning, and make reconciliation a nightly
job reporting both directions — now including each **buyer's own figures** (**N12**).

### C8 — A config date hides the money

`selling_sold_since = 2026-08-23` is a global cut-off for the Sold view.

**Resolution.** An explicit, always-visible date range with "all time" one click away.

### C9 — "107 sellable" is asserted, not tested

`00` calls all 107 sellable; `03 §11` records failures for accounts whose `twoFA` is set
without a stored password.

**Resolution.** `sellable` = proved sign-in, not held, not sold. Whether a *given buyer* will
take it is computed per buyer and enforced by pre-flight (**B14**).

### C10 — The price channel supplied for NewOne belongs to TG-Lion

The notes give `https://t.me/TGLion_API` as NewOne Receiver's price channel. **Verified:**
that channel is *"TG-Lion — We buy from you"*, ~210K subscribers, tied to `@TGLionAPI_bot` —
a **competitor**, whose latest post threatens to shut a rival bot down. NewOne's own channel
is the 📢 Channel button in its bot (invite `https://t.me/+MiVkVkSFEgxiZjlk`).

**Resolution.** TG-Lion's channel becomes TG-Lion's price feed. NewOne's channel is **[Q5]** —
one click in the bot settles it. A feed is attached to a buyer by **channel id**, never by a
link pasted from memory.

### C11 — Three buyers or four?

The first note said four connected bots; the second says three, "in future we will add
more". The screenshot shows four chats: TG-Lion, TG GET, **BOT - STAR**, NewOne. The audit
records `@STTAR1_BOT` as configured but never used (**F6**).

**Resolution (2026-08-25), superseded 2026-09-01.** It read **three active buyers plus one
dormant** — BOT - STAR existed as an inactive buyer row with no markers and no live-run
enablement, so reviving it was a form, not a migration.

It was revived, and by a migration over data rather than a form: §100 read its protocol off
**1,673 real messages** already on record and `a7f3c81e40d2` installed the markers, the
dialogue, the sign-out requirement and the twelve-hour window. **Four active buyers.** The
decision the finding produced held — what changed was a row, not a class — and the correction
worth keeping is that the *evidence* was sitting unread in the buyer record the whole time.

---

## 3. Verified against the evidence

| # | Finding |
|---|---------|
| **V1** | 31 complete pairs in `TG AC - Session & Json`; integrity clean; all `status: Free`; 24 `registered` + 7 `adopted`; provider `durianrcs.com` for all 31; **`twoFA` empty on all 31**. Countries es 7, cu 5, fj 5, gb 3, sy 3, cv 2 and six singles — all valid ISO, so the numeric-country problem (**F3**) is not universal. |
| **V2** | `.session` files are SQLite, Telethon schema **version 8**, tables `version/sessions/entities/sent_files/update_state`, one row with `dc_id=4`, `149.154.167.92:443` and a **256-byte auth key**. That is the whole credential, portable to any MTProto client. |
| **V3** | The sidecar has **exactly 37 keys, identical across all 31 files** — a stable schema matching `01 §6` field for field except **C4**. |
| **V4** | All 31 proxies are SOCKS5 on **port 1000** with one credential shape: a single upstream provider for the entire stock. **R5** (concentration risk) is fact, not hypothesis. |
| **V5** | `api_id` is **6** (24 accounts) or **4** (7) — the well-known official application ids, not per-account ids. Flood limits and reputation are shared globally; retry policy must assume `FloodWait` is common and not an account-level signal. |
| **V6** | Sidecar names contain non-ASCII (`Custódio`, `Sá`). UTF-8 must be explicit end to end. |
| **V7** | **`Accounts files/` is a deliberately messy sample:** 5 stems — 3 complete pairs (`2385912118`, `4915224256996`, `963992400915`), **1 orphan `.session`** (`34643850914`), **1 orphan `.json`** (`34696370814`) — and **all five phones already exist** in the other folder. It exercises duplicate detection, orphan quarantine and orphan **auto-resolution** in a single import. It is now the P0 acceptance fixture. |
| **V8** | The screenshot confirms the seller identity end to end: `Md. Rakib`, id **1425822773**, matching `seller.json` in the audit; joined NewOne **23 Aug 2026**, Level 0, balances all $0.00. |
| **V9** | @TGLion_API is real, ~**210,000 subscribers**, posts prices as `+7 \| 🇷🇺 \| Russia \| 1.4$`, runs a VIP leaderboard with cash gifts, and its most recent post threatens to shut down a competitor. Counterparties here are both a price source and a risk. |
| **V10** | TG-Lion's published HTTP API is **supply-side** (buy numbers, fetch codes, check balance) with **no sell endpoint** — and the operator reports it does not work properly. It is **out of the plan entirely** (**D25**); selling and prices come from the chat and the channel. |
| **V11** | Telethon's GitHub repo was archived 2026-02-21 with the notice *"Moved to codeberg.org/Lonami/Telethon"*; on Codeberg it is alive — 1.44.0 (2026-06-15), last commit 2026-08-23 ("update to layer 229"), self-described as maintenance mode. Pyrogram is unmaintained; Kurigram is its live fork. |

The audit's arithmetic checks out where checkable: 62+14+13+1 = 90 Get2 offers; 42+20 = 62
sold; $28.48+$11.24 = $39.72; 10+1+2 = 13 TG-Lion offers; 74+32+1 = 107; 49+56+1+1 = 107;
113+15 = 128. One tell that the numbers were typed rather than generated: the country list in
`02 §1.1` is unsorted (`gb 16` printed after several counts of 5).

---

## 4. What nobody wrote down

| # | Missing | Why it matters |
|---|---------|----------------|
| **M1** | **Cost per account** (activation, captcha, proxy share) | No margin, no answer to "is this country worth registering", no way to judge a $0.40 buyer. One integer column. |
| **M2** | **How money actually arrives** | Partly answered by the NewOne mini app: it accrues as *pending*, becomes *balance*, and is withdrawn. Withdrawal mechanics remain **[Q2]**. |
| **M3** | **Verification / clawback semantics** | Sales carry an auto-verify deadline; TG GET publishes verified vs unverified counts. What a rejection does to the money is unstated (**[Q14]**). |
| **M4** | **Marker strings and sell commands** in the old `config.json` | They *are* the classifier and the entry command for TG GET, and exist nowhere else (**[Q3]**). |
| **M5** | **The old `settings/` tree** | Needed to migrate buyers, seller and ledgers. |
| **M6** | **The buyer dialogue, verbatim** | See **C5**/**[Q6]** — one saved transcript per buyer settles it. |
| **M7** | **Why 34 accounts sit in `keep/`** | A policy in someone's head. Encode it as a reason field. |
| **M8** | **Proxy sourcing and rotation** | One provider, one port, for the whole stock (**V4**). |
| **M9** | **Inventory decay rate** | Accounts get banned over time; nobody measures how fast, so "sell within N days" has no N. The verification sweep produces it almost for free. |
| **M10** | **Counterparty exposure policy** | No limit on unverified sales outstanding with one buyer — and one buyer publicly threatens rivals (**V9**). |
| **M11** | **Whether resetting other authorizations is allowed** (`blocked`) | Decided 2026-09-05: yes, before the hand-over and never after (**D57**). |
| **M12** | **Late confirmations** | A bot that confirms after a run ends leaves the sale in the chat and not in the app. |
| **M13** | **Price history** | Nothing has ever recorded what a buyer paid last week, so a payout cut is invisible until the totals look wrong. |

---

## 5. Open questions

Blocking items marked. Everything else has a stated default, so a wrong assumption is visible
rather than buried.

| # | Question | Blocks | Default if unanswered |
|---|----------|:------:|------------------------|
| **Q1** | What does one account cost to produce? | P1 | `cost_cents` exists, left null; margin reporting deferred. |
| **Q2** | Withdrawal mechanics per buyer — minimums, fees, timing, destination? **Partly answered 2026-08-25 for TG-Lion:** `/withdraw` (or the *Payout money* button) answers `Select the network to pull:` with **TRC-20 \| TRX** and **BEP-20 \| USDT**, over the current balance. What it asks for after the network — address, amount, minimum, confirmation — is **not** captured, and no payout was made to find out. | P3 | Mirror balance/pending/income only; no payout tracking. |
| **Q3** | ~~The old `config.json`~~ — **closed**. TG GET has **no sell command at all** (`/start` answers *"To start, send the default account"*). **Corrected 2026-08-25:** TG-Lion *does* have `/sell` — it is the second entry in the bot's own command menu, which nobody had opened. The earlier claim that it sold only through a `Sell Account` button came from the chat history, where the operator had always used the button; absence from a transcript is not absence from the bot. | — | Markers built from the captured corpus in `tests/fixtures/`. |
| **Q4** | ~~TG-Lion API price direction~~ — **closed 2026-08-24**: the operator reports the API does not work properly, so it is out of the plan entirely (**D25**). Payout comes from `/list` and the channel. | — | Closed. |
| **Q5** | ~~NewOne's real price channel~~ — **closed**: `t.me/+MiVkVkSFEgxiZjlk`, confirmed in the bot's own bio. | — | Closed. |
| **Q6** | **Closed 2026-08-25, corrected 2026-09-01.** Both bots take the number **as plain text rather than a button or a command** — in **E.164, with the `+`** — then the **login code as a second message**. TG-Lion: `/sell` → `Send phone number ⌕ Prices` → `+18733740378` → `84316` → `Account Received completed-[ 🇺🇸 ] … Sell price: 0.20 USD … Country wait time: 18 hrs`. Two further replies stop a sale before it starts and are now read: `This country is full` and `[⚠️]-Send Password [two-step]`. **The correction:** this row said "the **bare** number as plain text", meaning *text rather than a button* — and the code read "bare" as *without the plus* and sent the stored identity. TG GET refused it in as many words (`❌ … not a phone number … Number : 5592981390291`, §97). The capture above always showed the `+`. | — | Closed. A rehearsal was never a gate and is no longer policy either (**D53**): what lifts a live block is the buyer's own `live_runs_enabled` switch. |
| **Q7** | Import the legacy `2fa/` (113) and `Privious_AC` (451)? | P1 | Import `2fa` as `locked_2fa`; leave `Privious_AC` offline and encrypted (**R6**). |
| **Q8** | Will the registrator keep writing to its own folders? | P0 | Yes — watch a read-only inbox and copy; never mutate that tree. |
| **Q9** | Retention for revoked sessions and archives? | P1 | 30 days for revoked sessions; sidecars forever. |
| **Q10** | May the app reset an account's other authorizations to clear `blocked`? | P2 | Revisited 2026-09-05 (**D57**): **yes, before the hand-over**, from the account's own connection, and never after one. `blocked` itself is not cleared — by then the buyer's login is one of the others. |
| **Q11** | Do any buyers require profile edits before purchase? | P4 | **Closed 2026-09-10 (D68, B37):** *Clear all data* (`scrub_account`) strips profile fields/chats; **2026-11-29 (`bbd2c4d5`)** adds immediate held-2FA removal. Custom profile edits remain out of scope. |
| **Q12** | One seller account or several? | P0 | **Answered:** several supported; one (`@Mdrakib5561`) in use. |
| **Q13** | ~~**May we capture the NewOne mini app's network calls once**, to automate it properly?~~ **Closed 2026-09-09.** Read from the operator's own browser with no sale spent: their app ships its whole API in one bundle. Backend `numbernewone.com/api/v2`, `POST /auth/twa/authenticate` with Telegram's `init_data`, thirty-three endpoints, and the order book. Written up in [`capture/newone-miniapp.md`](capture/newone-miniapp.md); **prices now come from `GET /orders`** and the app authenticates with a blob Telethon mints. | — | **Closed 2026-10-04 (D93):** automated mini-app selling & settlement are active. |
| **Q14** | What happens when a sale is rejected, or *pending* never clears? | P3 | Recorded and surfaced; no financial consequence modelled; TG GET's counts used as early warning. |
| **Q15** | ~~NewOne's channel posts a price, then quote-replies it with a status — `Open`, `Open again`, `Risk control active for this country`. What is the full vocabulary, and does *Risk control* mean *stop offering*?~~ **Answered 2026-09-09, from the app rather than the channel:** every order row carries `high_freeze_risk`, and one country was flagged (UA). The status words were the channel's prose for it. The price pass reports the flagged countries; routing does not yet act on it. | P4 | Closed. The flag is read; acting on it is owed. |
| **Q16** | TG-Lion's channel says a spam-rejected account can be recovered from *More → Record buy and sell* for **7 days**, after which it is deleted. Is a recovered account sellable again, and does our `rejected` verdict need a recovery deadline beside it? | P4 | `rejected` is terminal in our books. Nothing tracks the 7-day window. |


---

## 6. Findings this analysis adds

| # | Finding | Severity |
|---|---------|:--------:|
| **N1** | **Buyers are identified by `@handle`.** Handles are re-registerable after a bot is deleted, and this system hands login codes to whatever answers. Pin the resolved peer id (**B13**). | **High** |
| **N2** | **Safety rests on config values that do not hold** (**C1**, **C2**). It must be enforced by the server at run time. | **High** |
| **N3** | **No crash recovery.** Nothing describes what happens if the process dies between the archive copy and `log_out()`, or after a sale but before the ledger write. | **High** |
| **N4** | **Rules are unversioned.** A verdict is only meaningful relative to the markers and dialogue in force when it was made. | Medium |
| **N5** | **All accounts share official `api_id` 6/4** (**V5**). Flood limits are a shared resource. | Medium |
| **N6** | **No decay measurement** (**M9**) — the one metric that would change purchasing decisions. | Medium |
| **N7** | **`gevent` + Telethon** in the predecessor: monkey-patching under an asyncio client. Not carried forward. | Low (avoided) |
| **N8** | **A live API key was supplied in a plaintext `.txt` in this repo.** Now gitignored and absent from every document — **rotate it**. | **High** |
| **N9** | **Buyers were never priced.** `/list`, `/cap` and a 210K-subscriber channel publish exactly what each pays, and none of it has ever been recorded. Published prices span **$0.40–$1.40** against a **$0.63** achieved average: the largest recoverable number in this analysis. | **High** |
| **N10** | **TG-Lion sits on both sides of the market** — the same vendor sells numbers and buys accounts. Relevant when judging its published prices and its capacity claims, even now that its API is out of the plan (**D25**). | Medium |
| **N11** | **One buyer is a mini app, not a chat bot.** NewOne has balances, orders and levels, and its sell flow is a web app with an undocumented backend. The transport model must be plural from day one, and that buyer must not be automated blind (**D20**). **The plural transport exists as of 2026-09-09** — `infra/miniapp/` beside `infra/telegram/` — and the backend is no longer undocumented (**[Q13]**). | **High** |
| **N12** | **TG GET publishes a free reconciliation feed** — `ID: 1425822773 ✅ Verified accounts: 27 ❌ Un…` — the first independent check this operation has ever had on its own numbers. | Medium |
| **N13** | **Counterparties are hostile to each other** (**V9**) and hold your money in *pending*. Exposure per buyer should have a limit (**M10**). | Medium |
| **N14** | **Seven of the 31 accounts in the delivery folder had already been sold** to TG-Lion the same day ($6.60 credited), and an eighth was rejected as `Freeze … No Add`. They imported as fresh inventory because nothing reconciles a folder against the buyer's own history. **26% of what looked like sellable stock was already spent.** | **High** |
| **N15** | **An orphan sidecar is the signature of a completed sale, not a broken file.** `log_out()` deletes the `.session` and leaves the `.json` — which is exactly what `34696370814.json` is (sold to TG-Lion for $1 at 12:23). The audit's 15 orphan sidecars (**F1**) are likely the same. Quarantine must consult the ledger before calling an artefact broken. | **High** |
| **N16** | **Signing out is what makes a buyer pay** (**B7b**). Three observed submissions went unverified because our session was still live. | **High** |
| **N17** | **TG-Lion publishes capacity inside the price list** (`→ Full`), and both prices and Full-status **moved within one day**. A nightly poll would have been wrong by lunchtime. | Medium |
| **N18** | **`Freeze … No Add` is a rejection verdict absent from the inherited audit.** Without a marker it falls through to `unknown`. | Medium |
| **N19** | **A marker matches words; only the phone number says whose sale it was.** Both bots confirm accounts unprompted, so an unrelated `Congrats +<other> Add 1$` in our await window classified as our sale and destroyed the wrong credential. The guard existed for receipts and not for markers (**D31**). | **High** |
| **N20** | **A dry run handed the account over.** The interpreter never learned a run was dry, so it sent the number and the login code; only settlement was skipped. The mandatory rehearsal was itself a way to lose stock (**D30**). | **High** |
| **N21** | **Safe mode guarded the sign-out and not the hand-over.** A live run under safe mode gave the buyer a working credential and was then refused at the door — reintroducing the **D29** deadlock through the safety overlay. | **High** |
| **N22** | **A capability with no control is not a feature.** `set_live_runs`, the transcript endpoint, marker retirement, offer settle, `PATCH /accounts`, `pin-peer`, review, alert-acknowledge, sale adjust and verify, and both reconcile routes were all implemented, tested and reachable by nothing. Automated selling was gated behind a switch that could only be turned off. | **High** |
| **N23** | **A transient failure treated as permanent.** A locked vault burned three retries in seven seconds and marked 31 verifications DEAD ninety seconds before the operator typed the passphrase — much of why the inventory read "unverified, blocked on the exit" for three sessions when the queue had never reached the exit. | **High** |
| **N24** | **A stated security control that was not implemented.** SECURITY.md T6 named "encrypt before writing"; backups were a plain zip of every live `.session`, openable with no password, fourteen kept at a time. | **High** |
| **N25** | **The watchers were not updated when D29 changed what "normal" means.** Both critical alerts inverted: a correct sale raised "destroyed and nothing was paid", and a genuinely unsigned-out hand-over raised nothing. Two checks for the same condition disagreed with each other. | Medium |
| **N26** | **Documents drift toward the design and away from the build, and the drift is invisible.** 27 endpoints, 15 columns, the whole WebSocket, an OTP metric and eight frontend libraries were specified and absent — and a column two services wrote to had never been migrated, silently discarded at every flush. Nothing compares a document to the thing it describes, so this is the finding most likely to recur. | Medium |
| **N27** | **An event-driven read is not sufficient over an unstable exit.** The automated run waited for Telegram to *push* the login code and did nothing else; a push landing while the SOCKS5 socket was resetting is never delivered, so three forty-second waits heard nothing while the code sat in the account's own service chat. The hand-sale beside it had always read the chat first — the same fact, read two ways, by two paths, only one of them correct, and the correct one was the older one. General form: wherever this app waits for a push, ask whether the thing it waits for can also be *read*, and read it. | **High** |
| **N28** | **Rows that outlive the thing they belonged to are never collected.** Custody and admission are separate (**D41**), so a refused number leaves its exit row behind; 97 accounts came to sit beside 254 exits and the hourly sweep dialled all of them, two thirds for nothing, answering requests in 7.9 s while it ran — and silently broke an escalation, because *14 of 254* is a warning however many exits in use are dead. Neither deletion nor a foreign key was the answer: a `retired_at` stamp, maintained by the job that would otherwise pay for the rows. | Medium |

---

## 7. Traceability: inherited findings → design response

| Inherited | Response | Where |
|-----------|----------|-------|
| **F1** 15 orphan sidecars | `quarantined` rows with reasons, auto-resolving when the missing half arrives | [`WORKFLOWS.md`](WORKFLOWS.md#3-workflow-a--import) |
| **F2** 11 orphan staging sessions | Out of scope by boundary; the importer reports what it skipped | same |
| **F3** Non-ISO `reg_country` | Country from E.164; sidecar value is provenance (**B4**) | [`DATABASE.md`](DATABASE.md#33-accounts) |
| **F4** 20 sales with no stored price | Integer cents at sale time with source and raw line; legacy rows backfilled once | [`MIGRATION.md`](MIGRATION.md#5-ledger-import-and-price-backfill) |
| **F5** `Sold/` 29 vs ledger 72 | Database is the record; nightly reconciliation in both directions, including buyer-side figures | [`OPERATIONS.md`](OPERATIONS.md#4-scheduled-jobs) |
| **F6** STTAR never used | Inactive buyer row (**C11**) | [`BUYERS.md`](BUYERS.md) |
| **F7** `Free` inside `2fa/` | Impossible: separate constrained enums, no state in folder names | [`PRODUCT.md`](PRODUCT.md#3-glossary) |
| **F8** Empty reserved `deleted/` | No folders-as-state at all | [`ARCHITECTURE.md`](ARCHITECTURE.md#7-the-vault) |
| **R1** `log_out()` destroys the credential | Confirmation token, pinned peer, ordered journal, hash-verified archive, rules versioning, review queue, safe mode | [`WORKFLOWS.md`](WORKFLOWS.md#6-the-one-way-door) |
| **R2** 2FA-password gap | Pre-flight (**B14**), `locked_2fa`, dashboard alert | [`WORKFLOWS.md`](WORKFLOWS.md#5-pre-flight) |
| **R3** OTP failures cost money | Event-driven code capture, bounded attempts, per-country OTP metrics | [`WORKFLOWS.md`](WORKFLOWS.md#43-the-otp-handover) |
| **R4** Country targeting weak for `+1` | `phonenumbers` resolves NANP regions; ambiguous numbers labelled, not guessed | [`DATABASE.md`](DATABASE.md#33-accounts) |
| **R5** Single proxy pool | Proxy registry, health, sticky assignment, circuit breaker | [`ARCHITECTURE.md`](ARCHITECTURE.md#8-proxies-and-the-circuit-breaker) |
| **R6** Archive holds live credentials | Encryption at rest, ACLs, retention purge, `Privious_AC` offline | [`SECURITY.md`](SECURITY.md) |
