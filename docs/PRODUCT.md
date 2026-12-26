# Product

What this application is, who runs it, and the rules it must obey.

Sources: the frozen audit in [`audit/2026-08-23/`](audit/2026-08-23/), the operator's notes
(`share my thoughts.txt`), the buyer screenshot (`ref image.PNG`), the live account files on
disk, the published TG-Lion API docs, and the public @TGLion_API channel.

Labels: **[E]** explicit · **[O]** stated by the operator · **[V]** verified by me on disk or
on the web · **[R]** my recommendation · **[Q]** open question
([`ANALYSIS.md §5`](ANALYSIS.md#5-open-questions)).

---

## 1. In one paragraph

A single operator — since 2026-09-05, a small team, each signing in as themselves (§4) —
holds a stock of registered Telegram accounts, each a pair of files: a
Telethon `.session` (the auth key — *the account*) and a `.json` sidecar (phone, device
fingerprint, proxy, provenance). Four active buyer platforms on Telegram purchase these numbers:
three are chat bots (`TG-LioN | API`, `TG GET`, `BOT - STAR`) where the operator's own Telegram
account sends a command, the buyer signs in as the account, the app reads the login code
Telegram sends and hands it over, and the buyer confirms with a price; the fourth (`NewOne
Receiver`) is a **mini app** with its own API, balance, and automated settlement. Every buyer
publishes a **country price list**, and those prices differ — from **$0.40 to $1.40** per account
**$0.63** **[E]**. On a confirmed sale the account is signed out, which **deletes the
credential**, and archived. The product's job: route every account to the buyer that pays
most, never destroy one by misreading a sentence, and keep books that survive both.

## 2. The economics that set the engineering budget

| Figure | Value | Source |
|--------|-------|--------|
| Average sale price achieved | **$0.63** | 72 sales / $45.02 across two ledgers **[E]** |
| Published prices seen | **$0.40 – $1.40** per account | TG-Lion `/list` and channel **[V]** |
| Live sellable inventory | **107 accounts ≈ $67** at the old average | audit 02 §1.1 **[E]** |
| Lifetime revenue at audit | **$45.02** | Get2 $39.72 + TG-Lion $5.30 **[E]** |
| Cost per account | **unknown — recorded nowhere** | **[Q1]** |

Two conclusions, and they set every other decision in this repository:

**First, the upside is in routing, not throughput.** The gap between $0.63 achieved and
prices up to $1.40 published is the largest single number in this analysis. A price engine
that routes each account to its best-paying buyer is worth more than any amount of
concurrency.

**Second, the downside is in losses, not latency.** An account destroyed by a
misclassification costs its sale price *plus* its unrecorded production cost, permanently.
An OTP timeout spends an account for that run. An unparsed price is revenue that exists only
inside a chat message. So: **any component whose lifetime cost exceeds the money it protects
or earns is over-engineering** — applied explicitly in
[`TECHNOLOGY.md`](TECHNOLOGY.md) and [`ROADMAP.md`](ROADMAP.md).

## 3. Glossary

The inherited vocabulary is ambiguous exactly where it matters. These terms are binding on
code, API and UI.

| Term | Meaning |
|------|---------|
| **Account** | One sellable Telegram identity. Identified by phone in E.164 digits, no `+` — that is the *identity*, and the storage form. On the wire a buyer is always given the number as `+`-prefixed E.164, which is how a person types it (§97). |
| **Pair** | `<phone>.session` + `<phone>.json`. Atomic: never separated, never half-moved. **[E]** |
| **Sidecar** | The `.json`: metadata, device fingerprint, proxy, provenance. Not the credential. |
| **Credential** | The 256-byte auth key inside the `.session` SQLite database (Telethon schema v8 **[V]**). Losing it loses the account. |
| **Liveness** | Does Telegram still accept this credential? `unknown / alive / dead / banned`. **[R]** |
| **Availability** | May we sell it? `unverified / sellable / held / locked_2fa / offered / sold / quarantined`. **[R]** |
| **Buyer** | A platform that buys numbers: a chat bot or a mini app, each with its own commands, dialogue, prices, capacity and rules. Four connected and active, more expected. **[O]** — see [`BUYERS.md`](BUYERS.md). |
| **Transport** | How we talk to a buyer: `bot_chat` or `mini_app`, plus `channel` for read-only price feeds. **[R]** |
| **Dialogue** | The ordered steps of one sale for one buyer, expressed as data. **[R]** |
| **Price list** | Per-buyer, per-country payout, from a channel post, an API, a chat command, or manual entry. Used to *choose*, never to *record*. **[R]** |
| **Seller account** | One of the operator's *own* Telegram accounts (`Md. Rakib`, id `1425822773`, `@Mdrakib5561` **[V]**), used to talk to buyers. Never inventory. |
| **Offer** | One attempt to sell one account to one buyer. The unit of work, transcript and accounting. **[R]** |
| **Verdict** | `sold / duplicate / failed / unknown`, plus `country_full / blocked / needs_2fa / stopped`. **[E]** |
| **Transcript** | The verbatim exchange for one offer. The evidence behind a verdict and a price. **[E]** |
| **Sale** | A confirmed `sold` offer with a price in integer cents. Immutable. **[R]** |
| **The one-way door** | Copy the pair, then `log_out()`, which deletes the `.session`. Irreversible. **[E]** |
| **Run** | An operator-launched batch: one buyer, a filter, a limit, dry or live. Resumable. **[R]** |
| **Vault** | The single directory holding all account files. Replaces `active/2fa/keep/Sold`. **[R]** |

> **Why liveness and availability are separate.** The predecessor had one `status` field
> holding `Free`, `Alive`, `2FA`, `Dead`, `Ban`, `ErrorConnection` — plus the folder name as
> a competing second state. The audit records the collision: 7 accounts inside `sessions/2fa`
> carry `status: "Free"` (**F7**), and one in `active` carries `status: "adopted"`, which is a
> registration outcome, not a status. Unavoidable when one field answers two questions.

## 4. Platform topology, users and roles

Originally built as one PC with one vault (**D55**), as of **2026-11-29** the system spans
`center.sabamobela.com` (Docker team server hosting server-only Hub, AI Assistant, Remote MCP,
API keys, Users, Teams, and Account Lab), `hub.sabamobela.com` (PostgreSQL 18 multi-tenant hub
with Row-Level Security), team Windows desktops (`start.bat` or self-updating `v0.2.3+`
installers, **D247**), and `client-desktop/` (*Saba MoBeLa Desktop* v0.1.0, sealed client intake).
A person signs in with their `sabamobela.com` account (two-step form **D207**, optional *Keep me
signed in* PIN resume **D208**, or browser PKCE + DPoP **D210**), gated by the Saba Center
gateway (**D115**). Since **2026-12-22** the server behind `center`, `hub` and `sabamobela.com` is
closed; until one answers again the project runs from source on a PC, which then checks the
sign-in itself (**D261**, `docs/OPERATIONS.md` §13). Roles and named permissions (`22` keys in `services/permissions.py`) remain:

| Role | When | Sees | Can do |
|------|------|------|--------|
| **Owner** | The first person the gateway signs in on this PC — or, on a PC in local mode, the first to sign in there (**D261**); may make others owners | Everything except raw secrets (revealed one at a time, audited) | Everything, including the three owner-only acts: grant a permission beyond a role, manage admins, turn a protection off |
| **Admin** | A member an owner raised | Everything an owner sees | Everything but the owner-only acts: manage members, reset passwords, change settings, sell, import, connect Telegram accounts, read everyone's history |
| **Member** | Everybody else the gateway signs in here, at first | Every screen, without the People pages | Nothing consequential until granted — each of `sell.run`, `imports.run`, `inventory.write`, … is a named grant an owner can add |
| **Operator** (vault key only) | Gone since D115: nobody signs in with the vault key alone | — | — |

The one human is still the common case; the seam PRODUCT.md asked for was built, and then
the people arrived. A team is a label on the person and nothing more (**D60**).

## 5. The account lifecycle

```
                    ┌──────── import (any local path, or a watched inbox) ────────┐
                    ▼                                                             │
              [ unverified ]                                                      │
                    │  verify: open the session, ask Telegram who it is           │
        ┌───────────┼────────────┬─────────────┬──────────────────┐               │
        ▼           ▼            ▼             ▼                  ▼               │
   [ sellable ] [ locked_2fa ] [ dead ]   [ banned ]      [ quarantined ] ────────┘
        │              │                                         ▲   (broken pair, unreadable
        │ hold         │ password supplied                       │    sidecar, phone collision;
        ▼              └──────────────► [ sellable ]             │    auto-resolves when the
   [ held ] ──release──► [ sellable ]                            │    missing half arrives)
        │
        │ accepted into a run (routed to the best-paying buyer with capacity)
        ▼
   [ offered ] ──verdict──┬── sold ──────► [ sold ] ──(retention)──► sidecar kept, session purged
                          ├── duplicate ─► [ sold ]  (price 0, reason = duplicate)
                          ├── failed ────► [ sellable ]  (retryable, marked for that buyer)
                          ├── unknown ───► [ sellable ]  + review-queue entry
                          ├── needs_2fa ─► [ locked_2fa ]
                          └── blocked ───► [ sellable ]  + "clear other sessions" task
```

- Only `sellable` enters a run. `held` replaces the old `keep/` folder — a decision, not a
  location.
- `unknown` never changes liveness and never signs out. **[E]** and non-negotiable.
- `sold` is terminal for every buyer — with one door out of it, opened only by the buyer's
  own refusal after the hand-over: `[ sold ] ──refused as spam──► [ quarantined · frozen ]`,
  the sale void, a dated note on the row (**D62**).
- `quarantined` makes broken artefacts visible instead of silently skipped (**F1**, **F2**).

## 6. Business rules

Numbered so code and tests can cite them.

### Inventory

- **B1** An account is identified by its phone. Importing a phone already held is a
  **duplicate**: keep the existing pair, skip the incoming one, report it. Duplicates are
  normal, not errors. **[O]**
- **B2** A pair is atomic. An import missing one half is quarantined, never half-created —
  and is **auto-resolved** if the missing half arrives in a later import. **[E → R]**
- **B3** An account becomes `sellable` only after a **proved sign-in**. Assumption is not
  proof. **[E]**
- **B3a** **A number Telegram refuses is set aside, not deleted** (**D69**). `dead` and `banned`
  are fates on the row — `quarantined` with Telegram's own sentence in the note — beside the ones
  the operator sets by hand, because *"Telegram holds no authorisation"* and *"dead"* are one fact
  and were two screens. It is still not stock: `quarantined` is outside every sellable count and
  every run's pre-flight. And it is not final: the same **B3** sign-in that admits an account
  clears a `dead`/`banned` fate if the number is ever registered again — while every other fate
  outranks a fresh sign-in, the way a held account stays held. A number a buyer may have is then
  held, not sold (**D98**). **[O → R]**
- **B4** Country comes from the phone number via a real E.164 library; the sidecar's
  `reg_country` is provenance only (it contains `107`, `117`, `70`, `78` and one `?`). **[E]**
- **B37** **An account may be cleared back to what a fresh signup looks like, and that is not
  a sign-out.** Photos, bio, last name, username, contacts, drafts, chat history, the block list
  and the other devices go **at Telegram**, irreversibly; the first name stays (Telegram refuses
  an empty one). When this app **holds** an account's 2FA password (`twofa_held`),
  `remove_cloud_password` clears it immediately on Telegram (automatically under
  `clear_cloud_passwords_automatically`, or via the drawer's **Remove 2FA** action, falling back
  to Telegram's 7-day reset on wrong password; **D59**, `bbd2c4d5`); unheld 2FA accounts park under
  2FA Waiting for the 7-day reset (**R2**). The `.session` credential is never logged out by
  clearing (`D68`). **[O → R]**
- **B5** Verification is perishable: `sellable` accounts older than *N* days (default 7) show
  as **stale** and are re-verified before a run. **[R]**

### Selling

- **B6** **One number, one offer — locally and across hub computers.** Locally, an account is
  offered to a given buyer at most once unless the operator explicitly re-offers (`retry_tried`),
  enforced in SQL. Across multiple team PCs connected to `app/hub/`, hub `offer_marks` (`h014`)
  and local `hub_offer_marks` (`a8c4e9f1b2d3`) record offered/sold numbers (`POST /hub/v1/offers`,
  checked on preview/pre-flight via `/offers/lookup` with offline-safe fallback) so a second
  computer refuses `offered_elsewhere` / `sold_elsewhere` (`bbd2c4d5`). **A dry run is not an
  offer** and does not count. **[E → R]**
- **B6b** **A buyer's opening command may be a reset, and a reset runs once per conversation.**
  TG GET's `/start` puts the bot back at the top of its own flow so a number cannot land in
  whatever it was left in; it is marked `once_per_run` and is skipped for every number after
  the first. TG-Lion's `/sell` is not a reset — it starts one sale — and runs every time. The
  difference is the buyer's own dialogue data, not a rule (**D17**, **D49**). Skipping is safe
  because a drifted bot answers with something no marker knows, so no code is sent and no
  account is handed over. **[R]**
- **B7** Only a `sold` or `duplicate` verdict may sign an account out. **[E]**
- **B7a** **The guard on the one-way door is a switch, and its state is always on screen.**
  Safe mode resolves *database override → `TGSELL_SAFE_MODE` → on*, moves from the Site
  Settings page without a restart, and is drawn as a shield in every page header. A confirmed
  sale — a hand-sale, or a live run whose buyer name was typed — opens a window for one
  account at a time and shuts it after each, so the guard never has to be off to sell
  (**D48**). Every change to it is audited. **[R]**
- **B7b** **Signing out is part of the sale protocol, not bookkeeping.** TG GET refuses to
  verify an account while our own session is still live — *"you have an active session you
  haven't logged out from"* — and three observed submissions failed exactly that way. The
  buyer pays *because* we sign out. This does not loosen **B7**: the trigger is still a
  confirmed verdict, but an offer may carry a `sign_out_required` flag captured from the
  buyer's acknowledgement. **[V, observed 2026-08-24]**
- **B8** `duplicate` signs out (the number is spent for that buyer) but records **$0.00**,
  never a guessed price. Per-buyer switch. **[E]**
- **B9** A reply matching no marker is `unknown`: nothing sent, nothing changed, transcript
  queued for review. **And a reply that names a *different* account is `unknown` too** —
  both bots confirm accounts unprompted, one line each, so somebody else's `Congrats` lands
  in our window sooner or later. A marker matches words; only the phone number says whose
  sale it was, and reading one as ours signs out the wrong credential. **[E]**
- **B10** Marker order is fixed: **duplicate → failed → sold → country_full → blocked →
  needs_2fa → unknown**. Duplicate before failed, because duplicate lines contain failure
  words; reversing it swallows the category and accounts are never signed out. **[E]**
- **B11** `country_full` stops that buyer for that country, with an expiry — it is not
  permanent, and the same numbers may go to another buyer. **[E]**
- **B12** Money is stored as **integer cents at the moment of sale**, with the raw line and
  how it was obtained (`bot_field` / `parsed`). Never re-derived from text at read time. **[E]**
- **B12b** An offer has **two prices**: the amount **quoted** when the buyer acknowledges
  receipt, and the amount **credited** when it verifies. TG GET quotes at receipt and credits
  minutes later; TG-Lion states both in one line. Both are stored, and a divergence beyond
  tolerance is an alert, never a silent adjustment. **[V]**
- **B13** A buyer is identified by its **pinned peer id**, not its `@handle`. Handles are
  re-registerable after a bot is deleted, and this system hands login codes to whoever
  answers. **[R]**
- **B14** Pre-flight before any message: session authorises, 2FA policy satisfied, proxy
  reachable, buyer has capacity and a fresh price. A failed pre-flight costs nothing; a
  failed offer costs an OTP and a ledger row. **[R]**
- **B15** A live run requires a **server-issued confirmation token** naming the exact
  accounts that may be signed out. **[R]**

### Buyers and prices *(see [`BUYERS.md`](BUYERS.md))*

- **B24** A buyer is **configuration, not code**: transport, commands, dialogue, markers,
  price sources, policy, credentials. Adding one is a form and a dry run. **[O → R]**
- **B25** A dialogue may send messages and read a login code. It may **never** sign an
  account out. **[R]**
- **B26** Prices are pulled per buyer per country from a channel, an API, a chat command or
  manual entry, stored with source, raw line and timestamp. They **rank** buyers; the
  recorded sale price always comes from the buyer's own confirmation (**B12**). A gap beyond
  tolerance is an alert, not a silent loss. Two cadences: a buyer's **price channel** is read
  **near-real-time** — every minute, incrementally — while a **bot command** is asked hourly,
  because a channel post is live and cheap to poll and a bot ask is a heavier round-trip for a
  price that barely moves within the hour (**D32**). **[O → R]**
- **B27** Where a buyer reports capacity, a country with none is not offerable — no message
  sent, no verdict spent. Otherwise `country_full` remains the mechanism. **[R]**
- **B28** Several seller accounts may be connected; each run names the one it speaks
  through. A seller account is never inventory and never sold. **[O]**
- **B29** A price that fails to parse **never overwrites** a good one: the old value stays,
  flagged stale, and the raw text goes to review. And a price *command* answered with nothing
  that looks like a price is an **error**, not a silence — the failure that hides is the one
  that costs a day. **[R]**
- **B33** Where a buyer publishes both a price command and a channel, **the command wins**: a
  channel post is an announcement, a command answer is what they pay now (**D26**). **[R]**
- **B32** An account is looked inside once it has proved it signs in — profile photo and chat
  counts by kind — because how lived-in a number looks changes what it is worth. Read-only,
  and never able to change the verification verdict (**D28**). **[R]**
- **B34** Where a buyer will not credit an account while our session is live, the sign-out
  happens when that buyer **acknowledges the number**, not when it pays — and one account
  goes through the door before the next is offered. The sale is still written first, and the
  account is **held** from the acknowledgement so nobody else can be offered it. The cost is
  accepted knowingly: a later rejection means the account is gone unpaid (**D29**). **[R]**
- **B30** Routing recommends; the operator decides; the confirmation token records the
  decision. **[R]**
- **B35** **A sale in progress is held on the server, not in a browser tab.** Opening a hand-sale
  reserves the account — it becomes `offered`, which is what `offered` has always meant — so a
  reload, a second tab and an automated run cannot collide over one number. Starting is
  idempotent and the reservation *becomes* the sale, so one hand-sale is one offer. It is given
  back on cancel, by a reaper within the hour, and never on top of a fate recorded meanwhile
  (**D45**). **[R]**
- **B36** **The session that stops a buyer paying is usually not ours.** A resold account carries
  the registrator's login; a buyer that requires sole possession refuses while any other session
  is live. The count is read on the same dial that proves the account signs in, reported before
  the number is handed over, and — since **D57** — the other devices are **signed out before the
  hand-over, from the account's own connection, and never after one**: after a sale the buyer's
  own session is one of the "others" (**D46**). Telegram allows the reset only from a session a
  day old; a younger one parks the account as *Waiting* until then. **[R]**

### Accounting

- **B16** Every offer produces exactly one immutable record with its transcript. **[R]**
- **B17** The database is the sales record. Folders are evidence, not accounting. **[E → R]**
- **B18** A sale carries the buyer's verification/pending deadline and a verified flag.
  Money in a buyer's *pending* column is not yet money. **[O]**
- **B19** Sales are never edited; corrections are signed adjustment rows. **[R]**
- **B31** Each buyer's own figures — **account id**, balance, pending, income, verified/sold
  counts, rank — are mirrored **per connected account** and reconciled against our sales in
  both directions. A buyer keeps a separate account for each of the operator's Telegrams, so
  its books are read through **each** connected account (via the buyer's account command —
  `/account`, `/settings`) and tagged with the one they came through, and only along an
  **observed route** — an account is never cold-messaged about a buyer its scan never saw
  (**D35**, **D36**). The buyer's word is never authoritative for our ledger (**D24**). **[O → R]**

### Credentials

- **B20** Account files never move once imported. State lives in the database. **[R]**
- **B21** Before `log_out()`: copy the pair, `fsync`, verify by hash; if logout then fails,
  roll the copy back so two places never claim one number. **[E]**
- **B22** A revoked `.session` is a liability with no value: purge it after the retention
  window, keep the sidecar forever. **[R]**
- **B23** One process, one client, one account at a time, enforced by a lease. **[E → R]**
- **B24** A refusal after the hand-over is read wherever it arrives — the run's own chat read
  back after every settlement, or the record pass — and it voids the sale, closes the offer
  without a retry, and sets the account aside as *frozen* with the buyer's own words on it.
  Nothing is ever signed out on a refusal. **[R]** (**D62**)

## 7. Primary use cases

1. **Sell today's stock at the best price** — filter sellable, see the live buyer × country
   price matrix, tick the rows, tick the one box that names the buyer (**D90**), watch the
   run, handle a country-full switch, read the result.
2. **Take delivery** — point at any local path; import one pair at a time, skip duplicates,
   quarantine broken artefacts, and finish with a **report modal**.
3. **Watch prices** — channel posts and command polls keep the matrix current; alerts fire
   when a payout drops or a country disappears.
4. **Check the money** — sales by day and buyer, verified vs pending, receipts, CSV, and the
   buyer's own balance beside our figure.
5. **Teach the classifier** — read unknown transcripts, add a marker, test it against the
   corpus, see the danger report, save.
6. **Keep the pipeline healthy** — stale verifications, proxy failures, 2FA gaps, OTP
   failure rate per country.
7. **Withhold stock** — hold accounts with a reason, release later.
8. **Do two of these at once** (**D74**) — take delivery of a folder *while* a run sells, and prove stock beside both. Each kind of work has its own pool of workers, so one never waits on another; *Settings → Lanes* says what each is doing and what is in its way.
9. **Let another project read this one** (**D75**) — a program on this machine holds an API key and reads prices, the best payer per country, inventory, sales and the live event stream. Read-only unless it is given a permission a person could hold.

## 8. Non-goals

- Registration: numbers, SMS activation, captchas, device fingerprints. This app starts at a
  finished pair.
- ~~Editing inventory profiles (name, photo, username)~~ — **no longer a non-goal** (**D68**, 2026-09-10). *Clear all data* strips an account back to what a fresh signup looks like, because that is what the operator does before a hand sale and the only question was whether it happened inside this app or in the registrator's console with our record going stale behind it (**B37**). Editing a profile to something *chosen* — a name, a photo, a handle — is still out of scope: nothing asks for it and **[Q11]** stands.
- Gaming buyer VIP/leaderboard programmes.
- ~~Serving anyone but this operator, over anything but `127.0.0.1`, until there is a reason.~~
  — **no longer a non-goal** (**D125**, 2026-11-18). The reason came: the operator asked for the
  app on his server, at `center.sabamobela.com`, for his team. A copy given `TGSELL_PUBLIC_URL`
  answers that address, through one named proxy, to signed-in people only. **On a PC nothing
  changes**: no setting, no public address, and the loopback guard is what it was.
  **D75 still holds**: on a PC, an API key only answers loopback (`127.0.0.1`); on
  `center.sabamobela.com`, an API key delivers partner accounts (bound to a client tenant under
  **D234**) and authenticates the read-only remote MCP endpoint (`/api/v1/mcp`, **D233**).

## 9. Invariants

Named tests in the suite; a change that breaks one is wrong.

| # | Invariant |
|---|-----------|
| **I1** | A pair is never split, never half-written, never half-moved. |
| **I2** | Nothing reaches `sellable` without a proved sign-in. |
| **I3** | `log_out()` runs only for `sold`/`duplicate`, only for an account in the run's confirmation token, only after a hash-verified archive, and only when the reply came from the pinned peer. |
| **I4** | An unrecognised reply cannot cause a destructive action. |
| **I5** | Money exists as integer cents at the moment of sale, with its raw evidence. |
| **I6** | Exactly one client per account at a time, process-wide. |
| **I7** | No secret (2FA password, `api_hash`, proxy password, auth key, mini-app credential) ever appears in an API response, log line, export or screen. |
| **I8** | Every destructive or money-affecting action is in the audit log with actor, time and before/after. |
| **I9** | A crash at any point leaves a resumable or safely abandonable state — never sold-but-unrecorded, never signed-out-but-unarchived. |
| **I10** | A price list can never set a recorded sale price, and a failed parse can never overwrite a good price. |
