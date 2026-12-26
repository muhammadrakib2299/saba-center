# Decisions

The short version of *why*, for whoever maintains this in two years. Each entry: the decision,
the reason, what it costs, what would overturn it.

All **Accepted**, D1–D271 (newest last). P0–P7 are shipped and the automated path has sold: **17 accounts**
offered, handed over, signed out and settled by live runs against real buyers on 2026-09-01–02,
worth **$8.20** (counted from `data/app.db` in §130; the earlier "23 · $15.30" was not), and the
operator's ledger held 1,054 sales by 2026-10-20 (SESSION.md). 94 migrations, schema head
`e7b2c4a9d615` (2026-12-23); the test count is in `README.md`.

---

### D1 — Scope is inventory, selling and money. Registration stays out.

Registration is a different problem (number providers, SMS, captcha, fingerprints) with a
different failure model, and it already works. This app starts at a finished `.session` +
`.json` pair.
**Cost:** two systems and an import boundary between them.
**Reconsider if:** the registrator is rewritten anyway, or a sale must trigger a registration.

### D2 — Python + Telethon, with the client behind a port

The 1,000+ existing sessions are Telethon SQLite v8, and the `log_out()` semantics this design
is written against are Telethon's. Telethon moved from GitHub (archived 2026-02-21) to
Codeberg and is in maintenance mode — so it is pinned (1.45.0; **not yet vendored** — see
TECHNOLOGY.md §1, which records that gap), reachable only through `infra/telegram/`, and the
credential is also stored in a library-neutral canonical form.
Telethon also provides `requestWebView`, which the mini-app buyer needs.
**Cost:** an interface layer and a conversion step if the library ever changes.
**Reconsider if:** MTProto changes break v1 — then Kurigram or TDLib behind the same port.

### D3 — SQLite, not Postgres

One machine, one writer, tens of thousands of rows. Backups are a file copy; operations are
zero. SQLAlchemy keeps Postgres a migration away.
**Reconsider if:** a second machine or a second concurrent writer appears.

### D4 — A durable tasks table, not a broker

The work is long-lived conversation that must resume after a crash and must never run twice
for one account. A leased tasks table gives durability, resume and visibility with nothing to
install.
**Reconsider if:** the worker must run on a different machine from the API.

### D5 — Files never move; state lives in the database

The predecessor encoded state in folder names, which produced findings F1, F3, F7 and F8 and a
move-with-rollback path in every transition. One immutable directory per account plus a state
column removes the class.
**Cost:** the filesystem no longer tells you anything on its own.
**Reconsider if:** never.

### D6 — `liveness` and `availability` are separate fields

One `status` field was answering two questions, which is why 7 accounts read `Free` inside the
`2fa` folder and one carried `adopted` as a status.
**Reconsider if:** never.

### D7 — Money is integer cents, written at the moment of sale

20 of 62 historical sales have a price only inside a chat message. Revenue must not depend on a
regex at read time.
**Reconsider if:** multi-currency arrives — then add a currency and a rate, still integers.

### D8 — Safety is enforced by the server at run time, not by config defaults

The documentation claimed dry-run and batch-limit-1 were the defaults; the live config said
otherwise and the GUI shipped `sell_all`. A safety property living in a JSON value is not a
safety property. Live runs now need per-buyer enablement plus a confirmation token naming the
exact accounts.
**Reconsider if:** never.

### D9 — Buyers are pinned by resolved peer id, not by handle

A deleted bot's `@handle` can be re-registered by anyone, and this system hands login codes to
whatever answers. The same applies to price channels.
**Reconsider if:** never.

### D10 — The sale is recorded before the account is signed out

A crash between the two is inevitable eventually. This ordering leaves a recorded sale with a
live account (detectable, fixable); the reverse leaves a destroyed account with no record of
the money.
**Cost:** a reconciliation job to catch the gap.
**Reconsider if:** never.

### D11 — The classifier is data, versioned, never edited in place

Markers decide whether a credential is destroyed. Rows are retired rather than updated, and
every offer records the `rules_version` and the exact marker that matched, so a bad edit can be
traced to the sales it affected.
**Reconsider if:** never.

### D12 — `domain/` is pure, with no I/O

The classifier, the offer machine, the price parsers and the routing rule are testable against
103 real historical transcripts and real price lines with no network and no database. That
corpus is the strongest asset inherited from the old system.
**Cost:** discipline, plus a lint rule.
**Reconsider if:** never.

### D13 — Country comes from the phone number, not the sidecar

Sidecars contain `107`, `117`, `70`, `78` and one `?`. `phonenumbers` resolves NANP area codes
properly, and genuinely ambiguous numbers are labelled rather than guessed.
**Reconsider if:** never.

### D14 — React SPA over `127.0.0.1`, no desktop shell

The run console and the live price matrix are genuinely stateful UI; a browser gives devtools
and a path to remote access without a second runtime. `eel` + `gevent` is not carried forward —
gevent monkey-patching under an asyncio Telegram client is a hazard.
**Reconsider if:** a taskbar app is wanted — pywebview is 30 lines.

### D15 — Selling runs one account at a time

Buyer bots are conversational and rate-limited, replies must be attributable, and session files
are SQLite. Verification and price syncs run 4–8 wide because they are independent.
**Reconsider if:** a buyer supports a genuinely concurrent API.

### D16 — Nothing leaves the machine except Telegram and a buyer's own endpoint

No hosted error tracking, no cloud backup by default, no webhooks, no telemetry. Traces and
logs here contain phone numbers and buyer text. The sanctioned exception is a read-only call to
a buyer's own API, over TLS, carrying a country code and that buyer's key — never a phone
number, never a session.
**Reconsider if:** never, while the vault holds live credentials.

### D17 — A buyer is configuration: transport, commands, dialogue, markers, prices

Three connected buyers are three different machines, and more are coming. Encoding that as
branches inside the module allowed to destroy credentials is how this ends badly. The selling
service executes a declarative dialogue, and **the interpreter has no verb that can sign an
account out**.
**Cost:** an interpreter and a small schema instead of three `if` branches.
**Reconsider if:** a buyer's process cannot be expressed in steps — then a dedicated adapter
behind the same port, still with no sign-out verb.

### D18 — Buyer price lists are pulled, stored, and used only for ranking

Published prices run **$0.40–$1.40** while the achieved average is **$0.63**. Knowing the payout
before offering changes which buyer gets the stock. But the *recorded* sale price always comes
from the buyer's confirmation (**D7**), so a stale or mis-parsed list can only mis-rank a
matrix — visibly — never corrupt the books. A failed parse never overwrites a good price.
**Cost:** one parser per format, with fixture tests.
**Reconsider if:** never.

### D19 — Several seller accounts, none of them inventory

The operator sells from their own Telegram accounts and may connect more. Seller sessions live
outside the account vault so that no inventory-wide operation — verification, offering,
purging, sign-out — can reach them.
**Reconsider if:** never.

### D20 — The mini-app buyer is read-and-assist in v1, automated only after a capture

NewOne Receiver is a Telegram mini app with balances, orders and levels, and an undocumented
HTTP backend. Automating it means replaying requests learned by observation. Driving an
undocumented API blind, next to a `log_out()`, is precisely the combination this design exists
to prevent. So v1 mirrors its prices, orders and balances and produces a **work list** the
operator completes in the app, recording the result against the offer; `supports_automated_
settlement = 0` for that buyer, and the API refuses automated settlement for it.
**Cost:** manual steps for one of three buyers, until **[Q13]**.
**Reconsider if:** a capture session (or a published API) makes the calls known — then it
becomes a normal adapter.

**Reconsidered 2026-09-09, and the condition was met.** The observation was made and is
written up in [`docs/capture/newone-miniapp.md`](capture/newone-miniapp.md): backend, auth
exchange, all thirty-three endpoints, the order book and the buyer's own words for a refusal.
It cost no stock and needed no HAR — their app is a Vite build that ships its whole API in one
file, and the live API then answered directly.

**The reading half is now built and running.** `infra/miniapp/` is a second *transport* beside
`bot_chat` — not an adapter class per buyer, so **D17** stands — and `price_sync` dispatches
on the `transport` column. `GET /orders` is this buyer's price source as of 2026-09-09:
**194 countries where the channel gave 44**, each with the quantity still wanted, its own
verification delay and the buyer's three eligibility rules.

**`supports_automated_settlement` is still 0, and the decision still holds for selling.** Three
things remain unread — the event stream's frames, what a completed sale returns, and the
refusal envelopes on the wire — and one of them can only be learned from a real sale. What has
changed is that this is now a short list of knowable things rather than an undocumented API.
And the buyer's sell screen sharpened the reason to be careful: *"Rejected accounts are
deleted right away and can't be returned."* A refusal here is not a free no.

**Closed 2026-10-04 (§275). The selling half is built, and the switch is on.** §272 built the
sell pipeline from the bundle's own protocol, §274 verified it against the live backend
read-only, and §275 found the reason it had never been *usable*: the flag this decision turns
on **had no handle anywhere in the product** — no field on `BuyerPatch`, no route that wrote
it, and a read-only tag on the Buyers page. D20 had become self-enforcing: it said *automated
only after a capture*, the capture happened in 2026-09-09, and then nothing could act on it.
The general form of that fault is **D93**. The operator turned the switch on through the page
on 2026-10-04 — audit `buyer.automated_settlement`, actor `rakib06` — and a live preview for
NewOne now returns `live_blockers: []`.

**What this decision asks for is unchanged and is now the only thing left:** rehearse, then
watch one real sale. The three unread things are still unread, because only a sale reads them.
What changed is that a run can now reach them.

*2026-11-09:* a run of 57 to NewOne on the operator's machine sold one and was refused before
the code on seventeen — the buyer's first automated sales. A refusal before the code no longer
files the number as deleted (`bugs.md`, *the Selling dialog, and the mini-app sale*). Three
of the four order rules it publishes are still read and not enforced (**[Q19]**).

### D21 — A live channel listener, not just polling

TG-Lion publishes prices to a 210K-subscriber channel; posts arrive as Telegram updates in
seconds. Polling `/list` on a timer would make the matrix minutes-to-hours stale, and staleness
is what routes an account to the wrong buyer.
**Cost:** one always-on subscriber and a backfill path after downtime.
**Reconsider if:** a buyer offers a push API instead.

### D22 — Price channels are pinned by channel id, and a feed belongs to exactly one buyer

The channel supplied for NewOne turned out to be TG-Lion's — a competitor's (**C10**). Feeds are
resolved once and stored by id, with an explicit buyer and parser format, so a mistaken link
cannot silently price the wrong buyer's stock.
**Reconsider if:** never.

### D23 — Four active buyers, and buyer count is not a schema concern

TG-Lion, TG GET, NewOne and BOT - STAR are all active. BOT - STAR (`@STTAR1_BOT`) was the
dormant one this decision was written about — a row with no markers and no dialogue — until
§100 read its protocol off 1,673 real messages and migration `a7f3c81e40d2` gave it markers, a
dialogue, a sign-out requirement and a twelve-hour window. That is the point of the decision
holding: reviving a buyer cost a migration over data, not a class. "More buyers in future"
costs a form.
**Reconsider if:** never.

### D24 — Reconciliation runs against the buyers' own numbers

NewOne publishes balance/pending/income and TG GET posts verified and unverified counts.
Mirroring both gives the first independent check this operation has
ever had on its own books, in both directions.
**Cost:** three small adapters and a nightly job.
**Reconsider if:** never.

### D25 — No buyer HTTP APIs. Selling and prices come from Telegram only.

TG-Lion publishes an HTTP API, and the operator reports it does not work properly. Its
documented actions were supply-side anyway (buy a number, fetch a code, check a balance) with
no sell endpoint, so it never touched the selling path. Removing it deletes a whole class of
risk: no buyer API keys stored anywhere, no outbound HTTP to a buyer host, no second source of
truth for prices, one less thing to break silently.

Everything the system needs — prices, capacity, sales, confirmations — arrives through
Telegram: chat replies, `/list` and `/cap` output, channel posts, and the NewOne mini app.
**Cost:** capacity for TG-Lion falls back to the `country_full` marker, and its balance is not
mirrored (NewOne's still is, and TG GET still posts counts).
**Reconsider if:** a buyer ships a documented, working sell-side API — then it is a new adapter
behind the existing port, with credentials encrypted and an explicit decision to store them.

*2026-08-25:* driving the bot directly surfaced its `APIKEY` menu — a key, a `Change key`
button and a `Documents API` link against `www.TG-Lion.net`. That is new evidence but not a new
answer: the operator's report that it does not work stands, and the three price bugs fixed that
day were all chat-parsing bugs the API would have avoided. Worth one read of those documents
before the next parser is written; still not worth a second source of truth until someone has
seen it work.

---

### D26 — A buyer's own complete list outranks its channel

Both price sources normalise into the same table, so something has to decide which wins when
they disagree. The answer is the one that costs least when it is wrong: **a channel post is a
headline; a price command is what the buyer pays now.**

TG-Lion's channel is months of single-country announcements. Reading it *after* the command
answered restored Kazakhstan to 1$ — its August price — over the 0.70 the buyer had just
quoted, along with six other countries. So the sync listens first and asks second, and the
window is parsed as **one** list rather than post by post, which also stops every historical
price move firing a *"fell 38%"* alert on its way past.

**Cost:** a buyer with no price command — NewOne — has only the channel, so its prices are
stamped when they are *read*, not when they were posted. Defensible (a price stands until the
buyer posts a new one) and written down rather than hidden.
**Reconsider if:** a buyer's channel becomes more current than its command. Neither is today.

**Amended 2026-11-12 (review P3).** *Stamped when they are read* was also how a channel post
was **compared**, and that was wrong: the hourly pass replays seven days of posts an hour
after the bot last answered, so a post from five days ago — an observation made "now" — met
an answer whose one-hour window had just closed, and replaced it. The stamp is unchanged; a
post's own date now travels beside the list (`said_at`) for one question only: a headline
does not replace a direct answer it is older than. Freshness still counts from the read.

---

### D27 — A secret is revealed on request, one at a time, and the request is audited

The account detail carries whether a secret exists, never its value. Reading one is
`POST /accounts/{phone}/reveal/{field}`, which returns exactly that field and writes
`account.secret_revealed`.

Refusing outright would have been theatre: these are the operator's own credentials, on the
operator's own machine, and the sidecar is a text file. But the middle position is not theatre
— a secret nobody asked for never crosses the wire, never sits in a cached response, and never
rides along in a list payload. The audit line is the part that matters if a machine is ever
shared or lost.

**Cost:** one extra round trip to see an `api_hash`.
**Reconsider if:** a second role ever exists. Then the reveal is the natural place to gate it.

---

### D28 — Verification is when we look inside an account

An account is not only a number that signs in. Whose face is on it and how lived-in it looks
change what it is worth and what it risks, and an operator should not have to sign in by hand
to find out.

The one moment the account is legitimately open is verification, so that is where the profile
photo is fetched and the chats are counted — the client is already connected and the scan is
nearly free. The result is stored so nothing has to reconnect to draw a drawer.

Three constraints make it safe. It runs **only** on an account that already answered `whoami`;
it is **total**, so a failed download cannot turn a sellable account into an unreachable one;
and it is **read-only**, with no verb that could change anything on the account.

**Cost:** a photo and a count are as old as the last verification, and the drawer says so.
"Nobody has looked" is drawn differently from "there is nothing to see" — the first is a prompt
to verify, the second is a fact about the account.
**Reconsider if:** the dialog scan ever costs enough to matter. It is capped at 500 chats.

---

### D29 — The sign-out happens when the buyer takes the account, not when it pays

Both chat buyers refuse to credit an account they cannot take over, and our live session is
what stops them. TG GET says it outright — *"you have an active session you haven't logged
out from"*. So waiting for a `sold` verdict before signing out is a deadlock: the verdict is
gated on the sign-out, and the sign-out was gated on the verdict.

It was not a theoretical deadlock. **An automated run had never signed out of anything.**
`settle()` accepts only `sold` or `duplicate`, and neither buyer's receipt classifies as
either — both read `unknown`, so the door was never even knocked on. Every completed sale in
this system's history went through the *manual* path, which signs out.

So there is a second door, and it opens on **evidence plus a standing instruction**:

* **Evidence** — `offers.handover_ack_at`, set from the buyer's own message naming *this*
  number back to us (`Account received … Price ( 0.65 )`). Parsed as a fact by
  `buyer_messages`, never by a marker, and the phone must match: both bots confirm other
  accounts unprompted, and reading one of those as our receipt would destroy the wrong
  credential.
* **Standing instruction** — the buyer's `requires_sign_out`. The operator's switch, visible
  on the Buyers screen. Off, and a receipt destroys nothing.

Everything else about the door is unchanged: dry runs never settle, safe mode still blocks,
the run's confirmation token must name the account, and the sale is still written before the
credential is destroyed.

**Cost, stated plainly because it is real.** Signing out on the receipt means signing out
*before* the money is confirmed. When TG-Lion later answers `Freeze … No Add` — one in eight
on 2026-08-24 — that account is gone, unpaid, and unrecoverable. The alternative is that
neither buyer ever pays for anything sold automatically. The manual path has always accepted
exactly this risk; this makes the automated path honest about accepting it too.

**Also from this:** the account is marked **held**, not sellable, from the moment the buyer
acknowledges it. If the door then refuses, nobody else can be offered a number the buyer is
already holding.

**Reconsider if:** a buyer starts crediting without a sign-out. Then `requires_sign_out` goes
off for that buyer and the first door is enough.

---

### D30 — A dry run does not hand the account over

A dry run existed to answer *"would this work?"* without risking anything, and it did not:
the interpreter had no idea a run was dry — only settlement did — so `submit_account` sent
the number and `read_otp` sent the login code, and the buyer could sign in and keep the
account. Every document prescribes a dry run as the mandatory rehearsal before a live one
(OPERATIONS §2: *"pick 3–5 accounts, run with dry_run = true, read every transcript"*), so
**following the instructions was itself a way to lose stock**.

A dry run now sends the buyer's entry command — `/sell`, or nothing at all for TG GET, which
takes an account with no command — and then records what it *would* have sent. The
conversation is opened, the pipe is proved, the transcript is real, and nothing changes
hands.

Two things follow, and both are why this is a decision rather than a bug fix:

* **A dry run stops counting against B6.** "One number, one offer" is about offers, and a
  dry run is no longer one — nothing was sent that the buyer will remember. That is what
  makes the documented ritual possible at all: dry-run *these* accounts, read the
  transcripts, then run *these same accounts* live. It could not be done before.
* **A dry run tests less than it used to.** It cannot tell you whether the buyer accepts
  your submission format, because it does not submit. That was **Q6**, and Q6 was closed by
  observation on 2026-08-25 — watching a real hand-off end to end — which is the right way
  to answer it. Spending an account to re-answer a closed question is not.

**Cost:** the last unproven step of an automated sale is now only proven by a live run, on
one account, watched. Which is what ROADMAP has always said the first live run should be.
**Reconsider if:** a buyer offers a sandbox number. None does.

---

### D31 — A reply is judged against the account it is about

The classifier matched words. It never compared the phone number *in* the buyer's reply to
the phone number of the offer in hand — and both chat buyers confirm accounts unprompted,
one line each, at whatever moment the money clears. So an unrelated
`Congrats +<someone else> Add 1$` landing in our await window read as *our* sale, opened the
door, and destroyed the wrong credential. Proven end to end before it was fixed.

The rule is the one `_handover_acknowledged` already applied to receipts, and the reason it
applied it there is written in **D29**: *"both bots confirm other accounts unprompted, and
reading one of those as our receipt would destroy the wrong credential"*. The same sentence
was true of markers and nobody had said it.

So: a reply that names a **different** account classifies as `unknown` — it tells us nothing
about this one, and unknown changes nothing. A reply that names **no** account is still
judged on its words, because "This country is full" is about the offer in hand. And
settlement re-reads the stored reply before it opens the door, so a verdict on the row is
never the only thing standing between a marker and a deleted session file.

**Cost:** a buyer that acknowledges without echoing the number would classify as unknown
forever. Neither observed buyer does; if one appears, the check is per-buyer and this is
where that switch would go.
**Reconsider if:** never. The alternative is a system that can be made to destroy any
account by a message about a different one.

**Amended 2026-11-18 — the re-read does not overrule this number's own receipt** (the audit
of 2026-11-18, finding 2). The stored reply is the *last* line of the exchange, and the
unprompted lines this decision is about arrive after our receipt as readily as before it:
TG-LioN's receipt for this number, then its credit for another one, and settlement refused
the sign-out the receipt had made owed (**D29**) — at the run's door and again at *Settle*.
A line about another number tells us nothing about this one, in either direction. So the
re-read refuses only when the offer's own transcript holds no receipt naming this number;
when it holds one, the door stands on that receipt, which is the evidence **D29** names, and
the sale's *Buyer said* is the receipt rather than the other number's line.

---

### D32 — Price sync is split by source: channels near-real-time, bots hourly

The two price sources do not move at the same speed and do not cost the same to read, so one
cadence for both was wrong in both directions. A buyer's price **channel** is a live broadcast —
a new post *is* the new price the moment it lands, and reading only what is new is one small
request — so channels are polled every **60s** (`sync_price_channels`). A buyer **bot** has to be
asked (`/list`, `/cap`): a heavier conversational round-trip for a number that barely moves
inside an hour, so bots stay on the **hourly** `sync_prices_all`. This is how the near-real-time
intent of **D21** is delivered in practice — a per-minute incremental poll, not an always-on
subscriber.
**Cost:** two jobs and two cadences; `SCHEDULER_EVERY_TICKS` dropped 120 → 40 so a minute job is
actually reached.
**Reconsider if:** a bot starts pushing prices, or a channel becomes as slow or costly to read as
a bot ask.

---

### D33 — Channel reads are incremental, never a replay

A 60-second poll (**D32**) is only affordable if each tick reads almost nothing. So a channel sync
reads **only what is new** since the last parsed post, with a **180s overlap** to cover clock skew
and late edits and a **120-message page** cap — one small request per minute, not a 7-day /
500-message replay sixty times an hour. Parsing the fetched window as one list also keeps a burst
of historical posts from firing a *"fell 38%"* alert on their way past (**D26**).
**Cost:** a high-water mark to maintain per channel; a downtime gap longer than the overlap needs
a wider backfill.
**Reconsider if:** never.

---

### D34 — Account status is polled every 5 min, but only the operator's own accounts — never stock

`seller_health` was tightened 15m → 5m so a sign-out or flood-wait on a **connected** account
shows within minutes rather than a quarter-hour. It polls **only** the operator's own durable
accounts — the ones signed in as Telegram Desktop (api_id 2040) — and **never** touches stock.
Stock sessions are the fragile Android-app kind (api_id 6); polling them in real time is exactly
how Telegram decides a session is a bot and revokes it, which would destroy sellable stock to
learn something a verify already tells us. So stock status stays **event-driven** — updated on
verify, sell and scan — and only the durable accounts get a heartbeat.
**Cost:** a stock account's health is only as fresh as its last verify/sell/scan.
**Reconsider if:** never, while stock sessions are the fragile api_id-6 kind.

---

### D35 — Buyer books are per connected account

A buyer does not keep one balance for the operator; it keeps a **separate account — id and
balance — per operator Telegram** it has dealt with. So the books are read **through each
connected account** and tagged with it (`buyer_balances.account_id` and `.seller_account_id`,
migrations `a4f1c7e9d2b6` and `b5e2a1c8f3d7`), and the Buyers **by account** selector switches
which account's books the card shows. A single collapsed "buyer balance" would have summed or
overwritten figures that belong to different accounts — the same *two-sources-of-truth-for-one-
fact* mistake **D28**/the profile design exists to avoid.
**Cost:** a balance row per (buyer × connected account); *every account* must pick a
representative to show — the newest reading.
**Reconsider if:** a buyer ever unifies balances across the operator's accounts.

---

### D36 — Buyer books are read only along an observed route

Books are read **only where the account's own conversation scan has already seen that buyer's
bot** — the app never cold-messages a buyer from an account that has no history with it. The
discipline is the one that runs through **D5**, **D9** and **D16**: this system does not originate
contact the operator never made. A cold message is an unsolicited signal to the counterparty, it
can attach a fresh account to a buyer that never knew it, and it is exactly the kind of automated
reach-out that gets an account flagged.
**Cost:** a buyer the operator has messaged from only one account has books for only that account.
**Reconsider if:** never.

---

### D37 — Auto-recognise on connect is a pre-select, not a silent auto-attach

When an account connects, the picker matches the reachable chats against the operator's own
buyers and **pre-selects** the matches — **exact** for a bot (peer id or `@handle`), a strict
**likely** for a channel (the buyer's display-name or handle inside the chat title) — sorts them
to the top with a badge, and offers *Add all recognised* in one click. But it stops there: the
operator confirms every attach. The reason is **D22**'s reason — the channel once supplied for
NewOne was TG-Lion's (**C10**) — and a fuzzy title match that silently linked the wrong channel
to a buyer would feed the wrong prices into routing. Convenience up to the confirm; never past it.
**Cost:** the operator still clicks confirm on chats the app is already sure of.
**Reconsider if:** never — the failure it guards has happened once already.

*2026-08-29:* narrowed by **D38** — a match on a **pinned id** is not a guess and no longer waits
for a click. Title matches still do.

### D38 — A price channel the app already knows is attached by its pinned id, without a click

D37 stands for anything the app has to *guess*. What it never covered is a match that is not a
guess: the seeds carry each buyer's price channel by its **bare channel id** (TG-Lion's
`2335370166`, NewOne's `3962208686`), and a channel attached by hand on one connected account is
known by the same id on every other. When a connected account's scan finds one of those ids in
its chat list, the feed is attached to its buyer on the spot and audited
(`buyer.channel_auto_attached`). A bot the app knows is noted as reached; a buyer that was never
pinned gains its id from an exact `@handle` — an existing pin is never moved (**B13**). A title,
however much it resembles a buyer's name, still only earns a *suggested* badge in the picker.
Asked for by the operator on 2026-08-29: a fresh account should not need the same clicks again.
**Cost:** a wrong id in the seeds would attach a wrong channel everywhere — which is why both ids
were read off the operator's own account, and why every auto-attach is audited.
**Reconsider if:** a buyer starts publishing on more than one channel at once.

### D39 — The buyer record: bot conversations and price-channel posts are stored, ninety days deep

The no-stored-content rule protects *people*: a person's chat, a group, an inventory account's
dialogs are metadata only, and reading them is live and never persisted. A buyer's bot and a
buyer's price channel are not people; they are the counterparties the business runs on, and what
they said — a receipt, a verdict, a price — is business record. On the operator's instruction of
2026-08-29 the last ninety days of both are read on connect (`TGSELL_BUYER_HISTORY_DAYS`) into
`buyer_messages` and `buyer_channel_posts`, with the real dates, and topped up every six hours;
every channel pass of the price sync leaves the posts it read behind as well. Each message is
annotated with what it was read as (`sold`, `received`, `frozen` …), each post with the prices it
carried, and those prices also run back into `buyer_price_history` under their *posted* date.
Nothing decides on the record yet: reconciliation, pricing and routing read what they read
before. It is the evidence the next features are built on.

### D40 — A chat's history leaves as a file, read live, and is stored nowhere

The drawer reads a chat live and keeps nothing; its download used to save only the page on
screen. On the operator's instruction of 2026-08-31 the download reads the last ninety days — or
a year — through the same door: the server pages the chat a hundred messages at a time back to
the window (`TGSELL_CHAT_EXPORT_DAYS`, capped at `TGSELL_CHAT_EXPORT_MAX_MESSAGES`), writes the
file in the drawer's layout, streams it with `no-store`, and forgets it. Nothing lands in a
table; the audit row says a read happened and how many lines. The no-stored-content rule is
about *persistence* in this database, not about the operator holding their own conversations —
a file on their disk is their business; a row here would be everyone's.
**Cost:** a busy bot chat is a minute of paging per download, in one request.
**Reconsider if:** downloads are wanted for many chats at once — that is a task, not a request.
**Cost:** two tables that grow — 6,389 messages and 633 posts on the first live read, and a chat
that fills the 3,000-message first read is paged back a hundred at a time until the floor; a
`(seller, peer, message id)` key keeps a re-read from doubling them. History is read only along
an observed route (**D36**), never by opening a chat.
**Reconsider if:** never for the scope — buyers' bots and price channels, nothing else — which is
itself the decision.

### D41 — Custody is unconditional; admission to inventory is not

*2026-08-31, on the operator's instruction: "we import only those accounts whose session is
alive."*

**Inventory means numbers that can be sold.** It had come to mean *files we hold*: 31 of the 50
accounts on the operator's laptop were revoked sessions, and every screen counted them as stock.
A dead session cannot be sold, cannot be verified into being sellable, and cannot be repaired
from here, so its row was pure noise in every total the operator reads.

The import is therefore two steps, and they answer different questions.

**Custody — unconditional.** Every readable pair is copied into the vault before anything is
dialled, exactly as before. Files are perishable: a delivery folder is a USB stick or a
registrator's dropbox, and a proof cannot be attempted at all without a local copy, because
Telethon writes to a `.session` on connect and **B20** forbids touching the source. Refusing to
take custody until an account proves itself would risk losing a good account to a bad afternoon.

**Admission — earned.** Then Telegram is asked, and only its own answer decides:

| Verdict | What happens |
|---|---|
| `ALIVE` | admitted — `sellable` |
| `NEEDS_2FA` | admitted — `locked_2fa`. The session *works*; we merely may not hold the password |
| `DEAD` | rejected — the pair moves to `data/quarantine/dead_session/`, the row is removed |
| `BANNED` | rejected — as above, under `banned_account/` |
| `UNREACHABLE` | **nothing** — the account stays exactly as it was, and is asked again |

The asymmetry in that last row is the whole safety of this decision. `UNREACHABLE` is a fact
about the network, not the account. On the day this was written every exit on the operator's
desktop was rejecting our credentials; a rule that removed anything not *proved* alive would
have emptied the inventory over one stale password.

**Rejection removes the row and keeps the evidence.** The pair is copied into quarantine with
Telegram's own verdict on it *before* the vault directory goes, and the audit row
(`account.rejected`) is keyed by the phone, so it outlives the account it describes. Nothing is
destroyed. Two guards: an account that is `offered` or `sold` is never rejected — the ledger's
record of what we did with a number outranks Telegram's later opinion of the session, and a sold
account is signed out on purpose, so it *will* read dead.

### D42 — A hand-sale that did not sell gets a recorded fate, not a permanent `sellable`

*2026-08-31, from a real hand-sale: +5356672616 was handed to TG GET, which answered "❄️ - The
account +5356672616 is frozen by the company."*

That is a refusal. The account was alive — a login code arrived — but no buyer will take it, and
recording a *sale* would be a lie. Before this there was no third outcome: the drawer could
record a sale or sign the account out, and nothing else, so a refused number stayed `sellable`
for ever, priced into revenue it could never earn and offered again on the next run.

**The fix is a disposition, not a new availability.** An account set aside by hand now carries
*why* — `frozen` · `banned` · `dead` · `deleted` · `waiting` · `duplicate` — in a nullable `accounts.disposition` column,
while its `availability` stays `quarantined`. Keeping the two axes apart is deliberate: `banned`
and `dead` are already :class:`Liveness` values set by *verification*, and folding the operator's
manual verdict into `availability` (or `liveness`) would have made one word mean two things — the
exact `Free`-inside-`2fa` confusion **D41** and the two-axis model exist to prevent. A fate is a
*reason for quarantine*, so it lives beside quarantine.

**`waiting` and `duplicate` joined them on 2026-09-05 (§140).** The first four are all
verdicts: the account will not be sold. The sidecars in this stock carry a fifth state that is
not a verdict at all — `twofa_state: reset_pending` with *"Ends 2026-08-17 14:50. Must wait."*
in its note, or a `sessions_reset_due` still counting down — and the only bucket available for
it was `dead`. Filing a timer under `dead` is how stock gets written off while it is still
worth money, so `waiting` exists to hold it and is the one fate that is *expected* to be
released. `duplicate` is the other non-verdict: the same number reached inventory twice, which
is a bookkeeping fact and not a fault of the account. Neither needed a migration — the column
is `VARCHAR(32)` with no CHECK constraint.

**Four properties, each chosen deliberately:**

- **Reversible.** A fate is a re-label with no Telegram call — a frozen or dead session is
  worthless to sign out anyway — so *Release* clears the disposition and returns the account to
  `sellable`, exactly as it clears a hold. A misclick costs one click.
- **Kept, not removed.** Unlike **D41**'s `reject_account`, which deletes the row when *Telegram*
  refuses an account, a fate the *operator* records keeps the row and its files. `deleted` too:
  the operator chose "a labelled record" over a hard removal, so a deleted account is a row under
  the Deleted tab, not a gone one.
- **Distinct from D41.** Telegram refusing an account at verification (no row, pair in
  `quarantine_items`) and the operator marking one frozen (row kept, `disposition` set) are
  different events with different evidence, and the screen keeps them apart.
- **Named in its own audit line.** `set_availability` records `account.frozen`, not
  `account.quarantined`, so the trail says which dead end a number reached.

The inventory bar grows a conditional tab per fate — **Banned · Frozen · Dead · Deleted**, each
appearing only when it holds something (§71) — and the *Set aside* tab narrows to the generic
remainder (`quarantined` minus the fated), so no account is counted under two tabs. What
overturns this: a buyer whose "frozen" is genuinely per-buyer rather than account-wide would want
the fate scoped to the buyer, not the account.

### D43 — An unreachable account is rescued with a fresh exit, not written off

*2026-09-01, from the operator watching an import leave accounts `unreachable`: "those are
unreachable — apply a new proxy, then verify, and if it's sellable move it automatically."*

`unreachable` is the one verify outcome that is **not** a fact about the account (**D41**): the
exit did not carry a sign-in to Telegram. Often that is the account's *individual* kookeey exit
IP being dead while the rest of its country pool is fine — and kookeey encodes the exit IP in
the credential's `session str`, so a different token draws a different IP
(**kookeey/DYNAMIC_PROXY.md**). So the recovery is to **compose a fresh session**, not to write
the account off.

`services/reproxy.py` (`reproxy_and_verify`, the *Fresh exit* action) composes a handful of
fresh sessions — a new IP in the account's **own** country, the `iso code` untouched — probes
them, points the account at the first reachable one, and re-verifies. A proved sign-in makes it
`sellable` on its own (**verification.OUTCOME_MAP**); there is no separate "move it to sellable"
step, which is the operator's own point.

Four properties, each deliberate:

- **Probe before verify.** An account is never moved onto another dead exit, and a verify — the
  slow, Telegram-facing step — is never spent through one. If no fresh session is reachable the
  account keeps its current exit and nothing is spent.
- **It names the failure it cannot fix.** `auth_failed` across every fresh session is the stale
  kookeey security identity, not a dead account (the 2026-08-27 outage) — so it says *fix .env*
  rather than retrying forever.
- **Recovery, not rotation.** This is the one exception to "one stable exit per account, never
  rotated": a *dead* exit is repaired, a *working* one is left alone. No schedule, no rotation of
  live exits — that would defeat the sticky-IP identity the sidecar's own session gives.
- **Country preserved.** Only the session token changes, so an account still dials from where its
  number claims to live. What would overturn this: a provider whose IP is not addressable from
  the credential (kookeey's is), where a fresh exit would need an API call this project does not
  make.

**The import does it without being asked** (2026-09-01). An import that leaves accounts
`unreachable` has not finished: the operator is handed an unexplained "awaiting proof" pile and
has to notice it and click. The import's own proofs therefore carry `retry_unreachable`, and a
verification that comes back `unreachable` queues exactly one `reproxy_and_verify` for that
account. **One**, bounded twice over — an idempotency key per (import, phone), and the fact that
the retry calls `verification.verify_account` *directly*, so its own result never re-enters the
verify handler and cannot queue another. A dead country pool costs one extra dial per account
rather than a storm.

Deliberately **not** extended to the manual *Verify now* or the nightly sweep: the operator has
the Fresh exit button, and a sweep that re-proxied every unreachable account would turn a
provider outage into a stampede. And the retry updates the **existing** row — it is a
re-verification of an account already in inventory, so no second record and no second copy of the
files can arise.

**Amended 2026-11-11 — the exit it is on is asked first** (review **T1**). *Unreachable* is three
misses, and this decision was written for one of them: the exit did not answer; or Telegram
named a flood wait; or Telegram went quiet after the exit had connected. The import's retry, the
ladder (**D88**) and the *Fresh exit* button sent every one of them here, and a fresh session
was composed for each. For the last two that is a new IP under a session that is signed in and
working — the move that made Telegram revoke sessions on 2026-10-20 (`lessons.md` §28), which
*Change proxy* and *Fresh exit* have refused at their door for a working account since
2026-10-21. So `reproxy_and_verify` probes the account's current exit before it composes
anything. If that exit carries a connection to Telegram it is kept, the account is verified
again through it, and the trail says so (`account.exit_kept`). A fresh session is composed
only when the current exit does not answer. **Cost:** an exit that answers the probe while
Telegram stays silent through it is no longer replaced by the app. Such an account stays in
its streak and is proposed after a week like any other; *Change proxy* is the person's way to
move it.

### D44 — The buyer sets the order, and one status field cannot carry it

*2026-09-01, correcting the model the screens implied.*

**The sequence is the buyer's, and it is not the obvious one.** Submitting a number does not
produce "Account received". The bot answers a number by *starting a sign-in*, which makes
Telegram send a code **to the account being sold**; the buyer then asks us for that code, we
read it and send it, and only *then* does the receipt come back:

```
submit the number → the buyer asks for the code → read it → send it → "Account received"
                                                                    → the buyer's own processing
```

The dialogues have encoded this since §77 — `submit_account` → `await kind=code_requested` →
`read_otp` → `await kind=received` — and §77 is what it cost to learn: a run that read the OTP
straight after submitting hunted for a code nobody had caused, gave up after three attempts, and
the buyer's request arrived seconds later. Nothing about that ordering is optional.

**So the live position is its own column.** `offers.stage` is written as the dialogue walks the
script, because `state` (the ledger's lifecycle) cannot distinguish *submitted* from *the buyer
asked* from *the buyer is holding it*, and without that distinction a normal five-minute wait for
a receipt is indistinguishable from a hang.

**And the dimensions stay apart.** An account can be *handed over* while the buyer is *still
processing* while the money is *pending* — three questions with three answers. They are already
separate facts in the schema and they stay separate over the wire: `stage` (where the
conversation is) · `state` (where the ledger is) · `verdict` (what the buyer answered) ·
`handover_ack_at`/`signed_out` (what happened to the credential) · the sale's
`verification_deadline_at`/`verified_at`/`blocked_at` (whether the money is ours). The single
word a table shows is **derived** from these in the UI; it is never the only thing stored. The
post-receipt half differs per buyer and is read from each buyer's own words, not a shared
assumption: TG GET runs an automatic timer (*"verified after 3600 seconds"*) and can block on our
live session (*"wait 24 hours"* — **D42**/§81), TG-Lion waits a per-country time and then either
credits (*"Congrats … Add"*) or freezes (*"Freeze … No Add"*).

**The code is never in the record.** The transcript is evidence an operator and a reviewer both
read; the login code is recorded as `«login code»` at the moment it is sent, and the live view
carries the same. What would overturn this: a buyer that credits on submission with no OTP step
at all — the stage list would gain a shorter path, not lose the one that exists.

**And the code is held for a beat before it is sent** (2026-09-01). It is captured, held for
`otp_submit_delay_seconds` — **1 s** by default, changed from Site Settings without a restart,
floored at 0.5 s (**D51**) and overridable per dialogue step —
and only then submitted. The reason is not politeness to the bot: *a code that has not been
submitted is an account that has not been handed over*, so a stop landing inside that window
actually stops the hand-over. Everywhere else in an offer a stop is honoured only **between**
accounts, never mid-settlement (**OPERATIONS §3**); this is the one point *inside* an offer where
stopping is still free, and it is worth a second to have it.

Small on purpose, in both directions: long enough to be a real window, short enough not to spend
the code's own lifetime (Telegram's expire in minutes) while the buyer waits. `0` restores the
old behaviour. **One code, one submission** — the interpreter is per offer and refuses to send
twice, so a code read for one account cannot be sent for another and a retried step cannot
double-submit.

**Removed, not tombstoned.** `deleted_at` exists on `accounts` and has never been written by
anything; there is no restore path, and the importer's duplicate check deliberately ignores it to
protect the vault directory. A tombstone would therefore answer "previously deleted" for ever.
Removing the row means re-delivering the folder re-imports the number and asks Telegram again —
which is exactly what should happen if it is ever re-registered.

**Cost:** an account's `account_events` cascade away with its row, so the per-account history of
a rejected number is gone; the audit trail and the quarantined pair are what remain. The import
report counts custody, not surviving rows, so its denominator does not shrink as accounts are
refused.
**Reconsider if:** the operator wants dead stock reported *as* stock — the loss in dollars is a
real question (**[Q1]**), and it would then want a table of its own rather than a return to
`accounts`.

---

### D45 — A hand-sale is reserved on the server, and the reservation becomes the sale

*2026-09-01, from the sell-by-hand audit.*

**A sale that only a browser tab knows about is not a sale the system can protect.** Opening
*Sell by hand* used to change nothing on the server: the first thing it POSTed was the finished
sale. Three consequences followed from that one fact, and they are the same fact three times —
a reload lost the sale, two tabs raced for one number, and an automated run's pre-flight saw a
plain `sellable` account and could offer a number the operator was mid-sale on. §69 found the
third, and fixed it in the **drawer** (`canSellByHand` excludes `offered`) while
`manual_sales.record` went on accepting `offered` — the guard living in the one layer that
cannot enforce it.

**The state to hold it in already existed.** `offered` has always meant *a buyer is being talked
to about this account*, which is exactly what a hand-sale is; inventing a `reserved` state
alongside it would have been a second word for one condition, and every filter, count and
pre-flight would have had to learn it. So `POST /accounts/{phone}/manual-sale/start` creates an
`Offer(source="manual")` with no verdict and moves the account to `offered`. That offer *is* the
reservation: `open_reservation` is "the manual offer with no verdict yet", and it is the whole
mechanism.

**Idempotent, because the alternatives are worse.** Starting twice returns the same reservation,
so a reload, a double click and a second tab resume one sale instead of opening two. And on
`record`, the reservation is **reused** rather than joined by a second offer — one hand-sale is
one offer, so the timeline the operator started is the row that ends up carrying the verdict, the
price and the sale.

**Giving it back is bounded three ways.** *Cancel* on close, restoring what the account actually
was (a `held` account returns `held`; it is read from the account's own `offered` event rather
than stored a second time on the offer). The `release_abandoned_sales` job every 15 minutes, for
the drawer closed by closing the tab — a reservation costs nothing to make and is made by
accident, so without a reaper an account could sit out of stock for ever. And cancel **never
overrides a fate recorded meanwhile**: the drawer can end with *frozen* and then close, and
restoring `sellable` on top of that would silently undo what the operator had just recorded.

**Amended 2026-11-11.** Giving it back stops at the login code. Once one has been read for
the sale, closing the drawer and the reaper both **hold** the number (**D98**, amended), and
start-up recovery no longer closes a reservation at all.

**Cost:** the account leaves `sellable` the moment the drawer opens, so inventory counts move on
a sale that may not happen, and an operator watching the list sees a number go `offered` before
anything is agreed. That is the honest reading — it *is* spoken for — and it is the price of the
guarantee that nothing else takes it.
**Reconsider if:** hand-sales are ever run by more than one operator against one server, where
the reservation should name *who* holds it rather than only *that* it is held.

---

### D46 — The session that blocks a sale is the one we do not own, and we count it rather than kill it

*2026-09-01, from the forensics on two refused sales.*

**The evidence first.** TG GET refused `+34691448320` and `+5977438119` with *"you have an active
session you haven't logged out from. Please wait 24 hours"*. Our own session was not the cause,
and the record proves it: `offers.signed_out` is true for both, each carries an archive manifest
and a `settlement.signed_out` audit line **five seconds** after the sale, the vault holds no
`account.session` for either (`log_out()` deleted it), and TG GET's window did not close until an
hour later. There is no client cache, no pool, no reconnect and no keep-alive anywhere in the
process — every client is opened per operation and closed in a `finally`.

**So the session was one nobody was counting.** A resold account carries the registrator's login,
and often an earlier buyer's attempt. `authorizations()` — *"Other live sessions. TG GET refuses
to pay while one exists (**B7b**)"* — has existed in the port, the Telethon adapter and the fake
since P1 and had **no callers**. The one number that decides whether a sale can complete was
never read, never stored and never shown. **N22** again: a capability with no control is not a
feature.

**Counted, not killed.** **Q10** asked whether the app may reset an account's other
authorizations and answered *no*, and the forensics say why that answer is right rather than
merely cautious: by the time a sale is settled the buyer has signed in, so *their* session is one
of the "others" — resetting would revoke the credential we just sold. Before the sale it destroys
sessions we do not own and cannot account for. So `accounts.other_sessions` records what was
live at the last verification and the operator decides.

**Read where the connection is already paid for.** The count is taken during `verify_account`,
beside the snapshot, for the same reason: it is the one moment the account is open. It can never
change a verdict — an account is not unreachable because Telegram would not list its sessions —
so the read has its own guard and a failure leaves the previous count untouched. `NULL` means
nobody has looked, which is a different fact from `0` and is drawn differently.

**And it is shown before the number is handed over.** A seventh readiness check, network-free
like the other six because it reads the stored fact. The hand-sale drawer already leads with
readiness above step 1 — precisely because step 1 sends the number to a buyer and nothing reaches
Telegram until step 2.

**Cost:** the count is as old as the last verification, and a number clean an hour ago can have
been signed into since; the check says "at the last check" rather than implying it is live. Every
account imported before this reads *not checked* until it is verified again.
**Reconsider if:** an observation shows a buyer tolerating other sessions — the check would
become per-buyer rather than global. Or if **Q10** is ever revisited with a buyer's agreement,
in which case resetting belongs *before* the hand-over and never after it.

### D47 — The look is a ledger, and it is decided in one file

*Superseded 2026-11-04 by **D96** — the look is one neutral system, and a gate holds it.*

*2026-09-01, the visual identity pass (SESSION §95, UI-UX §10).*

**What it replaces.** Inter, an indigo accent, blue-grey surfaces, a navy rail and rounded
pills — the default every operator console ships with, and the one this app wore from §12. It
was competent and it belonged to no one; the operator's review of the first screens was *"looks
normal"* (§14), and every pass since had answered with features rather than with an identity.

**The choice.** The screen is a sheet of ledger paper: the pale green engineered for reading
columns of figures under artificial light, which is the operator's job, and the same sheet at
night as green-black — one design under two lamps, not two designs. Blue ink for anything
interactive, because a ledger has one colour that is not a verdict. IBM Plex Sans and Mono,
drawn together, with every figure in the mono. States drawn as stamps. The open page as a tab
cut from the page itself, over the rail's edge. A double rule above every total. The numero
sign for a mark. Each element is the accounting device that means the thing the screen is
doing; nothing on the page is decoration.

**Why one file.** Everything visual was already decided once — tokens in `styles.css`, the
vocabulary in `components/ui.tsx` — and this pass proves the architecture: ten screens changed
their identity through two files, the shell and the table, with no page rewritten. That is the
property to protect; a page that sets its own colour or radius breaks it.

**What it does not change.** Density (13px, 36px rows), the flat-colour rule (no gradients, no
alpha), colour reserved for meaning, both themes from tokens, bundled fonts, and every state
in §7. The green semantic stays green, the amber amber, the red red.

**Cost:** two font packages instead of two others; a screenshot harness rather than a mockup to
review it (`scripts/serve_demo.py`); one more thing a new reader has to be told — that the
stamps are states and the tab is the page — which §10 tells them.
**Reconsider if:** a second operator reads the green as dated rather than as paper, or a
buyer's script arrives in a writing system Plex Mono does not set. Either is one token.

### D48 — A confirmed run opens the door for its own accounts; safe mode stays on

*2026-09-01, the end-to-end review of the automated path (SESSION §96).*

**The problem it replaces.** Safe mode was a session-wide switch: `TGSELL_SAFE_MODE=false` in
`.env`, then a restart, before any live run could start — and nothing turned it back on. The
operator's first live run (§77) was made that way, the desktop is still owed its flip back
(TODO), and every screen that mentioned it sent the operator out of the app to a text file. From
the operator's chair the automated workflow read as *missing*: the modal said "safe mode is on",
the Settings tab said "edit `.env`", and a reviewed dry run led nowhere.

**The choice.** The hand-sale already had the right mechanism (§18): `safety.defuse(phone)`
opens a short, account-scoped window right before a sign-out and `relock(phone)` shuts it the
moment the sign-out finishes, so the guard is never left off. A live run now does exactly that,
per account, for as long as each is being offered — the window is opened before `_offer_one`
and shut in its `finally`, and every window a run opened is shut again when the run ends,
crash or no crash. Settlement is unchanged: it still asks `safety.active(phone)` and refuses
without a window. What makes the run a deliberate act is everything upstream of the window: the
buyer's live-runs switch (typed name on the Buyers page, reset by any marker change — **C1**),
the confirm token issued over exactly this set (**B15**), and the buyer's name typed again in
the sell modal — a tick naming the buyer and the count since **D90**. Three acts, all in the app, none of them an environment variable.

**What `TGSELL_SAFE_MODE` means now.** The *middle* rung of three. Since §106 the baseline
resolves **database override → `TGSELL_SAFE_MODE` → `True`**, and the operator moves it from
the Site Settings page without a restart; `/health` reports the resolved answer and the page
header draws it as a shield rather than a banner, because a standing state is not an event. *Off* removes the guard altogether, as before, and is never
needed to sell. The Settings tab says so.

**Why not keep the switch as a fourth act.** Because it was not an act, it was a state — set
once, forgotten, and reported by a banner people learn to ignore. A guard that has to be off
for an hour to sell ten accounts is off for the hour, for every account, including the ones
nobody asked to sell. The window is on for one account for as long as it is being sold.

**Cost:** a live run no longer fails fast on safe mode; it fails, if it fails, on the token or
the switch, which say what they are. The suite's three "refused under safe mode" tests became
three "sold under safe mode through its own window" tests.
**Reconsider if:** a run is ever observed signing out an account outside its confirmed set —
which the token and the per-account window are both there to make impossible — or if a
second operator needs a kill switch that is not per run, in which case the switch comes back
as a *pause*, not as a precondition.

---

### D49 — A buyer's opening command may be marked `once_per_run`

*2026-09-02, from the first three-account automated run (SESSION §117).*

**A reset is worth doing once per conversation, not once per number.** TG GET's dialogue opens
with `/start` and waits for the menu. `/start` is a *reset*: it puts the bot back at the top of
its own flow so the number cannot land in whatever the bot was left in, and it earned its place
when that bot was found sitting in its withdraw flow and answered a phone number with *"Sorry,
this is not a valid address USDT"*. Repeating it before every account cost a round trip each
time — 2 s at best, 11 s on one of three — to re-read a menu that had not changed.

Both steps now carry `once_per_run`. The run sets `chat_already_open` after the first account
is through and the interpreter skips any flagged step, silently. Migration `d1c8b47e6a92`.

**Why it is data and not a rule.** The two buyers differ in exactly this. TG-Lion's opener is
`/sell`, which is not a reset but the command that starts one sale, and it must run for every
number. A rule in the interpreter could not tell them apart; a flag on the step can (**D17**).

**Why skipping it is safe, specifically.** Not "the bot is probably fine". If the bot *has*
drifted, the number is answered with something the markers do not know, `buyer_acknowledged`
stays false, and **no login code is read or sent** — so the account is not handed over. That is
the same guard that held in the withdraw-flow case.

**Cost:** a bot that drifts mid-run wastes one number's offer instead of being reset out of it.
**Reconsider if:** a buyer is observed drifting *between* accounts of the same run often enough
that the wasted offers cost more than the round trips saved, in which case the flag comes off
that buyer's row — one edit, no code.

---

### D50 — The run reads the login code where the hand-sale reads it

*2026-09-02, from the run that could not sell (SESSION §115).*

**The account's own Telegram service chat first, then the listener, then the chat again.**
There are two ways to sell in this app and they read the same code from the same place. Only
one of them read it properly: `verification.read_login_code` — the *Get the login code* button
— had always asked the chat first, while `DialogueInterpreter.read_otp` called only a live
update listener, three times.

A listener fires when Telegram **pushes** a message, and a push that lands while the socket is
down is never delivered. These accounts dial through a residential SOCKS5 exit; on 2026-09-02
the run's connection to the account's data centre was being reset every few seconds, TG GET
said *"The code sent to number +963986686412"*, and three forty-second waits heard nothing
while the code sat in the chat the whole time. The operator then sold Brazilian numbers by hand
minutes later and the panel said *"It was already waiting in the account's service chat."*

The exit health probe cannot catch this and should not be expected to: both exits answered in
about 310 ms three minutes earlier. A probe is a short connect; holding an MTProto session open
for a forty-second wait is a different demand.

A miss now also says **which** of three things the chat held — a code older than the window,
recent traffic with no codes in it, or nothing at all — because those need opposite responses
and *"no login code arrived"* answers none of them.

**Cost:** one extra history read per attempt, on a chat that holds ten messages.
**Reconsider if:** never. The asymmetry between the two paths was the bug.

---

### D51 — The login-code hold has a floor of half a second

*2026-09-02, from the first fully automated sale (SESSION §116).*

**`MIN_OTP_HOLD_SECONDS = 0.5`, under the operator's own setting.** `otp_submit_delay_seconds`
is on the Site Settings page and can be taken to zero. Two reasons it should not reach zero,
and the second is the operator's own.

A code that has not been submitted is an account that has not been handed over, so the hold is
the last moment at which stopping is still free (**D44**) — and a zero-second hold is no moment
at all. And a bot handed six digits in the same instant it asked for them is not behaving like
the person these buyers believe they are dealing with.

It is a floor, not a value: the setting still defaults to a full second and the operator still
owns everything above the floor. A dialogue step naming its own `delay_s` is taken at its word,
because that is buyer data (**D17**) — and because it is what keeps a hundred dialogues in the
test suite from adding a minute to every run.

**Cost:** half a second per account that the operator cannot remove.
**Reconsider if:** a buyer is observed expiring codes fast enough that half a second matters,
which would be a buyer-specific `delay_s`, not a change to the floor.

---

### D52 — An exit no account dials through leaves service, and is not deleted

*2026-09-02, from a sweep that took six minutes (SESSION §112).*

**`proxies.retired_at`.** Custody and admission are separate (**D41**): every readable pair is
copied in and given its exit, and only then does Telegram decide. A number it refuses leaves
inventory and leaves its exit row behind, and nothing ever collected them. On the operator's
machine 97 accounts sat beside **254** exit rows; the hourly sweep dialled all 254, eight at a
time at eight seconds each, and took **6 min 18 s** — two thirds of it on exits carrying no
traffic, with the app answering a request in 7.9 s while it ran. The same leftovers made *"an
exit is not answering"* unable to escalate: 14 of 254 is a warning however many of the exits in
use are dead.

**Retired is not deleted, and that distinction is the decision.** The row holds a sealed proxy
credential and is named by offers and by history, so it stays — dated, readable, out of the
way. It is only out of service: not swept, not counted, not listed, not a reason for the
breaker to refuse a run. Attaching an account puts it back the same instant, in
`get_or_create`, which is what importing onto an old exit does. Migration `b3f7d2a19c84`.

**Retirement runs in its own committed transaction, before any dialling.** A write inside the
sweep would hold SQLite's single write lock from that write until the last dial — which is §96
exactly, where four unreachable exits was enough to fail every write the operator made
meanwhile with *database is locked*. Across 254 exits it would have been far worse than the bug
it replaced. A test asserts `check_all` leaves `retired_at` untouched.

**Cost:** an exit that nothing dials through today is not health-checked, so its first use
after a long gap is also its first test.
**Reconsider if:** exits are ever pooled rather than owned per account, in which case "in use"
stops being the right question.

---

### D53 — One dialog starts a run, and there is no rehearsal step in it

*2026-09-02, at the operator's ask (SESSION §115).*

**Three surfaces became one.** Starting a live run put a page of explanation on screen, offered
*Dry run* beside *Start selling*, and then stacked a second dialog on top that repeated the
count, the worth and the warning and asked for the buyer's name. The operator read the same
three facts twice and pressed the same button twice, and said the double stop was disturbing
the work. It was — and worse: **a warning shown twice is a warning read once.**

**The typed name stays** *(superseded by **D90**, 2026-09-18: a tick that names the buyer and
the count)*. It is the guard on the only irreversible thing this app does
(**D48**, UI-UX §9). It now sits in the dialog that already lists what it is guarding, in a red
panel directly above the button it arms.

**The *Dry run* button goes.** It was never a gate: the server's live blockers are the buyer's
`live_runs_enabled` switch and manual settlement, and a rehearsal lifts neither. It was a third
choice on a screen whose whole job is one decision. Two things followed and were done rather
than left dangling — the refusal message stopped prescribing a ritual that moves no flag, and
the Getting Started checklist dropped its `dry_run` step, because a checklist asking for a
button the app no longer has is one nobody can finish. Five steps now, not six.

Dry runs themselves are untouched: `POST /sell/runs` still takes `dry_run`, the console still
reads a rehearsal back, and every historical one is unchanged.

**Cost:** the rehearsal is no longer one click away, so a buyer whose wording has changed is
found on a real offer rather than a fake one. The per-account defuse window (**D48**) and the
stop-during-the-hold window (**D44**, **D51**) are what make that acceptable.
**Reconsider if:** a buyer changes its wording often enough that a live first offer costs more
than a rehearsal would, in which case the button comes back — but on the Buyers page, beside
the switch it would actually be informing, not on the dialog that sells.


---

### D54 — The board is one request, and it never shows a stage nobody reached

*2026-09-05, watching several selling workflows at once (SESSION §150).*

**The problem it replaces.** Runs overlap since §148 — one per connected Telegram account — and
the only screen that showed one was a modal opened from a row. A modal is singular by
construction: open the second and the first closes. So the question the operator actually had,
*"how are the three going"*, had no answer anywhere in the application.

**The choice.** A board at `/runs`, one card per workflow, fed by a single endpoint
(`GET /sell/runs/live`) rather than one `GET /sell/runs/{id}/live` per card.

That is the part worth writing down. The per-card build is the obvious one and it is wrong for a
reason that is easy to miss: `/live` carries **every offer's full transcript**, because that is
what a console needs. Five cards polling it every two and a half seconds to draw one line of
text each moves a few hundred kilobytes a second to render a sentence. The board's endpoint
selects six columns per offer, groups them once for every run on screen, and does one country
lookup for the handful of numbers that can actually appear.

**What the card may say.** The *Now* line is bound by **D44** exactly as the console is: it names
a real `Offer` at a real `OfferStage`, picked by the console's own rule — the first that has
started and has not reached `done` — so the two screens can never disagree about which account a
run is on. It is `None` for a finished run, because the last account a completed run touched is
history, and printing it as *current* is the board claiming work that ended.

The progress bar fills on **terminal offers, not `offered`**. `offered` counts what went out, and
the last account is mid-conversation when that counter moves; a bar built on it reads complete
while the buyer is still typing. Both figures are shown, because both are true about different
things.

**A tie that was opening the wrong conversation.** Found while pinning the board's order. Runs
were sorted by `started_at` alone, stored to the second — and starting three workflows takes
about as long as three clicks. Inventory opens the console on `runs()[0]` to show *the run you
just started*, so a tie there opened somebody else's conversation. Both list endpoints now order
by `started_at desc, id desc`.

**Cost:** two endpoints now answer "what is this run doing", and they must keep agreeing about
which offer is *current*. The rule is stated once in each and asserted in
`test_three_workflows_fit_on_one_screen.py`; a third screen asking the same question should read
the board's, not invent a third.
**Reconsider if:** a run ever puts more than one account in flight. The card shows exactly one,
which is true today and would become a lie by omission the moment `sell_run` fans out.

### D55 — A person signs in; the passphrase stays the key to the vault

*2026-09-05, adding people to an installation that had one anonymous operator (SESSION §156).*

**The problem it replaces.** Authentication was one secret and one word: the vault passphrase
opened everything, and every audit row said `operator`. Right for one human on one machine —
PRODUCT.md §4 said so, and asked only that the seam be built. The brief that arrived asked for
accounts, roles, teams, a profile and a sign-in history, and it arrived speaking a vocabulary
this project does not have: *Board*, *Tenant*, *Access Key*, *Portal*, *TUFER*. Nothing here
is called any of those. The mapping had to be decided before a line was written.

**The choice.** The passphrase **is** the access key, and it keeps its one real job: it derives
the data key (`infra/secrets`), and nothing else can. It is not replaced by a password and it
does not become an identity. A **person** — `users`: username, email, phone, an argon2id
password, a role, named grants — is what a session names from now on. Two facts the code had
always kept apart, `unlocked` (the process holds the key) and `authenticated` (this browser
may act), simply acquired a third: *who*. There is one installation per database, so *Board*
and *Tenant* are the installation, *Board Owner* is the first person to claim it, and
tenant isolation is a property the architecture has by construction rather than a query
filter. **TUFER does not exist** anywhere in the repository — code, docs, session log — and
nothing was invented to stand in for it.

**The path that existed still exists.** A vault with no `users` row opens with the passphrase
alone and is handed a *legacy* session that may do everything, exactly as on the morning this
shipped. The banner invites whoever holds it to claim the installation; the moment an owner
exists the passphrase stops issuing sessions and the sign-in form takes over. No data was
migrated to get there — the migration is additive — and an installation-wide second factor,
if one was enrolled, moves onto the owner at claim because only the owner could have
enrolled it.

**What a role means is a bundle of keys, not a grid.** Fifteen permissions named after this
application's own verbs — `sell.run`, `imports.run`, `vault.reveal`, `safety.override` — three
roles that bundle them, and grants on top for the member who needs one more thing. Three keys
belong to the owner and cannot be given away: granting permissions, managing admins, turning
a protection off. Every consequential route carries `require_permission(...)`; the browser
reads the resolved set to decide what to draw and decides nothing.

**The vault still locks with the last session.** An unattended unlocked app is an unattended
vault (SECURITY §4), and that rule predates people. Its consequence is stated rather than
hidden: after a sign-out that ended the last session, the next sign-in asks for the
passphrase as well as the password, and a member who does not hold the passphrase needs an
owner to have opened the vault first. The passphrase is the machine's key; opening it is an
owner's act.

**Cost:** two credentials on the sign-in form when the vault is shut; a person's first sign-in
after a restart is two fields, not one. A hundred routes still pass `actor="operator"`, and
the name is filled in by a request middleware rather than by each of them — a mechanism worth
knowing about when reading an audit row. No email transport, so an invitation is a temporary
password handed over in person, and a forgotten owner password is recovered from the machine
(`tgsell users reset-password`).
**Reconsider if:** the app is ever put behind TLS for more than one machine — then the vault
should probably open once per process from the owner's own credential rather than from a
passphrase typed into every browser, and `secure` on the cookie flips first.

### D56 — The default is a connected account, and a page's scope is an account

*2026-09-05, after the operator's review of Buyers and Sales (SESSION §159).*

**The problem it replaces.** The Sales page read *Sold by this app 848* above *64 sold by this
app*. Both were true. The old Telegram account had been disconnected, not deleted, so its row
stayed with 744 sales and the **default flag**; the pages that "follow the default" required it
to be connected, found nobody, fell back to *every account*, and hid the account picker because
only one account was connected. Meanwhile `earned_here()` — *held here* — counted the signed-out
row, so 848 was "sold by this app" by one definition and 64 (`source = app`) by another, and the
account the operator was actually signed in as could not be chosen anywhere.

**The choice.** Two rules, one on each side. On the server, **the default is a connected
account**: a disconnect hands the flag to the first other connected account or clears it, a
connecting account adopts it when no connected one holds it, and startup repairs a flag left on a
signed-out row once. In the browser, **a page's scope is an account**, and the account is the
one choice on the page: the connected account by default, every account the app holds offered
with its count — signed-out ones said so — plus *not traceable to an account* and *every
account*. The two-population "Every sale / Sold by this app" control is gone, and the words
*sold by this app* mean one thing, the source. The API grew what the pickers need: `by_account`
on the sales summary (unfiltered, so the counts do not move under a choice), `seller=none` on the
list, and `sales_by_account` on each buyer.

**What was kept.** `earned_here()` still means *a row the app still holds*, signed-out included:
a disconnect keeps the row for a reconnect, and its sales are the ledger's fact. The tests that
hold that stayed green. What changed is that the pages no longer hide the distinction behind one
word.

**Cost:** the summary runs one more grouped query; a card scoped to an account reads a second
pair of figures beside the all-time one. **Reconsider if:** the app ever sells through several
accounts at once as a matter of course — then a page's scope may want to be a *team* of accounts
rather than one, and the picker becomes a multi-select.

*Sharpened 2026-09-06 (§175): the page's widest scope is* here *— every account the app holds
— never the API's omitted shape. The operator deleted three Telegram accounts from the app,
opened* All Accounts*, and found the 779 sales that had gone through them; "only connected
accounts' information". Those sales stay on the books; the Sales page, the Dashboard and the
CSV export no longer show them.*

### D57 — The account is ours alone before it is handed over, and never after

*2026-09-05, from the forensics on six refused sales. Reverses **Q10** for one moment.*

**The evidence first.** Six TG GET refusals in two days — *"you have an active session you
haven't logged out from. Please wait 24 hours"* — every one on an account the app had provably
signed out of within eight seconds of the receipt (`offers.signed_out`, the archive manifest,
the `signed_out` account event), and every one on an account that carried **another device's**
session at its last verification. The split over fourteen days is perfect: of the sales made on
accounts with no other device, nine were paid and none refused; of the sales made on accounts
with one to fourteen other devices, **none was paid and every refusal was one of them**. The
operator read *blocked · sign out* on the Sales page and went looking for a sign-out bug. There
was none; there was a session nobody had ever ended.

**Whose session, and why 24 hours.** A resold account carries the registrator's login and,
sometimes, an earlier buyer's attempt. Telegram lets a session terminate the others only once it
has been signed in for a day (`FRESH_RESET_AUTHORISATION_FORBIDDEN`), and the buyer's session is
minutes old when it checks — so *"wait 24 hours"* is Telegram's rule, relayed. The same rule
binds us: the stock's own session can end the others only once *it* is a day old.

**The choice.** D46 kept the count and refused the reset, and named the one moment it would be
safe: *"resetting belongs before the hand-over and never after it."* This decision is that
moment, built. Before the first message of a run, and when a hand-sale is reserved, the account's
own connection lists the devices, signs the others out, and lists them again; only an account
that is alone goes to a buyer that requires it (`services/possession`). When Telegram refuses
because the session is too new, the account is parked as *Waiting* with the date it stops
applying, and the hourly `possession_sweep` puts it back and queues the reset — so a shared
account sells itself the moment it can, and nobody remembers a date. Two settings, on the Site
Settings page under *Selling*: the step itself (`sole_possession_before_handover`, on), and
whether a still-shared account may go out anyway (`offer_shared_accounts`, off). The step is
audited per account (`account.sessions_ended`), the devices are recorded beside the count, and
the offer says how many it ended (`offers.sessions_ended`).

**What did not change.** Nothing here runs after a receipt. Settlement's own sign-out stays
exactly where D29 put it, and a reset after the hand-over would end the buyer's login — which
is the half of Q10 that was right and stays right. A dry run touches nothing. The count is
still the fact everything else rests on, and it is still read on the same dial as the verdict.

**Words.** The Sales page and the sold-inventory pill now read *blocked · another device* with
the retry time, because *sign out* named the wrong actor and the operator believed it.

**Cost:** one more round trip on the account's connection before every live hand-over (two
reads and one reset, a few seconds), and the registrator's leftover session is ended by us
rather than by the buyer a day later. **Reconsider if:** a buyer is observed paying for a shared
account — the step would become per-buyer (it already only *stops* for a buyer that requires
sole possession) — or if Telegram changes the day-old rule.

**Amended 2026-11-11 — *never after* is asked, not assumed** (review **S3**). *"Nothing here runs
after a receipt"* was true of the run and of the drawer, and of nothing else. The hourly sweep
queued the reset for every *held* account another device was on, and *held* is also where a
handed-over number waits: for its sign-out, for a person to read an answer nobody could
(**D98**), or after a power cut. The task refused a sold account and nothing else. *Clear all
data* ends the other devices as its last step. Each of them could end the buyer's own sign-in.

One question now stands at all four doors, `possession.with_a_buyer`. A number is with a buyer
when it is `offered` — except a hand-sale that has not got past its number, which is the moment
this decision is for — or `held` with its last standing offer waiting for a person. The sweep
lists such a number as *left alone*. A task that reaches one late dials nothing and says who has
it. The button and the clear refuse in the same words (`account.with_a_buyer`).

**What settles it.** A release is the person's word that the buyer does not have the number,
and the sweep takes it. An aborted offer written after the hand-over reached nobody, so it does
not hide the offer that left. Opening *Sell by hand* on a held number, which is how such a sale
is finished, does not either.

**Cost:** a number that was released and then held again by hand, with no offer since, is still
left alone until it is released. That errs toward the buyer, and nothing is lost by it. The
review's better fix — *held* split into *kept by the operator* and *handed over* — is not done
here: it changes every reader of the state, and **S5** needs it more.

**Amended again 2026-11-11 — any open offer, and a login code read** (a second read of the
first amendment). It asked two things too narrowly.

*Held with its last standing offer waiting for a person* missed an offer stopped inside the
sign-out door, which is `settling`: the sale written, the archive not verified. It also let
a newer row decide, and the history sync files a `settled` offer for every number another
buyer's chat mentions. A held number is now with a buyer when **any** offer of it is still
open: neither `settled` nor `aborted`.

*A hand-sale that has not got past its number* read the reservation's stage. A click moves
that stage, and a code read from the row's own action does not. *The buyer asked* is also
not the buyer signing in. What ends the hand-sale's own step is a **login code read** for
the number since the reservation began (`manual_sales.code_was_read`, from the line the
reader writes on the trail). Until then the step is allowed, the buyer asking or not.

**Cost, restated:** a number released, offered again, and then held with its old offer
never closed is left alone until that offer is closed or the number released. The sentence
names the offer. The first amendment let the newer offer decide.

### D58 — Prices have a history and a pulse: a step line, and a server-sent stream

*2026-09-05. The operator asked for "a pricing up and down graph" on Sales, and for prices
that "always update and are realtime".*

**The history was already there.** `buyer_price_history` has taken a row on every
observation since June — the hourly bot answer, the per-minute channel pass, every paste —
sixteen thousand rows on the operator's machine, and not one screen drew a line through them
(**M13**). A buyer cutting a country from 1.00 to 0.70 was invisible until the totals looked
wrong. `services/price_history` reads it three ways: one country's price per buyer as change
points (`GET /prices/history`), the last move per buyer × country (`/prices/changes`), and a
daily close per cell (`/prices/sparklines`). None of it writes.

**A price is a step, not a curve.** A price holds until the buyer moves it, so the chart draws
it flat between moves and vertical at them; a smoothed line would draw prices that were never
offered. Consecutive equal observations collapse into one point — sixty identical channel
reads an hour are one flat segment — and the last point is always the price as it stands
now, so a series never looks as though the price stopped existing. One axis, from zero; a
legend whenever there is more than one buyer; and the sales made in that country dotted at
the price actually paid, hollow while pending. A dot under its buyer's line is the *Paid
under quote* tile, seen where it happened. This is the fourth chart the roadmap allows: it
answers *is this country still worth selling into, and to whom*.

**Realtime is a stream, not a socket.** API.md §7 specified a WebSocket and nothing was ever
built; every screen polled and was correct. What was missing was latency, and the smallest
thing that buys it is `GET /events`: server-sent, one direction, cookie-authenticated, read
off the same tables the worker writes every two seconds from a cursor opened at connect. It
forwards `price.updated` (only when the price differs from the last the stream saw for that
key), `price.alert`, `sale.recorded` and `run.finished`. The browser treats each as *refetch
this*, never as truth, and keeps every timer — the Prices page's went from two minutes to
thirty seconds as the fallback. A poll of the database rather than a bus because the writer
and the reader are separate processes when the worker runs apart, and the tables already
carry every fact. The matrix opens on the countries we hold stock in, a zero reads
*unreadable*, and a row click opens the country's chart.

**Cost:** four cheap queries every two seconds per open shell; one more chart on Sales.
**Reconsider if:** a screen genuinely waits on a per-offer stage — then `offer.state` joins
the stream — or if two operators share a server and the polling multiplies, at which point
the cursor moves server-side and the stream becomes a fan-out of one poll.

### D59 — A cloud password we do not hold is cleared, on Telegram's own seven-day clock

*2026-09-05. The operator asked how the six Waiting accounts could be made sellable.*

**What they were.** Four of the six were TG GET *needs_2fa* verdicts: the buyer signed in
with our code and Telegram asked it for the account's cloud (two-step) password, which the
sidecar said did not exist and which nobody here holds. The readiness check for exactly this
(**R2**) had stayed green on every one of them, because `twofa_present` was only ever written
by the importer — a buyer's refusal, or Telegram's own `SessionPasswordNeeded`, changed
nothing on the row. The roadmap listed *a clear-2FA workflow* under "later, when the locked
accounts are worth unlocking". They are stock; they were worth it the day they arrived.

**Telegram's word.** Verification now asks `account.getPassword` on the same dial as the
verdict and records `has_password` on the account. A NEEDS_2FA verdict does the same. The
sidecar's word survives only where Telegram will not say.

**Telegram's procedure, not ours.** From the account's own signed-in session,
`account.resetPassword` starts a seven-day timer — any device that knows the password can
decline it meanwhile — and, asked again after the date, removes the password. That is what
`services/cloud_password` does, as a task: the first answer parks the account as *Waiting ·
twofa_reset* with the date; the hourly sweep asks again on the day; only Telegram's *ok*
clears the flag, forgets any password we held, puts the account back sellable, and queues a
verification. A refusal (*retry later*) is written down and changes nothing. Cancelling is
one call and the account goes back to *locked*, because it still has a password. The drawer's
2FA row is the button, and `accounts.waiting_kind` is what lets the sweep tell this wait from
the D57 one.

**What it is not.** Never a sign-out, never destructive to the credential — the session stays
signed in throughout. It removes somebody else's password on an account that is ours to sell,
which is the same argument as D57, and it happens only when asked, one account at a time,
under `inventory.write`, audited.

**Cost:** one dial to request, one to complete; a week of waiting per account, which is
Telegram's price, not ours. **Reconsider if:** Telegram shortens or removes the timer, or a
recovery email is found on any of this stock — then the email path is the faster one.

### D60 — A team is a label on the person, not a page

*2026-09-05. The operator: "this page feels useless — I made a team and I am confused."*

**What Teams was.** Two tables, a page, a member drawer and seven routes, opening with the
one sentence the word needed: *a permission belongs to a person, never to a team, so putting
someone in a team changes what they are called, not what they may do.* That sentence is the
whole feature. The spec that asked for teams asked for them beside roles and permissions, and
D55 built the roles and permissions on the person — correctly, because a grant is audited under
a name and a team is not a name. What was left for a team to do was to be a word.

**The choice.** A word is a column. `users.team` is a free label — *night shift*, *Dhaka
office* — shown on the Users table, edited in the person's drawer and the *Add person* dialog,
filterable with `?team=`, and carrying nothing. The migration writes every membership on
record into it (the first team a person was in) and drops the two tables; `/teams` redirects
to Users. The other reading — a team that owns Telegram accounts and buyers, so members see
and sell only their team's stock — is real tenant isolation inside one installation, and it is
not built, because one operator sells here today and a scope nobody uses is a scope nobody
tests. If a second person ever sells from their own accounts, that is the feature to build,
and it starts from this column.

**Cost:** a page and seven routes gone; anyone who had made a team keeps its name on each
member. **Reconsider if:** two people sell from separate stock on one installation.

### D61 — The pace of prices is a setting, and the worker has a pulse

*2026-09-06. The operator asked what the Settings page was missing.*

**Three numbers that were code.** How often the price channels are read (a constant in the job
table), how often the bots are asked (`.env`, read once at startup), and how far a payout may
fall before an alert (a constant in `pricing`). Each is a decision about money — a slower read
is a staler matrix, a lower bar is more alerts — and each needed an edit and a restart. They are
Site Settings under *Prices* now; a job may name the setting that sets its pace
(`Job.interval_setting`), and `jobs.due` and the alert read the running value, so a change on
the page moves the scheduler within a tick.

**An absence with a date.** A worker that stops is the one failure every screen was blind to:
prices stop moving, reconciliation stops, the sweeps stop, and nothing says so, because a
missing tick is not an event. The scheduler now writes a heartbeat every tick; `/health`
reports it beside the process-local `worker_running`, and a heartbeat five minutes old is a
critical notice. The same endpoint carries the database size, the free disk, the schema
revision and the copies in `data/backups`, and the Settings page shows them on a *Diagnostics*
card that reads and never sets. Restoring stays a command: a restore over a live database is
the one move the page will not offer.

**Cost:** one settings read per scheduler pass; one `settings` row rewritten every twenty
seconds. **Reconsider if:** the worker moves to its own process on another machine — the
heartbeat then needs the shared database, which it already uses.

### D62 — A buyer's refusal after the hand-over is read, and a spam refusal is a fate

*2026-09-06. The operator watched a run say "Signed out" nine times for numbers TG GET had
refused.*

**What the buyer actually does.** TG GET takes the number, asks for the login code, signs in,
answers *"Account received … Price ( 0.40 )"* — and then, seconds to a minute later, **edits
that bubble** into `📵 | Number +… rejected due to spam! 🔓 : TGX0gQ`. The run reads the
receipt, signs the account out (**D29**) and moves on; the edit lands on a message nobody is
watching. On the record it then parsed as nothing: the one spam pattern was BOT - STAR's, with
the word *is* in it. Seventeen such refusals sat on this laptop with no event kind, every sale
behind them *pending*, every account *sold*.

**Read it wherever it arrives.** One pattern for both wordings, with the `🔓` code kept on the
event. A marker for TG GET, so a refusal that lands inside the dialogue is a verdict. And the run
**reads the chat back** after every settlement, and again for a minute after its last account
(`run_listen_seconds`), storing what it finds on the record and applying it through the same
record pass the six-hourly job runs — so the console row turns to *Refused* while the operator is
still looking, and a refusal that arrives later is caught by the next pass.

**What a refusal after the hand-over means**, in one place (`app/server/services/refusals.py`):
the sale is void (`rejected_at`); the offer closes on the buyer's word — a sign-out that had
failed is *not* retried, because the retry would destroy an account the buyer has already
declined, and settlement refuses a `rejected` verdict outright; and the account is set aside as
**frozen** with a dated note saying who refused it, whether our session was already gone, and the
buyer's code. *Frozen* rather than a new word, because the operator's own *Frozen or banned*
button already files spam-blocked stock there.

**Nothing is owed on a refusal.** `sold` was terminal and settlement owned it; a refusal after
the hand-over is the one other door out of it, opened only by the buyer's own message.

**Cost:** one history read of one bot chat per settled account, plus up to a minute at the end
of a run; one row per new message on `buyer_messages`. **Reconsider if:** a buyer refuses hours
after the receipt rather than seconds — then the record pass is the reader and the run's
listening is decoration; or if what the `🔓` code unlocks turns out to be worth acting on
(**Q17**).

### D63 — The record is read every five minutes, and the screens follow the connected account

*2026-09-06. The operator asked for the profile's Buyer history to be read every five minutes,
for prices that move as the channels do, and for every connected page to be faster and truer.*

**What was slow.** The buyer record — everything a buyer's bot has said to a connected account,
which is what verifies a sale, voids a refused one (**D62**) and fills the Buyer history tab —
was topped up every six hours. A credit the buyer sent at 10:05 reached the Sales page at 16:00.
The tab never refetched on its own; the Sales page never heard a sale settle; a connected
account's chat counts were the day it was connected; BOT - STAR's balance read *not read*
because its wording was unknown. Prices were already live (**D58**); nothing else was.

**The top-up is a setting** — `buyer_history_seconds`, five minutes, under *Prices and the
buyers* — and it is cheap enough to be one: a top-up now asks Telegram only for what came after
the newest stored message (its own `min_id` cursor, less fifty so an edited receipt is seen),
which is one request per chat that comes back empty most of the time, where the old read paged
five hundred messages the record already held. Reconciliation follows every top-up that stored
something, as before.

**The screens follow the fact, not a clock.** The live stream carries six more events —
`record.updated`, `sale.updated`, `seller.updated`, `account.updated`, `books.updated`,
`sync.finished` — each a fact the worker writes on its own schedule, and each screen refetches
on it: the Buyer history tab and the profile card, the Sales page and its tiles, the Buyers
cards, the Inventory table, the sync history. A sale's state is *compared*, never clocked,
because the record pass stamps a sale with the buyer's own message time, which can be hours
before the stream opened. The timers stay underneath as the fallback.

**The chat list is re-read hourly**, and a completed scan writes the card's counts. **BOT -
STAR's balance parses.** The Sales page gains a *Refused* tile and filter (D62 made the state
real and nothing showed it); the Buyers card a *Lately* line — the day's trade, from the record
— and the refusals beside its sales.

**Cost:** one history request per buyer chat per five minutes per connected account, one
`dialogs` read per account per hour, and seven cheap queries every two seconds per open browser
tab. **Reconsider if:** Telegram answers a top-up with a flood wait — the setting's floor is
sixty seconds and its default five minutes for that reason.

### D64 — The price line is a monitor: every move beats, and the axis follows the values

*2026-09-06. The operator, of the price chart on the Sales page: "totally confusing, not
understandable, looks poor — modernise it; show the pricing up and down history, the bots'
prices up and down, like the heart monitor in a hospital, live updating." And: move it off
the Sales page onto Prices.*

**What was wrong with it.** **D58**'s step chart drew one country's price per buyer from
zero. A price lives between $0.40 and $0.55, so on an axis from $0 the moves flattened into a
line and the operator read *nothing happened*. And one country rarely moves — Venezuela, the
top seller here, moved twice in thirty days — so a per-country chart is a flatline most days,
while across the matrix the buyers moved **two hundred and twenty prices in a week** and no
screen drew one of them. The chart answered "what is Venezuela worth" and was asked "what
are the bots doing".

**The choice.** Two shapes on the Prices page, the screen where the routing decision is
made, one window between them (24h · 7d · 30d · 90d):

- **The pulse strip** — one lane per active buyer, a flat line that beats once per move: a
  spike up in green for a rise, down in red for a cut, its height the size of the move, the
  newest at the right edge where *now* is, and a head that pulses while the feed is live. A
  buyer that has not moved all week is a flatline, which is the true reading. Fed by a new
  `GET /prices/moves` — *every* move in the window, where `/prices/changes` keeps one per
  key for the ▲ beside a cell — and refetched the moment the stream says `price.updated`.
- **The trace** — the per-country line, kept, on an axis that follows its values with round
  ticks, every move marked ▲ or ▼ where it happened, a live head at *now*, the sales dotted
  at the price paid. The country is the one moving most in the window; a matrix row click
  traces it, and the modal the row used to open is gone.

Hand-drawn SVG like every chart here, flat fills, the theme through CSS variables, and a real
reading on hover — the buyer, the country, from → to and when.

**Cost:** one more endpoint, walking up to a window of a twenty-thousand-row table once a
minute per open tab and once per price event; both shapes re-render on every `price.updated`.
**Reconsider if:** the history table passes a few hundred thousand rows — then the walk
moves into SQL (`LAG` over buyer × country) behind an index on `seen_at`.

*Superseded the same day by **D67**: the pulse strip and the hand-drawn trace lasted one
look. The endpoint, the window and the per-buyer colour stayed.*

### D65 — The bell carries news; the pages carry states

*2026-09-06. The operator, of the bell: "always showing notifications — why? Think about how
user-friendly and important things to add, and remove the unnecessary, disturbing things."*

**What it was.** One feed of standing states, rebuilt every minute: *59 numbers could not
become accounts*, *13 tasks gave up*, *6 replies nobody has read*, *4 price lines unreadable*,
*37 sales worth $23.45 inside the buyer's window*. Every one true, every one already on the
page that fixes it, and every one marked *new* again whenever its count moved — so the bell
read *3 new* every hour about the same five worries, and two of them (the price alerts, the
money inside its window) had no exit at all: nothing in the app acknowledged an alert, and a
sale inside its window is a wait, not a task. Meanwhile the things a person opens a bell for
— a run finished, a buyer refused two accounts, TG-LioN credited $3.40, an import took in
fourteen, fifty-six numbers left inventory — were nowhere in it.

**The choice.** Two kinds of item, told apart by `kind` on the feed:

- **News** (`event`) — read out of tables that already carry the time: `sell_runs.ended_at`,
  `sales.verified_at` / `rejected_at`, `imports.finished_at`, the audit row a Telegram refusal
  wrote, `price_alerts.created_at`. No table of its own, nothing invented. Two days deep,
  thirty at most, newest first; the key is the fact's own identity (`run:34`,
  `refused:tg_get2`, `import:8`), so reading it once is reading it, and a per-buyer item
  whose count grows comes back — which is what a growing thing wants.
- **States** (`state`) — as before, standing until fixed. The bell lists the warning-or-worse
  ones under the news, one quiet line each, and never counts them as new; a *critical* state
  is counted, ringed and drawn in full, because a door left open is news every time you look.
  An *info* state is the Dashboard's. One state was missing and is added: *money past the
  buyer's window* — the pending sale a person has something to do about.

The price alerts get their exit: a *Needs a look* strip on the Prices page with a *Seen*
button on `POST /prices/alerts/{id}/ack`, a route that had existed since §130 with no caller.

**Cost:** six more small queries per feed (a minute apart, per open tab), and a bell that can
be empty — which is the point. **Reconsider if:** a buyer's credits arrive one sale at a time
all day, so that *TG-LioN credited $x* comes back unread every few minutes; then the credit
item should be keyed by the hour it was read in rather than by its count.

**Amended 2026-09-18, §259 — a price cut's read is a fact.** The *Needs a look* strip went with
§172 and nothing replaced its *Seen*, so from then on no screen could close a price alert and a
`price_drop` never closed itself: the bell's *A buyer cut its price* stood for good, read or not,
whether or not the price came back. Read state still lives in the browser for every
other notice. A price-cut notice names the alerts it stands for (`alert_ids`), and marking it
read acknowledges them (`POST /prices/alerts:ack`). A `price_drop` also closes itself when the
price is back at or above where it fell from, and a `short_list` when a whole list arrives.

### D66 — A sale reads the same on every screen

*2026-09-06. The operator, of `/inventory?availability=sold` and `/sales`: "explore and analyze
both pages, check the tables, find the gaps and bugs, and use similar words."*

**What was wrong.** The Sold view and the Sales table are the same rows read from two
directions, and they had drifted into two vocabularies. *Paid* was a state on one screen
(*paid · waiting · blocked · refused*) and money on the other, whose state was *Verified*
(*verified · pending · refused*); a blocked sale read *blocked* here, *pending* there with
*blocked · another device* two cells to the right; the source read *run · by hand · buyer's
chat* on one and `app · manual · buyer_history` — the database's own words — on the other; the
Sold view had no quote, so a sale paid under quote looked like any other, and no window, so a
sale past the buyer's clock read *waiting* for ever; its *Sold* column was "1d ago" where the
Sales page gives the day and the clock; and the account drawer carried nothing about the sale
at all, because the list joined it (§147) and the detail never did.

**The choice.** One module, `components/sale.tsx`, owns every word both screens say about a
sale — *Quoted* and *Paid* are money, *Verified* is the four-state stamp, *not stated* is a
price never named, *Window* is the buyer's clock, *Source* is *run · by hand · buyer's chat*,
*Sold* is the day, the clock and how long ago — and both tables, and the drawer's new *Sale*
section, are drawn from it in the same order: **Buyer · Quoted · Paid · Verified · Window ·
Source · Sold**. The account row and the account detail carry the quote and the deadline; the
detail carries the sale for any state, so a frozen account's drawer says its sale was refused.
The Sales page keeps what is only its own — adjustments, the receipt drawer, the tiles.

**Cost:** two fields on every account row, and the Sold view is wider — eleven columns, with
the table's own column picker for anyone who wants fewer. **Reconsider if:** a third screen
starts drawing sales (the profile's Buyer history, the Dashboard) — it must draw from the same
module, or the drift starts again.

### D67 — The price chart is a trading chart, and the moves are a feed

*2026-09-06, an hour after **D64**. The operator, with the Prices page open: "both the graph
and the chart — I can't understand them, messy and boring and unreadable. Use a modern,
dynamic standard." And of the alerts strip: "don't show this as a section; update the
pricing table automatically."*

**What was wrong with D64.** The pulse strip drew a QRS spike per move on a flat line per
buyer. At three hundred and nineteen moves in seven days on four lines it was a smear; the
metaphor was the operator's, the drawing was mine, and the drawing did not survive contact
with the data. The trace was hand-drawn SVG with nine-and-a-half-pixel labels, dotted
gridlines both ways, arrows at every move, sales dots on top, and a live head — everything at
once, and none of it the way a person has seen a price drawn before.

**The choice.**

- **The moves are a feed**, not a chart: newest first, one line each, the new price stamped
  in its colour, the old one struck through, the difference, the time — with a count per
  buyer and a bar per day above it. A stream of events is a list; that is the standard, and
  it scales to a thousand moves where a strip scales to thirty.
- **The country chart is a trading chart**, drawn by TradingView's *lightweight-charts* —
  the first charting library in this app, against `charts.tsx`'s "no charting library" (which
  still holds for every other chart). A price over time has a standard drawing: a price
  scale on the right with the last value labelled, a time scale with dates and clock times, a
  crosshair that names every line's value, zoom and pan, and a step per move. Hand-drawing
  that well is a library's worth of work, and the operator asked for the standard, not for
  ours. The library paints a canvas, so the theme is read from the CSS variables at mount
  and again on every theme change; flat fills only; prices formatted by the app's own
  `money`. Sales are counted in the footer and left to the Sales page.
- **The alerts strip goes, and the parser learns.** Both lines on it were real shapes the
  parser did not know — NewOne printing the name and the amount in one column, and BOT -
  STAR's new one-country-per-post channel with the price two lines under the country. They
  are read now, and an alert about a line the parser has since learned retires itself on the
  next pass that reads it, because the channel pass re-reads the same posts every minute.
  A *delisted* alert retires when the country is listed again. The bell keeps its quiet
  *Price lines that could not be read* item for a shape still unknown; that is a developer's
  line to add, not an operator's button to press.

**Cost:** one dependency (~45 kB gzipped, MIT), one component that is imperative where the
rest of the app is declarative, and a theme that has to be re-read by hand. **Reconsider
if:** a second interactive chart is wanted that is not a price — then Recharts, and this
one may move to it.

### D68 — One account is five tabs, and the four the registrator console has are here

*2026-09-10. The operator, pointing at the sibling project — the registrator these accounts
arrive from, running on `:9999`: "in account page table last column … there have a column in
that column rows have open button when use click the open button then open a modal … in that
modal have three tab page session, sidecar and actions … in actions column have 4 things,
change proxy, sign out from other devices, clear all data and signout. I need all the feature in
our project in the inventory."*

Then, on the first attempt: *"Why added new button… also there have sell by hand icon and also
sell by hand button. Just add there also in have three dots button — need if user [clicks] the
three dot then there need to show singout, proxy change, clear all data, singout from others
device these options."*

**What was actually missing.** Two of the four already existed here and two did not. *Sign out
other devices* has been a row action and a run step since **D57**; *Sign out* is the sale, and it
has been settlement's single door since P3. But **an exit typed by hand** and **clear all data**
had no door at all — so before every hand sale the operator left this app, cleared the number in
the other console, and came back to a drawer that still described the profile Telegram had just
deleted. The worst of both: the act happened, and this app's record of it did not.

**The choice.**

- **The account drawer becomes five tabs**, the first three being that console's own, by its
  names and in its order: **Session · Sidecar · Actions**, then **Chats** and **Activity**, which
  are ours and fit inside none of them. It had grown to thirteen stacked sections and an operator
  looking for the exit scrolled past the sale, the readiness list and the fingerprint to reach it
  (the note in `TODO-NOW` — now `todo.md` — asking for exactly this is closed by it). An operator who works in both
  tools should not learn two shapes for one account.
- **No new *Open* button.** The first cut added one, because that console has one. The operator
  removed it: the row has been clickable since it was written, the `…` menu leads with *Open
  details*, and the hand-sale has its own icon in the same cell — a fourth door to one drawer is
  width spent on nothing. **The `…` menu carries the four actions instead**, which is the answer
  to "where do I do this from the table".
- **`POST /accounts/{phone}/exit`** takes the line a provider published — `host:port` or
  `host:port:user:pass`, plus the transport. Nothing dials in the request: the line is parsed (a
  malformed one is 422 and changes nothing), stored as a *new* exit configuration when the
  credential differs, and a verification is queued, because a proved sign-in is the only thing
  that says an exit works for this account (**B3**). Clearing it is its own `DELETE` and its own
  confirmation — that console reads an empty box as *remove the proxy*, one keystroke from *save
  this line*, and those two deserve different questions.
- **`POST /accounts/{phone}/scrub`** is *clear all data*: photos, bio and last name, username,
  contacts, drafts, every chat's history, the groups and channels, the block list, and the other
  devices last. Eight steps, each guarded on its own, because they are a dozen unrelated calls
  across several Telethon layers and one being unavailable in this build must not abandon the
  other eleven. The first name stays — Telegram refuses an empty one, and silently renaming the
  operator's stock is not what the button says — and 2FA stays, because removing a cloud password
  needs the password (**R2**, and **D59** is the way out of that).
- **A clear is not a sign-out, and the code says so twice.** Nothing in the path may call
  `log_out`; the report's last line is Telegram's own answer to *are you still authorised*, and a
  `False` there is logged as an error rather than swallowed. A test greps both the service and the
  adapter for the call. The account comes back exactly as sellable as it was, and the row follows
  it: username, last name, photo and chat counts are cleared in the same transaction that records
  the pass, so no screen keeps describing what Telegram no longer has.
- **Refused for `sold` and for `offered`.** A sold account is not ours; an `offered` one is
  mid-conversation with a buyer, and wiping its chats while a run reads its login code is two
  clients on one session at best and a lost sale at worst (**B23**).
- **The menu's *Sign out* opens the hand-sale.** In that console it is a bare `log_out` that
  files the pair under `sold` with no price and no buyer. Here a credential is destroyed by
  exactly one thing — settlement, sale row first, archive hash-verified, one call site, only for
  an account a confirm token names (**B7**, **I3**, WORKFLOWS §6). The item is where the operator
  expects it and honest about where it goes: *Sign out (record the sale)*.
- **The login code moves onto the Session tab**, because that console puts it beside the number
  and an operator selling in a buyer's bot with the drawer open should not close it for six
  digits. The reader itself became `useLoginCode`, shared with the hand-sale's step 2 — a state
  machine that hands over a credential is not a thing to keep two copies of. The freshness rule
  is unchanged: a code lives in the server's memory for five minutes, is handed over once,
  audited by digit count, and never written down (§86).

**This overrides a stated non-goal.** `PRODUCT.md §8` said editing inventory profiles was out of
scope unless a buyer required it (**[Q11]**). The operator requires it, and the alternative was
not "it does not happen" — it was "it happens in the other tool and this app's record goes
stale". §8 now says so.

**Cost:** one column (`accounts.scrubbed_at`), one migration, one gateway method with a real
Telethon implementation the suite cannot exercise against live Telegram (the fake models it,
including a refused step), and a destructive action reachable from two places rather than one.
**Reconsider if:** buyers start paying *more* for a lived-in account than a fresh one — the clear
would then be a price decision rather than hygiene, and it belongs beside routing.

### D69 — A refused number is set aside, not deleted; *Dead* and *Refused* were one question

*2026-09-10. The operator, with both views open —
`/inventory?disposition=dead` and `/inventory?refused=true`: "telegram answered dead: Telegram
holds no authorisation, that's means session dead. So import the number — if that number's account
holds no authorizations then keep it in the dead with note. This two pages meaning same things, so
combine them and remove the refused."*

**This reverses half of D41, which was itself the operator's instruction.** That decision was right
about the disease and went one step too far with the cure. Inventory had come to mean *files we
hold*: 31 of 50 accounts on the laptop were revoked sessions and every screen counted them as
stock, so a refusal deleted the row and kept the pair in `data/quarantine/dead_session/`.

**What the deleted row cost.** A number with no row cannot be a filter, a column, a sort or a
search — so it needed a screen of its own, and got one: a *Refused* view reading the quarantine
table, with its own endpoint, its own service function, its own React table, its own count query
and its own vocabulary. Beside it sat **Dead**, the fate an operator sets by hand from the
sell-by-hand drawer, answering the same question about the same kind of number in different words.
Two tables, two sources, one question — and the operator read them as one thing on sight.

**The choice.** A refusal now sets the account aside:

| | |
|---|---|
| `availability` | `quarantined` — outside every sellable count and every run's pre-flight, exactly as before |
| `disposition` | `dead` (`AuthKeyUnregistered`) or `banned` (`PhoneNumberBanned`) — the same two fates the drawer writes (**D42**) |
| `notes` | Telegram's own sentence: *"Telegram answered dead: Telegram holds no authorisation"* |
| the pair | **stays in the vault**, where the row points at it. Nothing is copied, nothing is moved |

So nothing D41 fixed comes back — `quarantined` was already excluded everywhere that matters — and
the second screen, its endpoint, its service and its table are gone.

**Three consequences worth stating.**

- **The way back changed.** It used to be a re-delivery: the row was gone, so the folder imported
  again and Telegram was asked again. A re-delivery is now a **duplicate** (**B1**), and the way
  back is the button every other set-aside row has — *Verify now*, on a row sitting in the Dead tab
  with Telegram's sentence on it.
- **A fate about the session ends when the session comes back.** A number that signs in again
  loses `dead`/`banned` and becomes sellable. Every *other* fate outranks a fresh sign-in and
  stands — a `frozen` account is one a buyer refused (**D62**) and a live session is not the buyer
  changing its mind, the way a `held` account stays held. Without that rule the row would have read
  *sellable* while still carrying the fate that filed it under Dead: sellable and dead at once, in
  two places, both true. A test caught it, not a screen.
- **The 193 numbers refused before today got their rows back**, by migration `b7c2e91d4a68`, from
  the quarantine evidence: the phone, the verdict in Telegram's own words, the delivery and the
  moment. It does not go digging in the files for a fingerprint an account nobody can sign into will
  never need. Rehearsed on a copy of the real database — 193 created, 160 removed again by the
  downgrade, 33 kept because reconciliation had already matched them to a buyer's own record of a
  sale and deleting one would take the only row tying that entry to a number.

**Cost:** the inventory total grows by every number Telegram has ever refused (97 → 290 here), and
that is the honest count of *numbers this installation holds* rather than of *stock*. **Reconsider
if:** the Dead tab grows past what a person will scroll — then it wants an age filter and a purge,
not a second screen.

**Found afterwards, 2026-09-10 (§206): "keeps the row" reaches further than the two counts that
were changed with it.** Nine tests were red at `d265e5b` and the import history was printing
arithmetic that does not add up.

- **`GET /imports` counted a set-aside account as admitted.** `refused` was updated for D69 and
  `admitted` — the query directly above it — was not: it counts every undeleted row, and a
  refused account now *has* one. A delivery Telegram rejected entirely came out as *"Imported
  11 · Admitted 11 · Refused 11"*, which is the exact contradiction the comment beside that
  query was written to stop. `admitted` now excludes the two fates **Telegram** hands down, and
  only those — an account the *operator* parked as Waiting was admitted and is still stock.
- **Nine tests still asserted D41's arrangement** — `_account() is None`, a pair in quarantine,
  a notice reading *"left inventory"* — across five files. The notice itself had been updated
  with D69 (*"cannot be sold"*, pointing at Inventory rather than Imports, because there is a
  row to open now); only its test was left behind. They were red at `HEAD`, verified in a worktree at `d265e5b` before
  anything was changed, so this is a gap in D69's landing rather than a regression from the work
  that found it. Rewritten to assert what D69 actually produces, and two of them now go through
  `inventory.refuse_account` rather than staging the old world by hand — staged by hand is how
  they drifted in the first place.
- **`AccountDisposition`'s own docstring** still said Telegram's refusal *"removes the row
  outright (**D41**); this keeps it, as a record"* — backwards about the thing the class is now
  the home of.
- **The import report's own count, found 2026-09-18 (§262).** `GET /imports/{id}/scan` still
  counted *refused* from the quarantine table, so it read 0 for every delivery after D69 and
  counted the refused rows as admitted — *"All 43 admitted · Refused 0"* beside *36 dead* on the
  History row one click away. It counts the rows now, by the History's rule, and its sentences
  send the operator to Inventory's *Dead* rather than to a quarantine nobody writes.

### D70 — A buyer that says it is under maintenance stops the run, before the number goes out

*2026-09-10, from the operator's own console during a live run to TG GET:*

```
00:00  sent   /start
00:00  buyer  -The bot is under maintenance, please be patient..
00:00  sent   +584249590984
       …Waiting for the buyer to ask · 00:28 and counting
```

**Three faults in three lines.** The maintenance notice parsed as **nothing**, so the script walked
past it into `submit_account` and handed a number to a bot that had just said it was not serving.
The wait then ran its full length on a code request that was never coming. And the run would have
repeated all of it for every number behind that one: the two-in-a-row rules that stop a run on
*errors* and on *blocked* do not fire on silence.

**The choice.** `EventKind.UNAVAILABLE` — the only event in `domain/buyer_messages` that is about
the **buyer** rather than about an account, and read before every per-account pattern, because no
other reading of that sentence is a better one. Then:

- it joins `NO_CODE_IS_COMING`, so the offer ends at the top of the next step — which is *before*
  `submit_account`, so **the number never leaves**;
- the offer is `aborted` with the reason, which keeps it out of **B6**'s "already offered" count:
  the same accounts run again when the buyer is back, with no *offer the one this buyer has already
  seen* tick required;
- and the **run stops on the first one**, `stop_reason = buyer_unavailable`, rather than on the
  second: a bot under maintenance answers every number the same way, and spending a second number
  to learn what the first already said is the whole cost this exists to avoid.

The pattern is deliberately narrow — `under maintenance` and `maintenance mode`. *Please be
patient*, *busy* and *try again later* are ordinary chatter, and a matcher loose enough to catch
them is one that ends a good run. A second wording is a second line in that file, added when a
buyer is observed using it.

**Cost:** one event kind, one flag on the interpreter, one branch in the run loop, and a stop an
operator has to read the reason for — which the console and the board now name in words
(*"stopped — the buyer is under maintenance"*) rather than printing the column value.
**Reconsider if:** a buyer starts saying it is under maintenance while still serving, which would
make this an expensive false stop.

**Amended 2026-11-11 — a mini-app buyer says it of the seller** (review **S6**). NewOne has no
maintenance sentence. Its app refuses the *seller* instead: not a member of its channel, no
permission to add accounts, `submit_throttled`, `account_action_not_allowed`. For a run each is
the same fact — the next number would be answered the same way — and each set the flag this
decision reads, on a path that dropped it. The stop now applies there, in two forms. *Before
the number,* the offer is `aborted` and out of **B6**'s count, as above. *After the number*
(`submit_throttled` at `send-code` or `sign-in`), that number did go over: its offer stands as
the buyer answered it, and the run stops there. The console's words for the stop are now
*"stopped — the buyer is not taking numbers"*, because *under maintenance* is untrue of a
seller who has not joined a channel. The offer's own row says which it was.

**Amended 2026-11-18 — after the number, in a chat too** (the audit of 2026-11-18, finding 3).
The chat path read the maintenance line wherever it landed and filed every offer it ended as
*before the number*: aborted, out of **B6**'s count, the account back to `sellable` — with the
number, and sometimes its login code, already in the buyer's hands. It now keeps the rule the
mini-app path keeps. Before the number, as above. After it, the offer is filed through the
ordinary path as the buyer answered it: **B6** counts it, a number whose code went is held for
a person (**D98**), one whose code did not stays for sale with the reason on its row. The run
stops either way.


### D71 — The four actions reach a whole selection, and the row menu keeps only what is its own

*2026-09-10. Asked for by the operator, in two messages: put the console's four buttons on the
selection bar, then take four items off the row's `…` menu.*

**The problem.** **D68** brought the registrator console's four per-account acts into this app —
*Change proxy · Sign out other devices · Clear all data · Sign out* — in the drawer's Actions tab
and on each row's `…` menu. Both are **per number**. An operator who had just ticked twelve rows
and wanted a fresh exit typed into all of them opened twelve menus and twelve dialogs; the ticking
was already done and then thrown away. Meanwhile that row menu had grown to thirteen items, four
of which had a nearer door somewhere else on the same screen.

**The choice.** Three of the four go over a selection through `POST /accounts/bulk` — the door the
fates and the holds already use — as `set_exit`, `end_sessions` and `scrub`. Each is a **loop over
the service the single-account route calls**, not a second implementation, so the guard, the audit
line and the queued task are the ones already tested. The batch's own contribution is one rule:
**one refusal is one refusal.** A `sold` account is not ours, an `offered` one is mid-conversation
with a buyer (**B23**), a number may not be here at all — each comes back named under `skipped`,
in the service's own words, and every other number still goes. Every refusal is raised before
anything is written, so the transaction the survivors share is never poisoned by one that failed.

Two things are settled before the loop:

- a `set_exit` line is **parsed once**, so a malformed line is a single `422` that writes nothing
  rather than the same skip repeated per account — and an empty box is refused as a request rather
  than read as *clear every selected account's exit*, which is what the other console does with a
  blank field one keystroke from *save*;
- `end_sessions` additionally requires **`sell.run`**. Its per-account route carries that key and
  `/accounts/bulk` carries `inventory.write`, and doing something to twelve accounts must never be
  the cheaper way past a permission than doing it to one.

**The fourth button is not copied, and this is where the two tools diverge on purpose.** There,
*Sign out* is a bare `log_out` that files the pair under `sold` with no price and no buyer. Here a
credential is destroyed by exactly one thing — settlement, for an account a confirm token names,
after the sale row is written (**B7**, **I3**) — so *Sign out* appears in the two honest bulk forms
that follow from that and no third: on stock that has not sold it **opens the batch hand-sale**,
because that sign-out *is* the sale; on sales whose sign-out never completed it re-runs
`POST /offers/{id}/settle` per offer — idempotent, same token, same hash-verified archive, same
safety window (**D48**) — behind **SIGN OUT** typed out, because a list of twelve numbers is not
read the way one number printed in a dialog is. A parametrised test asserts that `sign_out`,
`log_out`, `settle` and `sell` are all `422` on the bulk endpoint, so a future bulk revoke has to
be added deliberately rather than arrived at.

**And four items came off the row menu**: *Open details* (the row opens the drawer on any cell),
*Sell by hand* (the button immediately left of the `…`), *Verify now* (the bar's **Verify**, over
the ticked rows) and *Try a fresh exit* (the header's *Fresh exit · N*, every unreachable account
at once). Each is still one click away somewhere the eye already is; what is left in the menu is
what is only about that one number. Three conditions the menu had stated inline became named rules
beside `canSellByHand` — `canDial`, `canClearAll`, `canEndSessions` — because the bar asks the same
questions to decide what to grey out, and a rule spelled out twice is a rule that drifts.

**Cost:** three actions on one endpoint, one helper, two dialogs widened from `phone` to
`phones[]`, and a `line` field on `BulkAction` that only one action may send.
**Reconsider if:** an operator starts pointing large selections at one shared gateway as a habit
rather than as the dead-pool remedy the dialog warns it is — that is a per-account exit defeated
by hand, and the answer would be a server-side cap rather than a louder warning.


### D72 — *Shared* is a state with a name and a clock, not one of six faults

*2026-09-10. Asked for by the operator: put a filter on the Ready column, for **ready** and
**shared**.*

**The problem.** The Ready column names the first failed check in the row itself — *exit not
working*, *no cloud password* — which **§182** introduced precisely so seven identical amber pills
would stop conveying nothing. It could not be **narrowed to one**, so *show me only the shared
ones* meant reading 290 rows; and the pill for `other_sessions` read *another device*, which is
the hover sentence at pill length rather than the name of a state.

**The choice.** Two changes, one idea: readiness has *answers*, and an answer you can name is an
answer you can filter by.

- The heading carries a **multi-select of the answers actually present**, counted from the rows in
  view — `ready · 3`, `shared · 4`, `no cloud password · 1`. Built from the page rather than from
  the seven checks `readiness.py` can fail, for the reason the country and best-buyer lists are:
  a choice that matches nothing here is a filter that empties the table, and the operator has to
  pick it to learn that. It rides in the URL as `col.ready` beside every other client-side filter,
  so a link to *the shared ones* survives a reload. One function — `readyKey(row)` — is what the
  cell, the filter and the option list all read, and it is empty exactly where the cell draws a
  dash: readiness is a question about stock that could go out today, and a sold or quarantined
  account is not being asked it.
- The pill became **shared**, in `readiness.ts` so the Imports report says it too, and it is drawn
  **`info` blue rather than `warn` amber**. The other six blockers are faults somebody has to go
  and fix. *Shared* is a **clock**: the hourly `possession_sweep` signs the other device out the
  moment Telegram's one-day rule allows it and the row goes ready on its own (**D57**). Six ambers
  asked the operator to act on the one thing in that column that needs no action.

**And the automatic half was made visible.** The sweep has done this since **D57** and no screen
said so: the drawer drew *Can sign them out — from 11 Sept 01:36* beside a greyed-out button, which
reads as *come back tomorrow and press this*. The drawer now carries an **On its own** row, the
Actions tab says the button is a way of asking sooner, and the pill's hover says it in both
branches — the date while Telegram is holding it, *"on its next pass"* once it is not.

**Cost:** one filter, one `readyKey`, one word and one tone.
**Reconsider if:** the page needs *which check is in the way* across the whole inventory rather
than the page in view, which would mean a server-side parameter and an index behind it — the
filter is applied in the browser today, like *Worth*.


### D73 — A run files what it could not sell, in the buyer's own words

*2026-09-10. Asked for by the operator, and the two questions in it answered by them:
"after finish workflows move all unsold numbers based their conditions with buyer note that
will need to show the account row note column".*

**The problem.** A run ended and left almost nothing behind. Of the ten things a buyer can say
about a number, **one** was filed — a spam refusal arriving after the hand-over (**D62**) — and
the other nine put the account straight back to `sellable` with no fate and no note. So the next
run offered a deleted number to the next buyer; the only record of *"❄️ - The account is frozen
by the company"* was a transcript behind an offer id; and three of the buyers' commonest
refusals were not read at all:

| Reply | On the record | Was read as |
|---|---|---|
| `🔴 Deleted +… No Add` (TG-Lion) | 46× | nothing |
| `🔴 Spam +… No Add` (TG-Lion) | 41× | nothing |
| `Sorry, you must cancel two-step verification…` (TG GET, BOT - STAR) | 38× | nothing |

**The choice.** Three things.

**One table, keyed on the buyer's own event.** `services/outcomes.py` says where each reply puts
the number, and it is keyed on `EventKind` rather than on the verdict because the verdict cannot
tell these apart: a freeze, a deletion and a spam limit are all `rejected`, and they are three
different buckets. Markers decide what a run *does* — they are the operator's, editable, and
they gate the one-way door; the buyer's own message format decides where the number belongs
afterwards, and that is not a thing to make editable. `parse_event` gained `DELETED` and
`TWO_STEP_REFUSED` and the two TG-Lion patterns; re-parsing all 5,826 incoming messages on the
operator's record classified **125 that had been read as nothing and changed the reading of
none**.

**Only the number's own faults leave the pool.** Frozen, deleted, spam-limited and
cloud-password-refused are properties of the account: it will be refused the same way tomorrow,
so it is set aside with a fate and the tab it belongs to fills. *This country is full*, *you
have an active session you haven't logged out from* and *the bot is under maintenance* are not
— the first is the buyer's business, the second is ours, the third is nobody's — and none of
them will still be true in an hour. Those get the note and keep the number sellable. The
alternative, filing everything unsold, empties the Sellable tab after every run and asks the
operator to release stock by hand for reasons that have already passed.

**A duplicate waits for the last buyer** *(superseded by **D85** on 2026-09-15 — it is filed
at once now).* *"Number already exists"* is one bot's answer, not the
number's fate, and on this installation **205 of 242 priced countries have a second buyer** — so
quarantining on the first refusal throws that money away. The number keeps its note and its
place while any buyer that publishes a live price for its country has not been offered it; only
when the last one has does it become **Duplicate**, which is then a statement rather than a
guess. *Nobody prices this country right now* is deliberately **not** read as *everybody has
refused it*: a price list is re-read every hour and a country reopens on its own. Conflating
those two was caught by an existing test, which is exactly what it was there for.

**The note is the record, and it is appended.** One dated line per reply — who said it, what it
means, and then the buyer's sentence quoted verbatim and flattened to one line. Quoted rather
than paraphrased because it is the evidence a marker would be written against, and because
paraphrasing a bot's own wording is the thing this app exists not to do. Appended rather than
written, so an operator's own note survives a run; the same rule `refuse_after_handover` has
followed since **D62**.

*Added 2026-12-26 (`todo.md` §53, 2):* the rule holds in the other direction too. The app writes a line
at any moment, a buyer's answer an hour after the hand-over, and a person may have the note open just
then. What was typed went to the server as the whole note, and the line was gone. Now a line the box did
not show is kept, under what was typed. And a note is saved when its editor is left, by whatever way:
only Escape and *Cancel* throw the words away. The other choice was to ask *discard?* on the way out. It
was not taken: a note is two or three words, and can be put right in the same place.

**Nothing here signs anything out**, and nothing here touches a `sold` account: settlement is
the one door (**B7**, **I3**), and a number that reached this module did not sell. A dry run
files nothing at all — it never submits the number, so there is no answer to file it on, and a
rehearsal with consequences is not a rehearsal.

**One consequence had to be fixed with it.** The Inventory table's *Note* cell is an `<input>`,
and an `<input>` has no newlines — the browser strips them, so a two-line note rendered there
differs from the note on the server, and the cell saves on blur whenever the draft differs.
Clicking through a cell and clicking away would have saved the flattened version over the real
one. Multi-line notes were rare enough for that never to bite; now most rows have one. A note
with more than one line is read-only in the table — newest line, a `+N` for the rest, the whole
thing on hover — and edited in the drawer, whose editor is a `<textarea>`.

**Cost:** one module, two event kinds, three patterns, one branch at the end of an offer, and a
read-only Note cell for multi-line notes.
**Reconsider if:** the operator starts releasing filed numbers in bulk — that would mean a
bucket is catching something that is not a fault of the number, and the table is where to fix
it rather than the release button.

---

### D74 — The queue runs in lanes, and a lane that is full stops asking for work

*2026-09-10, on the operator's own words: "I need at the same time our system can do both
things — user imports numbers workflow running, also user run the automatically selling
workflows."*

**The problem it replaces.** They could not, and nothing about it was a safety decision. The
worker claimed a **batch**, `gather`ed it, and claimed nothing more until every task in that
batch had finished. Two consequences, and the operator met both:

* `import_path` was not a batchable kind, so while an import ran the loop claimed **nothing at
  all**. A run pressed during an import never began.
* Reverse the order and it is the same wall from the other side. A `sell_run` *was* batchable
  and is minutes of buyer conversation, so it held the batch window open and an import queued
  behind it waited for the buyer to stop talking.

So the answer was no in both directions, because the queue had one door. The same flaw wasted
slots inside a batch: three verifications finishing in four seconds left three idle until the
fourth one's forty-five-second timeout expired.

**The choice.** Every task kind belongs to exactly one **lane** (`app/server/lanes.py`), each
lane has its own width, and the loop refills a slot the moment its own task ends —
`asyncio.wait(..., FIRST_COMPLETED)` rather than `gather`.

| Lane | Width | What is in it |
|---|---|---|
| Standing over it | 2 | a login code, a settlement, an exit typed by hand |
| Selling | 4 | `sell_run`, `watch_hand_sale` |
| Importing | 1 | `import_path` |
| Proving stock | `verify_concurrency` (4) | `verify_account`, `reproxy_and_verify`, `conversation_scan` |
| Reading the buyers | 1 | the price passes, the books, the record top-ups |
| Housekeeping | 1 | the sweeps, the exit probe, the reconcilers |
| Owns the machine | 1, exclusive | `backup`, `purge_sessions` |

**The property worth writing down is a negative one.** A lane that is full contributes **no
kinds to the claim**, so its backlog is invisible to every other lane. An import beginning
while four hundred verifications are queued is not a priority that happens to work out — it is
head-of-line blocking being structurally absent. `INTERACTIVE_KINDS` still orders *within* a
claim, and it is now a tie-break rather than the only thing standing between an operator and a
fifteen-minute silence.

**Claiming did not change.** One short write, `claim_one`'s per-account guard (**B23**) and its
lease semantics exactly as they were. Only the running is parallel, because that is the part
that is a minute of network. A fill claims several tasks in **one transaction**, which matters
for correctness rather than speed: a task flushed as `leased` earlier in the fill is visible to
the account guard later in it.

**The exclusive lane is a drain, not a gap.** A backup taken while another task is writing a
session file is a corrupt backup. So when exclusive work is due, new work stops being admitted,
the lanes empty, and only then does it start. Waiting for a gap is not the same thing: on a
busy installation a gap never comes.

**Width is a ceiling; the balancer decides what is used** (`services/balancer.py`). Three
things in this app are scarce in ways a static number cannot express:

* **Connected accounts.** `run_offers` refuses a second run on an account that already has one,
  so claiming four runs with two accounts free means two `run.seller_busy` failures, two burned
  attempts and an exponential backoff. The sell lane now caps `sell_run` at the number of free
  accounts — *and only while accounts exist*. With none connected the run is let through to be
  refused by name, because *"Connect one in Profile first"* is a sentence an operator can act
  on and a spinner that never resolves is not.
* **Exits.** At most `verify_per_exit` (2) accounts dialled through one exit row at a time.
  Usually a no-op; it earns its keep on a delivery where several numbers arrived behind one IP.
  A crowded exit is **stepped over**, never blocked — it reorders the queue rather than
  stalling it.
* **Flood waits.** Every account here shares one official `api_id` (**V5**), so Telegram's wait
  is a fact about the installation. It is now caught in the worker's own failure path: the task
  is deferred past Telegram's own figure (a wait is not an attempt — it used to burn 2s, 4s, 8s
  and die inside a 517-second wall), and the **lane is halved**, widening back one slot at a
  time once the wait is over. That is AIMD, the control law every network this app talks over
  already uses: multiplicative decrease reacts as fast as the problem arrives, additive
  increase stops the recovery re-causing it.

**Two things had to be fixed before this was safe to widen.**

*The account lock protected nobody.* `_seller_lock` hung off the running event loop, and
`worker._call` gives **every task its own loop in its own thread** — so every task got a
private lock, and a private lock excludes nothing. The old scheduler hid it by keeping the
price passes away from the sell lane; this design puts them side by side deliberately. The lock
is now a process-wide `threading.Lock`, acquired off the loop, with a short wait: a run holds
its account for the whole run, so a watcher that *waited* would hold a worker thread for half
an hour and then do work that was half an hour stale. Failing is a retry; a stall is the only
outcome with no way out.

*The thread pool was narrower than the lanes.* Every in-flight task occupies one thread, and
`asyncio.to_thread` reaches for a pool of `min(32, cpu + 4)`. At the default widths that is
thirteen threads of work on a machine that might offer eight — the lanes would have been
*configured* wide and *silently* narrow, with tasks queued inside an executor where no screen
could see them. The pool is sized from the lanes at startup.

**And one cost had to be paid rather than hidden: busy is not broken.** With one connected
account, a price pass and a selling run now want the same session file, and the run wins — it
holds the account for its whole length. Under the old scheduler the pass simply *waited in the
queue*; under the lanes it is claimed, meets the lock, and would otherwise be a **failure**: an
attempt burned, 2s/4s/8s, and on the third one a dead task and a notice on the bell. The outcome
was always "no prices until the run ends" — the difference would be a column of red where there
used to be a quiet wait. So `SellerBusyError` is a *deferral* in the worker, the same shape a
flood wait gets, and `price_sync` finishes such a pass as **completed with a skip** rather than
failed. *In use* and *unreachable* need opposite reactions from an operator, and a screen that
spelled them the same way would train them to ignore both.

**And it is on a screen.** `GET /lanes` and a Lanes tab, built around the question the old
Scheduled-work tab could not answer: *is this lane idle because there is nothing to do, or
because something is in its way?* Those look identical from a task count and need opposite
reactions — so *queued* (due now) is a different column from *later* (a deferred retry, a flood
wait being sat out), **done/h** separates *busy* from *moving*, and the balancer's reason is
printed in words on the row.

**Cost:** the scheduler is a lane table and a fill rather than twenty lines, there are seven
widths to get wrong instead of one, and the balancer holds in-memory state that a restart
forgets — deliberately, because it describes what Telegram thinks of this process in this hour.
`test_a_serial_kind_queued_behind_a_parallel_one_waits_its_turn` asserted the **opposite** of
this and was rewritten: its guarantee moved from the scheduler onto the resource, which is where
its own docstring always said it belonged.
**Reconsider if:** one machine stops being enough. The lease design already supports several
worker processes against the same table; the lanes are then per-process and the widths need a
shared budget, which is a different decision and a bigger one.

---

### D75 — A program gets a credential of its own, bounded by the same matrix a person is

*2026-09-10: "I want to connect this project with API with a different project — realtime
pricing APIs, accounts informations APIs."*

**The problem it replaces.** It could not be done, and not because the endpoints were missing.
There are about a hundred and seventy of them and they already answer every one of those
questions. What was missing was a way for anything but a browser to authenticate: the app takes
a session **cookie** plus `X-Requested-With`, and another program has neither. Every
integration attempt would have ended at a 401 with nothing to try next.

**The choice.** `tgs_<prefix>_<secret>`, sent as `X-API-Key` or `Authorization: Bearer`. Both
spellings, because one is what an HTTP library does by default and the other is what a person
writing one line of curl reaches for, and the commonest reason a first integration fails is
that neither of those was the one implemented.

**A keyed request is exempt from the CSRF header and from nothing else.** That is not a
relaxation; it is the same reasoning that put the header there. It exists because a cookie is
*ambient* — the browser attaches it to any request to this origin, including one made by a page
the operator merely visited — so a second factor is needed to show the request came from our
own code. A key is never ambient. The only way it is on a request is that the caller put it
there, so a header alongside it would prove nothing the key does not already prove.

**What is not relaxed, in the order it is checked:**

* **The loopback guard runs first.** `LoopbackOnly` refuses every request whose `Host` is not
  this machine, keys included. A key changes *who* may call and never *from where*. Remote
  access is still a different product (**§193**), not a header — and this is the line that
  makes the feature safe to ship on an app that holds the vault.
* **Scopes are `services/permissions.PERMISSIONS`,** checked by the same `require_permission`
  on the same routes. Read-only is not a flag that could be got round: a key with no scopes is
  refused by every route that names a permission, with the same message a member gets. That is
  the default, and it is the shape a pricing feed wants.
* **A key cannot mint or revoke a key.** Those routes need a signed-in person, so a leaked
  `settings.manage` key cannot promote itself — the one escalation that would make a scoped
  credential unscoped.
* **An owner-only permission cannot be given to one at all.** It is owner-only because a person
  holds it and can be asked about it; a key is a string in somebody else's configuration file.

**The secret is shown once.** Not because storing it would be hard — because a key you can read
back off a screen is a key that leaks through a screenshot, and *"can this be recovered?"* and
*"has this leaked?"* are the same question asked twice. Losing it means minting another.

**SHA-256, and this is the one place in the app where argon2 is wrong.** Argon2 hashes people's
passwords here and should: forty bits of entropy, and stretching is what buys time against a
dictionary. This secret has 256, so there is no dictionary — the cheapest attack is guessing the
key, infeasible against either. What stretching *would* buy is 64 MiB of memory on every request
from a client polling a price feed. That trade is the wrong way round.

**The audit log names it** as `key:<name>`, resolved in the ASGI middleware — the only place
that runs in the request's own context, because FastAPI gives sync dependencies and handlers a
*copy* of it. Without that, everything a key did was written down under whoever happened to be
signed in, and *"who changed that setting"* had no answer for exactly the caller that most needs
one. **Revoked, not deleted**, for the same reason: the rows name it.

**One endpoint was genuinely missing**, and it is the pricing one. `GET /prices/best` — who pays
most for each country right now, best payer first, with every other buyer and the reason it did
not win. Everything it needs already existed and was reachable from nowhere: `POST
/sell/overview` answers the same question *about stock you hold*, so a country with no accounts
in it is simply absent. That is right for the sell dialog and useless to anything asking what
the market is doing. Real-time is the existing SSE stream (`GET /events`, **D58**), which a key
now opens — so a consumer subscribes rather than polls, and reads a REST snapshot on connect or
after a drop.

**One bug worth recording, because of its shape.** `parse` split the token on every underscore
and required three parts. `token_urlsafe` draws from an alphabet that includes `_`, so about a
third of minted keys had four or five parts and were rejected — a credential that worked or did
not depending on which random bytes it happened to be made from. It passed two test runs in
three. Split twice, not on every underscore.

**Cost:** one table, one service, four routes, a tab, and a second authentication path through
`require_operator` — which is the part to watch: every future change to that function now has
two callers to be right about, and the keyed one has no browser behind it to notice.
**Reconsider if:** the consuming project moves off this machine. That is not a bigger key, it is
TLS, a bind address, an allow-list and a threat model — the decision **§193** declined, and it
should be declined again or taken properly, never half-taken.

### D76 — A run holds the number it is dialling, and the queue can see that it does

*2026-09-10, from the run console: `+58424…984`, **Done**, **Failed**, "could not connect
through its exit: database is locked". Nothing had been sent. The exit was fine.*

**What happened.** The operator had a hand sale open on that number, asked for its login code,
got none, and closed the sale — which put the account back to `sellable`. The code read was
already leased by the worker, and `manual_sales._abandon_code_reads` says in as many words that
one already leased is left to finish: there is no way to interrupt a task mid-dial. Fifty-eight
seconds later a run picked the freed number up and opened the account's **own** Telethon client
on the same `.session` file. SQLite answers the second connection *"database is locked"*, and
the offer died before its first message.

**Two guards should each have caught it and neither could.**

* **The account lease** (`Account.lease_owner`) is what every dialler in the app takes before it
  connects — `verify_account`, `read_login_code`, `scrub_account`, `end_other_sessions`,
  `conversation_scan`, `reset_cloud_password`. A run did not, and neither did the settlement
  that signs an account out. `verification.verify_lease_seconds` was written around this exact
  rule and says what is at stake: two clients on one session file can leave the file **corrupt**
  (**B23**, **I6**). A lock is the lucky outcome; the unlucky one loses the account.
* **`worker.claim_one`** says it claims "the oldest due task whose account is not already
  leased", and it read *task* leases — so it could only see work that **names** one account. A
  `sell_run` names none, because a run is a batch over many numbers. The one guard written for
  precisely this was structurally blind to the one kind of work that holds several accounts.

Availability was doing the job by accident until then: a hand sale sets `offered`, a run only
takes `sellable`, so the two could not meet. **D74** did not create the hole — it widened the
window, by letting the interactive lane and the sell lane run at the same time — and closing
the sale is what opened it, because the account went back to `sellable` while a dial on it was
still in flight.

**The choice.** A run takes the same lease as everything else, and three things follow from it.

* **`selling.hold_for_the_offer`** is pre-flight's last question and its only write: it takes
  the account for the length of its turn under an owner named after the run, and a number
  somebody else is on becomes an ordinary pre-flight stop — an aborted row reading *"in use by
  read_login_code right now"*. Nothing is sent, **B6** does not spend the number on that buyer,
  and it is sellable again the moment the other job lets go. The run gives it back beside
  `safety.relock`, where that account's turn already ends.
* **`settlement.settle`** takes it too, *before* the sale is written, so a busy number is a
  clean refusal (`settlement.account_in_use`) rather than a sale on the books and a sign-out
  that did not happen. A run settling its own offer passes its own owner, which renews the hold
  instead of fighting it; a `settle_offer` task arriving alone mints one named after the offer,
  so a retry re-takes the same hold.
* **`claim_one` reads the account lease as well as the task lease**, which makes its docstring
  true. A task for a number a run is dialling is simply **not claimed yet** — still due, no
  attempt burned — instead of claimed and failed three times into a dead task and a notice. A
  quiet wait, which is what it was before the lanes. Tasks with no `account_id` are untouched,
  so `watch_hand_sale` still polls through a code read exactly as **D74** intended.

**A dry run holds nothing.** It opens no client, so it has nothing to protect, and holding the
number through a rehearsal would block the login-code read the operator is standing over for a
conversation that never happens.

**Startup gives every held number back.** The lease is released in a `finally`, so only a
process that *dies* leaves one — and on this machine that means a power cut. Nothing can be
dialling before the app has started, so `worker.recover_stale_leases` now clears account leases
whatever their expiry says. Without it the operator would come back up to a number the queue
would not touch and a run would refuse to offer, for up to twenty-two minutes, with no way to
see why. It already did this for task leases; it does both now.

**And the message stopped blaming the exit.** *"could not connect through its exit: database is
locked"* sends an operator to the proxy page for a fault that is not there. A lock on the
session file now says so.

**Cost:** one more thing a run can stop on, and one more reason a background task waits. Both
are visible and both name who to wait for. **Reconsider if:** an account ever needs two live
clients on purpose — it does not today, and the file format is the reason, not the policy.

### D77 — A hand sale moves to the buyer whose own chat proves it received the number

*2026-09-10, from `/sales`: `+584244951134` sold by hand, recorded to **NewOne** from the
drawer's buyer list by mistake, received and receipted by **TG-LioN**. Recorded here on
2026-09-11 from the code and the §210 entry; the session that built it wrote no decision.*

**What happened.** Every lookup in `reconciliation._apply` is scoped to the buyer *our row*
names, so TG-LioN's own receipt could not reach a sale filed under NewOne. Reconciliation did
what it does for a number it has never seen: it wrote a second, reconstructed offer beside the
sale. The books then held one sale naming a buyer with no record of the number and one offer
naming the buyer that had all of it — and the sale was on no page the operator could reach,
because a hand sale named no `seller_account_id` and `/sales` follows the connected account.

**The choice.** The books correct themselves from the buyer's own words, under six conditions
that must all hold, because moving a sale moves money between two buyers' ledgers:

1. **The message proves possession** — the code request, the receipt, the credit, or a verdict
   reached after signing in (`REBOOKING_PROOF`). A refusal to *take* the number (*country
   full*, *already registered*, *send the password*) proves the opposite and moves nothing.
2. **It is not from long before the sale** (`REBOOK_LEEWAY`, one day). A number Telegram
   refuses comes back on the next import (**D41**); a receipt from weeks earlier is about a copy
   that has already gone.
3. **This buyer has no sale for the number already** — `sales` is unique on (buyer, phone), and
   a buyer that already holds it on its own books settles the question.
4. **Exactly one open hand sale is a candidate.** Two, under two buyers, is a number that
   appears sold twice, not a dropdown mistake. *Open, or marked paid when the message is this
   buyer's credit* — amended 2026-11-12, below.
5. **Recorded by hand**, on the sale and on its offer. A run offers to the buyer it ran against;
   there is no field for a person to get wrong, so a sale the app made is never re-filed.
6. **The named buyer has never mentioned the number**, in its own chat or on any other offer.

What moves: the sale, its offer and the quote — a quote is a claim about what *this* buyer
advertises. What does not: the price the operator typed (**B19** — the credit settles it through
a `SaleAdjustment`) and a run's own offer. The reconstructed offer this bug wrote is folded.
Every move is `sale.buyer_corrected` in the audit, naming both buyers.

**Reaching what was already read.** A message is applied once (`reconciled_at`).
`reopen_mistaken_hand_sales` unapplies exactly the messages naming a number whose hand sale is
filed under a buyer with no record of it, and the ordinary pass applies them again through the
one implementation. It settles: the candidate disappears the moment the sale moves.

**Amended 2026-11-12 (review P5): a paid hand sale moves too, on the credit alone.** *Open*
meant *no credit read*, on the argument that a verified sale is no longer a typo. But a sale
left alone was not the end of it: the right buyer's credit found no sale under its own name
and booked a second one — one hand-over, two paid sales. A sale that passes conditions 1–6
can only have been marked paid by hand (*Mark paid*), since a buyer that had credited it
would have mentioned the number (6). So the buyer's credit — the one message that would
otherwise write the second sale — moves it; a receipt, a code request or a refusal does not.
The nightly consistency pass reports *One number, paid for by two buyers* for pairs written
before this, and for the case that is still refused: both buyers naming the number.

**And a hand sale names its account.** `sellers.connected_account` is the one rule for whose
Telegram a hand-over went through; `manual_sales` stamps it on the reservation and
`hand_sale_watch` reads the same rule, so the watch and the books cannot disagree.

**Cost:** one more query per applied message of a proving kind, and a rule that moves money
without a person — bounded by the six conditions above, every move audited, and rehearsed on
the live record before it ran there (two sales moved, none un-verified). **Reconsider if:** a
buyer ever legitimately mentions a number it did not receive, or the drawer stops letting a
person pick the buyer — then the rule has nothing to correct and should be retired rather than
kept.

### D78 — Startup closes the runs a dead process left standing, and closes them honestly

*2026-09-11, from `/runs`: the operator reported a run *"from yesterday started 19h ago running
maybe it stuck"*. `sell_runs` 25 had sat in `stopping` since 12:47 on the 10th; its last offer
settled at 12:49:59 and all four of its accounts were long since resolved.*

**What happened.** A run's ending — state, `stop_reason`, final counters, `ended_at` — is
written by the run's **own task**, in the block after its loop. A process that dies mid-run
never reaches it, so the row keeps whatever live state it held and nothing ever looks at it
again. §211 gave back the leases such a death leaves behind and §212 the half-finished
settlements; the run row was the one artefact with no owner.

It is not cosmetic. Four things read a live run state and every one went on believing it: the
runs board and the run console poll it every 1.5s for ever, Inventory badges a pulsing *Live
runs · 1* that never goes out, and `sellers.delete` refuses to remove the connected Telegram
account while one stands. Neither escape works — *Stop* asks a process that is gone, and
`request_stop` on a run already `stopping` simply sets it to `stopping` again.

Run 25 died in `stopping`, which is the *mild* version. `sellers_running` asks for
`RunState.RUNNING` alone — the rule that stops two runs interleaving in one buyer chat — so a
process that died a few seconds earlier, while the run was still `running`, would have left the
connected Telegram account unable to start any run at all, for ever, with no way to release it.
The same sweep covers both.

**The choice.** A third startup recovery beside the two that exist, `recover_abandoned_runs()`,
called from `main.py` next to `worker.recover_stale_leases()` and `settlement.recover()`. It is
safe there for exactly the reason account leases are: **one app, one data directory, one port**
(ARCHITECTURE §1, enforced by `_single_instance`), so a run in a live state when *this* process
starts belonged to a process that no longer exists. There is no case where it is closing a run
that is still going.

Closing it *honestly* is the part with the detail in it, and both halves were deliberate:

1. **The counters are recomputed from the offers**, not left as they stand.
   `_publish_progress` writes them after each account and the *final* tally is the closing
   block's job, so an abandoned run under-reports itself — run 25 read **0 sold · 4 unknown**
   over three settled sales. The offers carry the verdicts, so the arithmetic the closing block
   does is done here instead.
2. **`ended_at` is the last thing the run actually did** — its newest offer — and not
   `utcnow()`. Stamping the restart would have drawn a nineteen-hour run on the board, which is
   a fact the screen would have invented. A run that died before making an offer falls back to
   its start.

`stop_reason` becomes **`interrupted`** even where the row already said `stop_requested`: a run
the operator asks to stop finishes the account it is on and then ends itself, and this one did
neither. The audit keeps `run.stop_requested` where it happened and gains `run.interrupted` for
the close, so saying what occurred costs nothing about what was asked.

`{queued, running, paused, stopping}` had been written out four times — the runs route,
`sellers.delete`, the web, and now this. It is `selling.LIVE_RUN_STATES` once, and the two
server copies read it: a recovery that disagreed with any of them would leave a run live on a
screen it had just closed.

**Cost:** a run genuinely in flight at the instant of a *second* start would be closed under it
— which the single-instance lock exists to make impossible, and which would already be fatal
for the SQLite database long before this row mattered. And a `stopped · interrupted` row is
less specific than the ending the run would have written for itself; the offers keep the
detail. **Reconsider if:** this app ever runs as more than one process against one data
directory, in which case a run needs a heartbeat or an owning pid and this becomes a check
against it rather than a sweep.

---

### D79 — The gate asks for one secret per screen, and the split is a server step

*2026-09-11, §216. The operator opened the sign-in page, called it basic, and asked for the
username and password first and the vault key only once those are verified.*

**The workflow.** `/auth/login` takes the username and password alone. A shut vault is
answered with `vault_required` and a five-minute, `HttpOnly`, single-use `pending_id` — not a
refusal — and `/auth/vault` takes the key on a screen of its own. The passphrase may still
ride along with the password in one call, and the CLI and the tests do; the browser never
sends two secrets at once.

**Why the server and not the client.** The obvious version needs no backend work at all: post
the password with no passphrase, read the `401 auth.vault_locked` the server already returns,
and draw the key screen. That answer is a *failure*: it writes a `FAILED / vault_locked` row
to `login_events`, an `auth.login_failed` audit row, and a tick on the person's
`failed_login_count` — for what is now the ordinary first half of **every** sign-in. The
Login activity table would have shown a failure beside each success and `failed_login_count`
would have tracked `login_count`. Nothing fails at step one, so nothing is written down.

**It gives nothing away.** The old form already distinguished `auth.vault_locked` from
`auth.invalid_credentials`, so "the password was right" was always observable. The pending id
opens nothing by itself, is spent by the step that uses it, and `/auth/vault` **checks the key
even when the vault is already open** — the KDF runs, its result is dropped — because a screen
that asks for a secret must not accept one it never looked at.

**On screen it is the vault key.** The operator's word, and every string a browser renders
uses it. `passphrase` stays the field name, the `bad_passphrase` reason, the env var and the
CLI flag: one word for the person, one for the protocol.

**Cost:** one more route, one more stage on `_PendingLogin`, two more fields on `SessionOut`,
and a sign-in that is two round trips instead of one.
**Reconsider if:** the vault is ever unlocked by something other than a person at a keyboard,
or sign-in moves off this machine — at which point the pending id needs more than memory.

---

### D80 — The screen lock is a curtain over one session. The vault lock is still the vault lock.

*2026-09-11, §217. The operator asked for the rail's padlock to stop raising a dialog and start
being a screen lock — instant, on a click or a keystroke, "like our computer screen lock
system" — with a PIN to come back.*

**They are two different things and both are kept.**

| | Screen lock | Vault lock |
| --- | --- | --- |
| Drops | nothing | the data key, from memory |
| Reaches | this browser session | **everyone**, every session |
| To return | a five-digit PIN | the vault key |
| Asks first | no — instant, which is the point | yes, it signs other people out |
| Lives | the rail's padlock · `Ctrl+Shift+L` | the account menu, beside *Sign out* |

So the rail's button became the screen lock and the vault lock moved into the account menu
rather than being deleted: it is the real security boundary and an action with that reach
belongs next to *Sign out*, behind the confirmation it always had.

**The PIN never touches the vault key.** Five digits wrapping the data encryption key would be
an offline brute force in seconds — the wrapped key is in `settings`, and anyone who can read
the screen can read the file. The process keeps the key it already holds and the PIN gates the
*screen*, which is exactly how a desktop lock works over an already-decrypted disk. That is
what makes five digits a defensible length rather than a downgrade.

**The lock is on the session, server-side.** A PIN in `localStorage` is defeated by F5 and by
devtools, which makes the whole feature theatre. `_SessionToken` carries `locked_at`, the
`Principal` carries `screen_locked`, and one line in `require_operator` refuses every route but
three: `/auth/session` so the browser can learn it is locked, `/auth/screen/unlock`, and
`/auth/logout` so giving up is always possible. Not even its own PIN or its own second factor —
a stranger at the desk changes nothing about the secret keeping them out. A **403 with a code
of its own**, never a 401: the session is perfectly valid, and a browser that threw its cookie
away over this would turn a curtain into a sign-out.

**And the shell is not built behind it.** The `Gate` draws the lock *instead of* the shell, so
nothing of the session's data is left in the DOM to be read over a shoulder or dumped from a
console, and the polls and the live stream stop on their own. The URL survives — every page
here is addressed by one — so unlocking lands where it left off.

**Five wrong PINs end the session, not the account.** A phone's rule. The password is a door
the person still has, and locking the *account* would punish the owner of the desk for whoever
sat down at it. One consequence is worth stating: it was probably the last session, so the
vault's key goes with it — somebody guessing PINs at an unattended machine dropping the data
key is the right reaction to somebody guessing PINs at an unattended machine.

**A sign-in ends on the lock screen**, asked for after the first build and folded in here: for
anyone holding a PIN, `/auth/login` and `/auth/vault` hand back a session that is already
locked. A phone's shape — the long credentials prove who you are, the short one gets you to the
desk, every time. Somebody with no PIN signs straight in, because a locked screen with no key
to it is a bricked session rather than a secure one, and the first run's own session is never
locked: ending a setup on its own lock screen is a joke at the operator's expense.

**That is what makes the password a second key to the curtain.** With the lock in front of
every sign-in, "sign out and try again" is a loop rather than an escape, so `/auth/screen/unlock`
takes the account password as well as the PIN. It costs nothing: whoever holds the password can
open a session of their own at the sign-in form. Wrong tries of either kind share one ceiling.

**Cost:** a migration, two columns, four routes, and a second meaning for the word *lock* that
the UI now has to keep straight — which is why one is a padlock in the rail and the other is a
key in a menu.
**Reconsider if:** sessions ever outlive the process, at which point `locked_at` needs a home
that is not memory; or if a second person shares a desk, where "lock my screen" and "lock this
machine" stop being answerable by the same PIN.

### D81 — A *Waiting* fate always carries a date, and 2FA shares its tab

**Decided** 2026-09-15, from a stranded row on the operator's own machine.

**The date.** `AccountDisposition.WAITING` is the one fate that is expected to end, and the only
thing that ends it — `possession.sweep` — selects on `waiting_until IS NOT NULL`. So a Waiting
row without a date is not a softer fate than *Dead*; it is a **harder** one, because *Dead* is at
least reversible by a person who can see it in a tab, while a dateless Waiting is a row the
system has silently agreed to ignore for ever.

`inventory.set_availability` therefore gives one `HAND_WAIT` — seven days — when the caller
names no date. Seven, because the two things the operator's *Waiting* button is for (its own
blurb: *"A 2FA timer or SMS recovery that has not finished"*) are both Telegram seven-day
procedures. The alternative, refusing to park without a date, was rejected: the button that
produced every one of these rows sends no date, so refusing would turn a silent fault into a
visible dead end with nothing behind it, and the operator would still have no way to say *wait*.

**Why not let the sweep release dateless rows instead?** Because a row with no date has no *due*
moment. Releasing it at the next pass would undo the operator's decision within the hour, which
is the opposite of what clicking *Waiting* asked for.

**The tab.** *2FA* and *Waiting* were two tabs over two halves of one mechanism (**D59**), and
the click that moves a number between them made it disappear from one tab and reappear under
another. They are now **2FA Waiting**, an `or` — `availability = locked_2fa` **or**
`disposition = waiting`. It has to be server-side: the two existing filters are `and`ed and a
`locked_2fa` account carries no disposition, so no combination of query parameters the browser
could already send expresses it.

It gathers **every** Waiting row rather than only `waiting_kind = twofa_reset`. Narrowing it to
the 2FA half would be more literally accurate and would leave a sessions reset (**D57**) and a
hand-typed wait with no tab anywhere — a filter that is right about its name and wrong about the
stock. The tab is named for what fills it; the *Waiting until* column and the drawer both say
which kind any individual row is.

### D82 — A bad number is not a bad machine: a run walks past it

**Decided** 2026-09-15, from the operator: *"when get 2 failed the selling automatically stop,
but I need don't be stop need to complte full workflow … must be the automatically workflows
handle 500 accounts selling workflows at a time perfectly"*.

**D70 is not wrong; it was counting the wrong thing.** Two errors in a row stopped a run on the
reasoning that *"one account's exit can be down; two in a row is the seller's connection or the
buyer"*. That holds for the machine. It does not hold for the stock — everything that fails
before the first message is about the **number**: a session Telegram no longer registers, an
exit that will not carry a sign-in, other devices that would not go. This installation holds
1,064 dead accounts, so two bad numbers adjacent in a batch is the ordinary case, and a run over
500 stopped on the first pair with 498 unoffered.

So the failure now carries **whose it was**. `OfferOutcome.account_fault` is set by the four
pre-contact failure paths; the two-in-a-row rule counts only what is left, which preserves D70
exactly for the case it was written for.

**The stock still gets a rope, at twenty in a row.** Skipping a bad number is right; walking 500
numbers into a dead proxy pool, a pulled cable or a locked vault is not, and produces 500 aborted
offers instead of one stop. Twenty is far above what bad stock produces — the worst real batch
here ran eight dead numbers in a row — so reaching it means the machine, and the run says so:
*"stopped — 20 numbers in a row could not be dialled; check the exits"*.

**Why a streak and not a ratio.** A ratio needs a denominator to be meaningful, so it either
fires early on a short batch or late on a long one, and it cannot tell "the first twenty were
bad" from "twenty of the last five hundred were". A streak answers the only question the run is
actually asking — *is anything working right now* — and one success resets it.

### D83 — A run signs out our device, and nobody else's

**Decided** 2026-09-15, at the operator's instruction: *"when user sell the account with
automatically selling workflows, that time our system logout from that account only from our
device, don't be try from others device signout … but one things keep in mind must be signout
and delete from our side."*

**This narrows D57, and only for the automated path.** `sole_possession_before_handover` still
governs the sell-by-hand drawer and the hourly possession sweep. A new setting,
`sign_out_other_devices_during_runs`, governs the run — and it is **off** by default.

**Why the two paths deserve different answers.** The drawer signs one account's other devices
out with a person watching it. A run does the same thing **unattended, in a loop, across as many
as five hundred numbers**, and every one of those is an irreversible act against a session that
is not ours.

**Why the cost of *not* doing it is small.** What D57 avoids is the buyer's refusal in **B7b** —
*"you have an active session you haven't logged out from"*. That refusal spends the offer, pays
nothing, and **leaves the number ours**. It is recoverable on the next run or the next buyer.
Signing somebody out is not recoverable at all. When one side of a trade is reversible and the
other is not, the unattended path takes the reversible one.

It is also consistent with what this installation had already chosen: `offer_shared_accounts` is
on, which is the operator saying they would rather hand a shared number over and take the
refusal than wait a day for Telegram to allow the reset.

**What is not optional, and is the last clause of the instruction.** Our own session is signed
out and our copy destroyed **at settlement**, through settlement's one door (**B7**, **I3**,
**B22**). Nothing in this decision touches that, and a test asserts it on the same run that
proves the other devices were left alone.

### D84 — A cloud password found on the dial parks the number, and an import waits for the vault

**Decided** 2026-09-15 (§236), from the operator's own question: *"our system can't detect a
2FA protected account when imports"*.

**It detected; it did not act.** `verify_account` has asked Telegram `has_cloud_password` on
every alive dial since **D59** and written the answer to `twofa_present` — and the account's
availability came from the dial's own outcome, which for a session that arrives signed in is
always `alive`. So a number with a password went to `sellable` carrying a flag every later
reader treats as *not sellable*: the hourly reset sweep selects `locked_2fa` and never saw it,
the 2FA Waiting tab never listed it, the Imports Health scan filed it *alive · sellable*, and
the run's pre-flight was gated on `buyer.requires_2fa_password`, which no seed ever set. On the
laptop: **2,789** verifications, **0** `needs_2fa` (the sign-in error an imported session cannot
raise), **29** accounts Telegram flagged — all 29 to `sellable`, **5** offers spent on TG GET
learning it, **5** resets clicked by hand.

**The decision.** Telegram's *yes* is a fact about the account, and the fact the whole 2FA path
was built to act on (**D59**, **D81**). So: (1) the dial that finds a password nobody here holds
files the number `locked_2fa`, writes the line on the row, and queues the reset at once when
`clear_cloud_passwords_automatically` is on — the sweep stays as the safety net, and also moves
any `sellable` row with the gap it finds; (2) a password the sidecar *delivered* is not this
problem and the number stays stock; (3) a held number stays held — the hold is a decision and
outranks what the dial learned; (4) the run's pre-flight and the Sell dialog refuse the gap for
every buyer, flag or no flag — every buyer on record has asked for the password (TG GET 14
times, TG-Lion 4); (5) the import's Health scan files a parked number under *cloud password*, by
availability, and the Review step says which pairs will spend the week before the import is
started; (6) a migration moves the rows already written that way.

**What it does not do.** It does not believe the sidecar over Telegram — §233's
`twofa_protected` is read before the dial and corrected by it, in both directions — and it does
not skip the dial: a dead account with a password is dead, not waiting, and only the proof of
sign-in tells the two apart (**D41**). The "detect at import" the operator drew happens on the
first dial, seconds after the copy, which is the earliest moment it can be true.

**And the vault.** The same session found why import #28 read *15 broken*: every pair is
encrypted into the vault, the importer's per-pair catch-all swallowed the `LockedError`, and the
worker's own deferral for a locked vault never saw it. An import now refuses a locked vault
before a run row exists, the route refuses it with `import.vault_locked`, and a vault locked
under a running import closes the run as failed, saying so, and hands the error up — so the
task waits for the vault like every other.

**Why the suite was green.** The fake modelled a cloud password as a `whoami` outcome
(`NEEDS_2FA`), the shape production never takes; the one test on the real shape asserted the
flag and not the availability. The new tests use the real shape. The old ones still pass and
still describe a path the code keeps — they no longer describe the product.

### D85 — A duplicate is filed at once, a code that never comes is not waited for, and a country can be shut for a buyer

*2026-09-15, §239–§242. Three decisions from one afternoon on the running app: run 29 sold
nothing, and the operator read the reasons off the screens.*

**A duplicate is filed the moment a buyer says it.** D73 chose the opposite five days earlier
— *"Number already exists"* is one bot's answer, so the number waited in the pool while another
buyer pricing its country had not been offered it — and §223b confirmed it. Read against the
stock it was protecting: for Britain and Germany the buyers "left to try" were the two hand-sale
bots, which no run ever tries, and TG GET; the number sat in Active Stock reading *2 buyers
left to try*, was tried by nobody, and the two German ones were picked for the same buyer three
times. The operator was shown the three readings and chose **Duplicate at once**. The note
names who said it and which buyers have not seen it — *already sent — not yet: BOT - STAR,
TG GET* — so *Release* (**D42**) is an informed click rather than a guess. What D73 protected is
not lost; it is one click away instead of automatic.

**A code that never comes is not waited for three times.** The read already asked the account's
own service chat after every missed listen. It now asks the cheaper question too — has
Telegram written *anything* here since the buyer asked? — and when the answer is no, stops:
the code went somewhere this app cannot read (SMS to the rented number is what it looks like
from here), and two more listens buy nothing but two more nags from the bot. A chat Telegram is
still writing to earns the other attempts. The row says *the login code never reached this
account's Telegram* and keeps its place: not the number's fault as far as this app can prove.
Measured before it was built: 0 of 3 German and 0 of 3 of today's British numbers ever got a
code through this buyer, 23 of 23 Venezuelan did, and the difference is not on our side.

**The operator can shut a country for one buyer, and nothing reopens it but the operator.**
`country_capacity` already meant *not offered* to every reader, and the price sync owned it: a
list that said *open* deleted the row. `closed_by = "operator"` names the hand; the sync leaves
such a row alone; the pre-flight refuses with *you closed DE for this buyer* under the verdict
that does not spend the number (**B6**). Not switched on for any country — that is the
operator's call on the Prices page.

*Corrected three days later by **D86**: two of these three shipped by writing a new fact into a
column that already meant something else, and either writer could destroy the other.*

### D86 — A fact that another writer owns gets a column of its own

*2026-09-18, §244. The §239–§243 review found the same mistake made twice in one afternoon's
work, in two files that have nothing to do with each other.*

**The rule.** When a new fact is *nearly* the same as one already stored, it does not go in that
column. It gets its own, and every reader is taught to ask which one it means. The test for
"nearly" is not whether the two are usually true together — it is whether **anything can write
one of them without meaning the other**. If something can, the shared column is a race with no
lock on it.

**What it cost to learn.** §240 read *the registrator saved this session at the cloud-password
wall* into `twofa_present`, because a password does stand on such a number. But
`twofa_present AND no stored password` **is** `cloud_password_gap`, and every consumer of the gap
offers the seven-day reset — a request only a signed-in session can make, which this one never
was. One click enqueued a task that comes back `AuthKeyUnregistered`, 23 per import, and the
dashboard counted every dead wall session as sellable stock at risk for ever. §242 gave the
operator's country close a `closed_by` and left it writing `last_full_at`, `reopen_after_at` and
`note` — the price sync's own three. *Don't offer* on a buyer's self-healing 24-hour Full made
that Full permanent; *Offer again* deleted a Full the buyer's list still published, after which
runs walked numbers into a full country until a later sync happened to write the row back.

**What it costs.** A column and a migration per fact, and a predicate on the model that every
reader calls instead of writing the condition out — `Account.cloud_password_gap` /
`cloud_password_unreachable`, `CountryCapacity.shut(now)` / `buyer_full(now)` /
`operator_closed`. That last part is not optional: the reason the first version of each of these
went wrong in four places at once is that the condition was spelled out at each of them.

**Reconsider if:** a fact is genuinely a refinement of another — one that nothing can write
independently, ever — in which case one column with a documented meaning is honest and a second
is a synchronisation problem nobody asked for.

**The same rule, applied to a value rather than a column.** `ServiceChatState` returned
`newest_age_s is None` for *the chat is empty* and for *the read failed*, and a caller ended a
run on the first of those. An absent fact and a failed read are not one fact either; `unreadable`
is its own flag for the same reason.

### D87 — A run's counters are a recount of its offers, and they follow the buyer's later word

*2026-09-18, §257. The manual-work audit (§255) noticed `sell_runs.sold` reading 0 on every run
while the runs had sold.*

**The rule.** `offered` · `sold` · `duplicate` · `failed` · `unknown` · `earned_cents` on a run
are a **recount of the run's offers**, written by one function, `selling.recount`, at three
moments: the run's closing block, the startup recovery of a run whose process died (**D78**), and
whenever reconciliation writes a buyer's later word onto an offer of a run that has already
ended. A run that is still going keeps its own counters; its closing recount picks up whatever
landed meanwhile.

**Why the offers.** Every offer a run makes is a row — a pre-flight stop writes an `aborted` one
— so the rows are the run's own record of what it did, plus everything a buyer has said since.
A buyer does not answer on the run's clock: TG-LioN's credit comes eighteen hours after its
receipt, TG GET can turn a receipt into a spam refusal a minute after the run moved on. A counter
written from the loop's memory stopped at the moment the run ended, which for TG-LioN is before
anything that is money. On the operator's laptop: 30 runs, a stored `sold` totalling 3, 32 of
their offers credited.

**Money is the sale's.** `earned_cents` counts the sold offers at the newest sale's price where
one was booked, nothing where that sale was refused, and the offer's own price only where no sale
exists. A credit that matches the booked price does not write the offer, so the offer alone
counted the sale and none of its money.

**What it costs.** One query per finished run touched by a reconcile pass, once per pass — not per
message. A migration restates the arithmetic in SQL for the rows written before; a test runs the
migration's own statement beside the service and requires them to agree.

**Reconsider if:** a screen needs a run's tally *as it stood when the run ended* — that is the
`run.finished` audit row's `counts`, which is kept, not the run row.

### D88 — An unreachable account is retried by the app and proposed to a person once

*2026-09-18, §260. The manual-work audit's item 3 (§255).*

**The rule.** *Unreachable* — a dial that never reached Telegram's answer — is a fact about the
network (**D41**), so retrying it is the app's job; *dead* is a verdict about the account, and an
unreachable account may be alive, so that stays a person's. The app retries on a ladder — a fresh
exit and a re-verify 1 h after a miss, then 3, 6, 12 h, then daily, for fourteen days from the
streak's start — and after **seven days and three real attempts** puts the accounts still in the
pool to a person **once**, as one list with the evidence and one button.

**Why a streak with columns of its own.** It has three writers — verification (a miss starts or
extends it, any answer clears it), the re-proxy (no working exit moves the clock and charges
nothing), and the ladder (queueing a try moves the clock) — so it is not re-derived from
`verify_result` (**D86**).

**Why "real attempts".** A week in which the provider's pool was down is not evidence about the
account. Only dials that went through an exit and got no answer count.

**Why the hand-dead ones are retried.** On the laptop every account stuck at *unknown* — 86 — had
been marked dead by hand ahead of any verdict; on the other machine 240 were, and 126 of those were
later refused by Telegram (right) while the rest were never answered. Telegram's own *alive*
clears a hand-dead fate (**D69**), so retrying them inside the same fourteen days can only recover
stock; they are not proposed, because somebody has already decided them.

**What it costs.** One `reproxy_and_verify` per account per try, at most twenty queued a pass. On
the laptop's own data the first passes queue 87 — the 86 and one more.

**Reconsider if:** Telegram rate-limits verification across the installation (one `api_id` is
shared by the stock, **V5**) — the ladder is the first thing to slow down, not the operator's own
*Verify now*.

**Amended 2026-11-11** (review **T1**). The ladder's retry goes through the exit the account is
on while that exit answers, and through a fresh one only when it does not (**D43**, amended).
The proposal and the bell no longer say *through fresh exits*: they say *retries*, which is
true of both.

### D89 — Clearing new stock is one installation-wide switch, off, and it holds a sale back

*2026-09-18, §261. The manual-work audit's item 5 (§255) proposed a per-buyer policy.*

**The rule.** *Clear an account as it joins Active Stock* (Site Settings → Selling) is one
switch for the installation, **off** by default. On, the ten-minute `clear_sweep` queues *Clear
all data* — through `scrubbing.queue`, the button's own door — for every sellable, alive, dialable
account this app has never cleared, and **no account goes to a buyer before its clear has run**:
the run's pre-flight stops at it (an aborted row, which **B6** does not count) and readiness adds a
`cleared` check, so the *Ready* column says why. (*2026-12-26:* the tab is called **Active** now, at
the operator's request, and the switch reads *Clear an account as it joins Active*.)

**Why not per buyer.** Read against the laptop's record, the work is not buyer-shaped: 36 accounts
cleared by hand, and the ones that sold went to all three buyers (TG-LioN 10, TG GET 4, NewOne 3).
And a clear cannot be done at the moment of an offer — it is minutes of Telegram work per number,
and a run or a buyer on the same session file at the same time is the two-clients fault **B23**
exists for — so it has to happen ahead of any buyer being known.

**Why it holds a sale back.** Without the stop, the switch would promise a cleared account and
deliver one only when the sweep happened to win the race against a run. A promise kept at random
is not one.

**Why off.** A clear deletes photos, contacts and chats at Telegram, irreversibly. That is a
decision a person makes once, knowingly — the audit's own words: *a destructive policy, set once*.

**Reconsider if:** a buyer turns out to want accounts **un**cleared (their registration chats,
say) — then the switch needs an exception per buyer, which is the per-buyer policy after all.

### D90 — A run is armed by one tick that names the buyer and the count, not by typing the buyer's name

*2026-09-18, §268. Asked by the operator: "when user started firstly user need to type the buyer
bot name, this so disturbing — think another and simple way like user confirm by click a checkbox
… make this simple and fast so user don't feel boring and disturbing".*

**The rule.** The sell dialog's deliberate act is a checkbox that says what it arms — *Sell 9
accounts to TG-LioN | API · each is signed out on the buyer's receipt; its session file is
deleted, and that cannot be undone* — and **Start selling** is dead until it is ticked. The tick
is taken back whenever what it named changes: the buyer, the connected account speaking, the
re-offer switch, or the set of numbers the preview will take. Space ticks it, Enter then starts.

*§271 made the code say exactly that.* As first built, Enter ticked an unticked box as well as
starting a ticked one, so a double press — or one Enter held long enough to repeat — ticked *and*
started the run; and a tick outlived a preview that flickered a blocker, coming back ticked and
focused. Now Enter never ticks, a key's repeat does nothing, the tick is also taken back whenever
the run stops being ready, and *the account speaking* is the one the preview names, not only the
one picked in the dialog.

**Why the guard is not weaker where it counts.** The typed name was checked only in the browser.
What the server enforces — and still does, unchanged — is **D48**'s first two acts: the buyer's
own live-runs switch, and a single-use confirm token minted over exactly the numbers the preview
named and verified against the numbers the run takes (**B15**). The third act was a browser
convention, and it stays a deliberate, named one: the tick names the buyer and the count, sits on
the sentence that says the account is destroyed, and cannot outlive the set it described.

**Why a tick and not a phrase.** The hand sale made this trade in August for the reason recorded
in UI-UX §9: the first operator to meet a typed phrase typed `RG GET` for `TG GET`. A phrase
produces a retry, not care, and it was the one step in selling the operator called disturbing.

**Not changed.** `confirmation_phrase` is still in the preview's answer (a contract; nothing asks
for it now). *Clear all data*, *Sign out* and the other single-account destroyers keep their own
dialogs.

**Reconsider if:** a run is ever started by a mis-tick — then a press-and-hold on *Start
selling* is the next step up, not the typed name back.


### D91 — A hand-over is owed a sign-out when the *transport* saw it happen, not only when the row says so

*2026-09-23, §274. Found while verifying §272 against the live buyer.*

**The rule.** `requires_sign_out` on the buyer row remains the standing instruction, and it is
still what a **chat** offer reads: a chat hand-over is *inferred* from a parsed reply, so the
row is the only authority there is. A **mini-app** offer is different — the hand-over is a
verb this app called, and `run_exchange` watched it succeed. Where the transport reports
`sign_out_required`, that counts too, and the account is parked *held — awaiting sign-out*
until settlement signs out.

**Why.** Reading the column alone made the invariant depend on a flag nobody had revisited.
NewOne had been seeded without it — correctly, while it was read-and-assist (**D20**) and
nothing handed anything over — and §272 made the hand-over real without touching it. The
result: a sale the buyer accepted, a settlement that then refused, and the number back in
**sellable** stock with NewOne signed into it. **B6** is scoped per buyer, so the pre-flight
would have stopped a second NewOne offer and nothing at all would have stopped TG GET.

The column is now right for NewOne too (migration `c8f2a5d70b13`), so both halves agree —
but they are two independent reasons, and the code no longer needs the row to be correct to
keep the account safe.

**Reconsider if:** a transport is ever added whose hand-over is not a sign-out — a buyer that
takes a number without a session. Then `sign_out_required` on the exchange stops being the
same fact as *the buyer holds the account*, and the two need separate names.

### D92 — A buyer's own prefix rule is stored with the price and refused at pre-flight

*2026-09-23, §274.*

**The rule.** Where a buyer publishes a dialling rule per country — a mini-app buyer's
`require_phone_prefix` — it is written onto the price row and the pre-flight refuses a number
that does not match it, as `FAILED` and for free. `NULL` means *no rule published* and checks
nothing; that is every price read off a chat message or a channel post.

**Why.** The rule is **not the dial code**: Kazakhstan is listed under `+7` and accepts only
`+77`, and four countries differ today (BM, DO, KZ, VG). Routing matched an account to a price
on the country alone, so a number our country read and the buyer's disagree about would have
been submitted to a buyer that refuses it — and NewOne's own sell screen says *"Rejected
accounts are deleted right away and can't be returned."* The check costs one query and can
only ever refuse what the buyer would refuse.

**Not `country_full`, and not `skipped_already_tried`.** The country is open and the price is
real; it is this one number that does not qualify. Spending the number's single chance at the
buyer (**B6**) on an offer that never left the building would be the worse answer.

**Reconsider if:** a buyer publishes more than one acceptable prefix per country. The column
holds one; a list would want its own table, and the parser already sees whatever they send.

### D93 — A gate the product reads is a gate the product can set

*2026-10-04, §275. Found the second time it happened.*

**The rule.** If a column decides whether something is allowed to run, the operator must be
able to change it from inside the application — through an audited service setter, a field on
the patch schema, and a control on the page that claims to hold it. A flag that is read by
code and writable only by SQL or a migration is not a setting; it is a constant with a
misleading name.

**Why.** This has now cost the same thing twice, in the same place.

* `live_runs_enabled` (fixed 2026-08-26) — `set_live_runs` existed and no route called it,
  every other write set it to `False`, so it could only go False → False. The automated
  selling path was unreachable through the product, and the Getting-Started step *"Turn live
  runs on"* pointed at a page that could only display it.
* `supports_automated_settlement` (fixed 2026-10-04) — the other half of the pair a live run
  answers to (**D53**). Not on `BuyerPatch`, so a request naming it was accepted and silently
  dropped: **HTTP 200, and nothing changed.** Written by no route. Rendered on the Buyers page
  as a `<Tag>` reading *"settles manually"*, with nothing to press.

The second one closed **D20** against itself. D20 says the mini-app buyer becomes a normal
adapter *once a capture makes the calls known*; the capture was made on 2026-09-09, the
pipeline was built in §272 and verified in §274 — and the decision still could not be acted
on, because four readers consulted a flag nobody could set. The operator turned live runs on,
went looking for the rest, and reported that there was *"no option for selling"* to this
buyer. They were right: the review issues no confirm token while the flag is off, and without
a token the Start button cannot arm.

**What the rule does not mean.** Not every column becomes a form field. This applies to flags
that **gate an action** — the ones a refusal path names. A derived column (`expects_otp` is
read off the dialogue, §76) must keep deriving; making that editable would let the description
disagree with the thing it describes.

**And a refusal names the switch.** *"settles manually in v1"* and *"is a mini-app buyer:
settlement is manual in v1 (D20)"* described a transport and a release — neither of them
something an operator can do anything about, and both wrong once the flag became theirs. A
blocker that does not say what to change, and where, is a riddle.

**Reconsider if:** a gate is ever genuinely not the operator's to open — something that must
be earned by the system rather than chosen by a person. Then it needs a *different* name and a
refusal that says what would earn it, not a switch with the handle filed off.

### D94 — TG Lab leaves only through the account's exit, as every dial does, on a port that does not move

*2026-10-20, the TG Lab review (`docs/TODO.md`, T1–T5).*

**The rule.** Three parts. (1) An account's exit is its row, resolved by `proxies.current_exit()` —
the dialer and TG Lab's bridge ask the same function, and *Fresh exit* rotates the exit the account
is on. (2) Every TG Lab launch is a prepared one: the bridge first, the client pointed at it; there
is no launch without one. (3) Each account and client has its own bridge port for good, written in
`data/tglab/bridges.json`; a port an account moves off is retired, never handed to another.

**Why.** The bridge read the sidecar while the dialer read the row, so after any change of exit the
GUI and *Live OTP* signed one account in from two IPs; *Fresh exit* had the same root and moved
NodeMaven accounts back to kookeey every hour. Four launches on the page went around the exit
altogether. And a port that moved on every open broke the proxy Telegram had saved — the operator
enabled a new one each time — while a port reassigned to another account would carry one account's
Telegram out through another's exit.

**What it costs.** A small file to keep (it is not in the backup; lost, each proxy is enabled once
more). The first start of a brand-new Portable profile still reaches Telegram directly for a moment —
Telegram Desktop cannot start with a proxy — which only a firewall rule outside the app can close.

**Reconsider if:** Telegram Desktop gains a way to start with a proxy (then the first start can be
proxied too), or TG Lab moves off this machine (the clipboard route and the loopback bridge both
assume the operator sits at the server).

### D95 — A new PC fetches TG Lab's tools from their makers at the first start, and runs nothing it cannot vouch for

*2026-10-20. Asked: "download TG Lab's tools itself on a new PC, also Chromium and the emulator —
install and fully set up automatically, so the user does not click anything."*

**The rule.** `run.cmd` runs `tools_setup` before the server. A missing tool is downloaded from its
maker over HTTPS and checked — a valid signature by the expected publisher, or the source's own
checksum — before it is unpacked into place or run. The emulator is installed with LDPlayer's own
silent switch, through Windows' consent prompt (or directly, when TG Sell already runs elevated).
Nothing in the setup can stop a start.

**Why these sources.** Each is the maker's: telegram.org, dl.google.com, Genymobile's GitHub, LDPlayer's
CDN, Google's Chromium build store. **Not Chrome for Testing**, though it is Google's and versioned:
its own source puts a bar across every window saying it is only for automated testing
(`chrome/browser/ui/startup/infobar_utils.cc`). The plain Chromium build at the stable release's branch
point carries no such bar; its *API keys missing* bar is quieted the way Chromium reads its keys
(`GOOGLE_API_KEY=no`, the project's own Chromium only).

**What it costs.** About 1.3 GB on the first start. LDPlayer is pinned (9.5.39.2, the version this stock's
PC ran) — a newer one is a one-line change — and its silent switch is LDPlayer's own but undocumented:
if it is ever ignored, the installer's window appears and asks for one click. The UAC prompt cannot be
removed by anything short of running TG Sell as Administrator, and should not be.

**Reconsider if:** a maker stops signing or publishing a checksum (then that tool goes back to manual).

*2026-11-09 — LDPlayer left the project* (the operator: *"permanently remove from our project"*). No
emulator is fetched, installed or started any more; Android in TG Lab means a device over ADB, and
`TGSELL_TOOLS_EMULATOR` is gone. The rule above stands for the five tools that remain, none of which
needs Administrator rights.

*2026-11-25 — `start.bat`'s, not the installed app's* (install review, startup A12). `start.bat`
runs `tools_setup` before the server; the installed app (`desktop/main.cjs`) never has, and
downloads nothing at its first start. It needs none of these tools. The portable Chromium is the
window `start.bat` opens, and the installed app's window is Electron's (D237); Telegram Portable,
its APK, ADB and scrcpy are Account Lab's, which is the site's since D236 and on no PC's rail.
Nothing was added to fetch them, and `docs/DESKTOP_BUILD.md` says so. (Until the install review's
second round this note gave Account Lab as the reason for all five, Chromium among them.)

### D96 — The look is one neutral system, and a gate holds it

*2026-11-04. Asked: no gradients, Frozen and Banned as one tab, the explanations and duplicate
controls cut (`docs/superpowers/specs/2026-11-04-ui-redesign-design.md`). Supersedes **D47**.*

**The rule.** Every colour on a screen is a semantic token in `app/web/src/styles.css`: a cool
grey canvas with white panels by day, the same family turned over by night, one blue accent for
what can be pressed or is selected, and green, amber and red only for their meanings. Fills are
opaque; there are three radii (`control` 6, `panel` 8, `float` 12) and one motion curve; upper
case is used only on the stamp. Every text pair is at least 4.5:1 in both themes. Each control
has one line of copy, and the explanation goes in its tooltip.

**How it holds.** Two scripts in `app/web/scripts/`: `check-contrast.mjs` (inside `npm test`)
fails a token edit that drops a pair under 4.5:1, and `style-gate.mjs` (`npm run gate`, a step
in `scripts/check.py`) fails hex literals, gradients, palette names, hand-written sizes and radii,
pulse and ping, the `uppercase` utility and native `title=`. Its allow-list is empty, and it can
only shrink.

**Why this replaces D47.** The ledger paper was a strong idea for a page of figures. But it was
applied by hand on each screen — 712 hand-written sizes, a radius per author, gradients and glows
in the run console and TG Lab — so no two screens agreed. A neutral system with a gate makes
every screen agree, including the ones nobody has drawn yet.

**What it costs.** The ledger green and the cut-tab rail are gone, and the app looks like many
others. An intentional one-off colour now needs a token first.

**Reconsider if:** an operator cannot tell the states apart at a glance (then the tones change
first, in one file), or a screen needs a colour the token set does not have (add the token, never
the literal).

### D97 — One proxy account is the default: an ordering, never a move

*2026-11-09. Asked: "in proxy account user can set default proxy account", and then
"user selected as default kookey proxy then when accounts will be imports … our system use both
proxy accounts based on accounts files". The proxy-account form of **D56**.*

**The rule.** With both proxy accounts connected, the operator makes one the default on
Connects → Proxy (*Make default*; the card carries a *default* stamp). It is offered first wherever
a proxy account is picked. Today that is *Change proxy → From a proxy account*, which opens on it.
That is all it does. It moves no account. It composes no exit on its own, and it never outranks
an account's own file: an imported account dials through the provider and port its sidecar names
(kookeey, or NodeMaven on 1080 or 8080), whichever account is the default. A default that is not
connected is skipped, not refused. *Disconnect* forgets it; *Edit*, which connects the account
again, keeps it. The setting is `proxy_provider.default` (not a credential, so not sealed), and
the choice is audited (`proxy_provider.default_set`).

**Why an ordering.** On 2026-10-20 the operator asked that, with two usable proxy accounts, *the
operator chooses — never the app*. A default the operator set is that choice, made in advance,
so it does not break that rule. Letting it move accounts would: re-pointing a working session at
a new IP can get it revoked (**D43**'s safeguard, `lessons.md` §28), and a stock imported on two
providers would end up on one.

**Reconsider if:** the app is asked to give an exit to accounts that carry none (then the default
is the natural source, and that is a new decision about stock, not this one).

### D98 — Once the number is with the buyer, only an answer puts it back on sale

*2026-11-11. From the review (`docs/REVIEW-2026-11-11.md`, S1 and S2). The operator read the
rule as "if the code was sent and no sign-out is owed, hold the account for you to check", and
said: "start with S2 and S1".*

**The rule.** An offer that did not settle leaves its account `held`, not `sellable`, when the
buyer can be signed in:

- *The conversation ended properly:* the login code was sent, no sign-out is owed, and the
  verdict is not the buyer's own refusal (`rejected`, `duplicate`, `country_full`, `needs_2fa`,
  `failed`). The offer is `needs_attention`, `handover.unconfirmed`.
- *The conversation threw, or the process died:* the number had gone out. The offer is
  `needs_attention` (`run.offer_error`, or `run.interrupted_after_handover` at the next start).

Nothing is signed out by this rule. That door is unchanged: a receipt, a price and a window.

**Why the two tests differ.** A conversation that ended knows whether it sent the code, and a
code that never went leaves the buyer with nothing: the number stays for sale, as an OTP that
never arrives always has. A conversation that was cut short cannot say how far it got, and the
code only ever follows the number, so the number is the test.

**What it costs.** A person reads the buyer's chat for each held number. The other choice costs
a number given to two buyers, which neither pays for.

**How a held number leaves.** The buyer's credit marks it sold; *Sell by hand* completes it;
*Release* returns it.

**Amended 2026-11-11 — the rule holds for a sale made by hand** (the second read of S3, and
review **S5**). A hand-sale had three ways back to stock that did not ask whether the buyer
could be signed in.

- *A restart.* Start-up recovery read a hand-sale's reservation as a run's offer the process
  had died on, and set the account `sellable`. It now leaves a reservation alone.
- *Closing the drawer*, and the job that closes one left open for an hour. Both gave the
  number back. Once a login code has been read for the sale they hold it instead, and the
  offer is `needs_attention`, `manual_sale.closed_after_code`. The evidence is the line the
  reader writes on the trail (`manual_sales.code_was_read`), the same one **D57** now reads.
- *A second buyer.* *Sell by hand completes it* means with the buyer that has it. The
  drawer's door, its preview and *Record* refuse a held number with an open offer for any
  other buyer (`account.with_another_buyer`). A release is the person's word that the first
  buyer does not have it, and after one the number can be sold to anybody.

**Cost:** an operator who closes the drawer after the buyer refused the number finds it
*held*, and releases it with one click. The toast on close says why.

**Reconsider if:** held numbers pile up from one buyer's reworded receipt. Then the marker is
the fix, and a stop rule for "code sent, nothing recognised, N times running" (the review's
feature list) is the guard. *(Built 2026-11-18 as **D135**: two in a row stop the run.)*

**Amended 2026-11-18 — a line that names no number does not undo this number's receipt** (the
audit of 2026-11-18, finding 4). *The verdict is not the buyer's own refusal* was read off the
last line alone. When the code went and the buyer's receipt named this number, a later line
that names no number — *Number already exists*, *This country is full*, a password prompt, a
marker's *failed* — set the verdict, and the number went back to stock, to the Duplicate tab
or to the 2FA bucket: one release from a second buyer, with the first one holding it. These
bots post per-number lines out of order, and a line with no number in it does not say which
number it is about; the receipt does. So such a line, after such a receipt, holds the number
for a person like any other unconfirmed hand-over (`handover.unconfirmed`, its sentence naming
the receipt and the line). Nothing is signed out on it — the door still refuses on those
verdicts — and a refusal that names this number is still the buyer's word and filed as said
(**D62**). The listener that brought such lines in was narrowed the same day: an edit of a
bubble from before the wait began is no longer heard as the wait's answer.

**Amended 2026-12-26 — a wait is a release with a date** (`todo.md` §53.1, seen on the Inventory
page). *How a held number leaves* had a fourth way that nobody had written down. *Waiting* ends on
sale by itself (**D57**, **D81**). Filed on a held number it asked nothing, the row forgot who
might have the number, and seven days later the hourly pass put it on sale. *Waiting* recorded in
the sale window, after a login code had been read, ended the same way. Now:

- *The click asks.* `waiting` on a number with an open offer comes back skipped with
  `account.with_a_buyer`, as `release` does. It takes the same word (`buyer_does_not_have_it`),
  kept on the same line of the trail.
- *The date does not answer.* When a wait ends and an open offer has had no answer
  (`possession.unanswered_offer`), the number goes to `held`, its reason names the buyer and the
  offer, and nothing dials it. This is for what was waiting already, and for the sale window,
  whose own buttons ask nothing.
- *The sale window.* Its *not yet, or not its fault* (*Waiting*, *Duplicate*, *Set aside*) says
  nothing about the buyer. Recorded after a code was read, each of the three closed the offer, so
  the next move put the number on sale with nobody asked. Now the offer is left for a person
  (`manual_sale.closed_after_code`), the number stays where the person put it, and the window
  says so as it closes. Its *it will not be sold* (*Frozen or banned*, *Dead or deleted*) is the
  buyer's answer or Telegram's (**D42**), and closes the offer as before.
- *A fate does not hide the buyer.* **D57**'s question is asked of a set-aside number too, so
  *Sign other devices out* and *Clear all data* are refused for it until somebody answers.
- *A hand-sale counts from its code.* The buyer of one that is still open, with no code read, has
  nothing to sign in with. It does not hold the number, and does not hide an older offer.

**Why the trail is read.** A person's word leaves its offer open, on purpose. *Any open offer*
would have kept a number that was released, and later parked by a run, from ever coming back by
itself. The word names the newest offer open at that moment, and answers for it and for every
older one. A later hand-over is a new question. A release from before the word was kept
(2026-11-18) is not on the trail: such a number is held once, and one release settles it.

**Cost:**
- *Waiting* recorded in the sale window for a password timer, after a code was read, no longer
  ends on sale by itself. It ends in *held*, and takes one click more. Each such sale leaves an
  offer in the bell's *Offers flagged during a run*, as a window closed after a code does.
- A number taken in again over a dead session keeps its old open offer, because an import is no
  answer about the buyer (**D140** says the same of a sale). It is held once: at its first check
  since the change below, and before that when it was next parked.
- The true sale of a number that is set aside is recorded by hand only after *Hold back*. The
  question says so.

**Amended 2026-12-26, later — a background job does not answer for the buyer** (`todo.md` §53.20,
found while the one above was made, and run on a copy). Three jobs put a number back into stock with
nobody asked:

- *The daily check.* A number filed *Dead* or *Banned* that still signs in is asked about again, and
  Telegram's *alive* ended the fate and put the number on sale (**D69**). That answer is about our own
  session. A buyer that has had the login code can have one beside it.
- *The end of a cloud-password removal or reset.* Telegram can put a removal off for a day. Whatever
  had become of the number by then, the end of the job made it *not checked yet*, and the check after
  it put it on sale. A number sold by hand meanwhile, and closed as *Duplicate*, came back that way. So
  did one set aside with no buyer in doubt.
- *A reset taken back* put the number where it had been, as if nobody could have it.

Now:

- *One question, where every way back ends* (`verification.verify_account`). When Telegram's answer
  would put a number back into stock, for sale or behind a password, and nobody has answered for an
  offer that says a buyer may have it (`possession.unanswered_offer`), the number goes to `held`. Its
  reason names the buyer and the offer, and no reset, removal or clear is started for it. The daily
  check, *Verify now*, the hourly pass over silent accounts, the end of a password job and a new import
  of the number all end there.
- *A verdict in the sale window* still closes the offer (**D42**): nobody has a number that is gone. But
  it is a word about the account, and it holds while the row carries it. When something else takes its
  place, that hand-sale counts again (`possession.standing_offer`): Telegram says that the number is
  alive, a fresh pair is imported over it, *Waiting* on it ends. The number is held, and the offer is
  opened again for a person (`manual_sales.ask_again`). It is read from the offers and the trail, and
  not marked on the way out of the verdict: the first try did that in the daily check alone, and a
  review found three more ways out.
- *A person who takes that verdict back* is still not asked: it was their own, and a misclick costs one
  click (**D42**).
- *A password job asks again when its turn comes* (`cloud_password._set_aside_since`). A number that a
  buyer may have is not opened, and the password kept here stays. A number set aside meanwhile is left
  there: a password that is gone ends no fate but the job's own wait. Nor does *not before that date*,
  Telegram's usual answer to a reset, move a number that a person has filed, held back or opened a
  hand-sale on while it was being asked. The date goes in the row's notes.
- *The same at the door.* `possession.with_a_buyer` now asks about a number that is not checked yet or
  is behind a password too, and `removal_eligibility` and `reset_eligibility` ask it. *Sign other
  devices out* and *Clear all data* are refused there as well, and so is a sale by hand to another
  buyer.
- *The hourly password pass* puts such a number in `held` with the same reason. Left behind its
  password it would be refused again every hour, nobody would be told, and twenty-five of them would
  fill every pass.

A number that is for sale is not asked about: it was asked about on its way there. A number in a run
stays with the run.

**Rejected.** *Leaving the offer open when the window closes on Dead.* Each such sale would stand in
the bell's *Offers flagged during a run* for ever, for a number that nobody can have. *Not asking
Telegram about a number a buyer may have.* The row would say *dead* and *alive* at once for ever, and
the routine pass checks a held number anyway.

**Cost:** a number whose code went to a buyer, and that comes back by itself after a verdict in the
sale window, takes one release before it is sold again. A cloud password on a number a buyer may have
stays until somebody answers; the hourly pass removes it after that.

**Left open:** where a number that the hub had taken goes back to (`todo.md` §53.21), and whether a
person who takes such a verdict back should be asked as well (§53.22).

### D99 — An account with no exit is never dialled

*2026-11-11. From the review (`docs/REVIEW-2026-11-11.md`, T2): task 4 of the work list the
operator set, "no dial without an exit (from the operator's own IP)".*

**The rule.** Nothing dials a stock account that has no exit. `verification.build_credential`
refuses to build its connection (`NoExitError`, `account.no_exit`), and every dial of a stock
account goes through it: a verify, a run, the login-code reader, the sign-out of other devices,
a clear, the cloud-password reset, a conversation scan and the sign-out a sale asks for. Both
gateways refuse an empty proxy as a second lock, for any path that builds a connection by hand.

Around the refusal:

- *A verify* answers `no_exit` without dialling and writes it as `verify_result`. Liveness,
  availability and the unreachable streak stay as they were: nobody asked Telegram anything.
  The import's health scan counts it as *no exit — not dialled*, and can finish.
- *A task* that meets the refusal is an answer, not a failure: done, skipped, with the
  sentence (§258). No retry can find an exit.
- *The doors* refuse in the same words before anything is queued: *Verify now*, *Read login
  code*, *Sign out other devices*, *Clear all data*, the frozen recheck and the cloud-password
  reset. The sign-out door answers `settlement.no_exit` before anything is written.
- *The sweeps* (the 12-hourly re-verify, the possession sweep, the 2FA sweep) leave such an
  account out, so nothing is queued to be refused every hour.
- *The way out stays open.* *Fresh exit*, *Change proxy* and an exit from a proxy account are
  allowed for it, alive or not. It has no exit to keep, so §28's guard on moving a working
  account does not apply.

**Why.** Every exit in the stock exists so that Telegram never sees one IP sign many accounts in
(**R5**). A selling run has refused such an account since its pre-flight was written, and TG
Lab's bridge refuses it (**D94**). Everything else dialled it from the operator's own IP. On the
operator's stock machine 276 accounts had no exit (2026-10-20).

**No `allow_direct`.** The review proposed a flag on the credential for a deliberate direct
dial. No stock account has a reason for one, and a flag nobody sets is a door nobody guards.

**What it costs.** Those accounts are not proved, read, cleared or reset until a person gives
each one an exit. The app does not give one on its own: **D97** left that to the operator as a
decision about stock. Moving an account that was signed in from this machine onto an exit is a
new IP for its session, the risk §28 records; it is also the only move that ends the exposure.

**Reconsider if:** the operator asks for accounts without an exit to be given one
automatically. **D97**'s default proxy account is then the natural source.

### D100 — A backup opens with the key file beside it and the passphrase, and has its name only once it has been opened again

*2026-11-12. From the review (`docs/REVIEW-2026-11-11.md`, W1): task 5 of the work list the
operator set, "backups that open without `app.db`: key file, second disk, restore test".*

**The rule.** A backup set is three files with one stamp, and the third is the key:
`key-<stamp>.json` is the vault's data key, wrapped by the passphrase, written beside
`app-<stamp>.db.enc` and `vault-<stamp>.zip.enc` and before either of them. A restore reads
the key from that file and never from the database. Around it:

- *Written whole, or not at all.* Each file goes to a `.part` name, is forced to the disk,
  read back and proved — an encrypted artefact is decrypted under the name it is about to
  take, a key file is compared byte for byte — and only then renamed. Whatever fails on the
  way leaves no file under either name.
- *The restore never touches a database.* `tgsell backup --restore FILE` uses the key file
  named with `--key-file`, else the one with the same stamp beside the backup, else the
  newest key file in that folder. With one, no database is opened, created or migrated. With
  none, the open vault of this data folder is used as before — and a data folder that has no
  vault key is refused in words. No command that was asked to *open* a backup mints a key.
- *An old key gains its recovery wrap when the vault is opened.* The key file is only as
  portable as the wrap inside it. A key minted before §186 opens with this machine's keyring
  and nowhere else, so the passphrase-only wrap is added at the one moment the passphrase is
  in hand, and opened once before it is stored.
- *The folder is a setting*, `TGSELL_BACKUPS_DIR`, so the copy can be on a disk the original
  is not. A folder that is not there stops the backup and is said on the bell; it does not
  stop the app.
- *A backup that stops arriving is said.* Four notices, all read off the folder rather than
  off any task: the newest is older than three intervals; there is none; the
  folder is not there; the disk has room for fewer than three more sets.
- *A set is pruned whole*, by stamp. A key file with nothing to open is never counted as a
  set, and a sealed database keeps its key when the archive after it fails.

**Why.** Both artefacts are sealed with the data key, and the only stored copy of that key was
the `vault.key` row inside `app.db`. The backup of the database was locked with a key kept
only in the database. The failure the backups exist for — the disk dies, or a power cut
corrupts `app.db` — left every `.enc` unopenable, copied off the machine or not. The restore
command made it worse: it unlocked from the live database, so on an empty data folder it
asked for a *new* passphrase, minted a new key and opened nothing, leaving an empty `app.db`
behind for the second attempt to trip over. No test called `run_backup` or `restore_file`.

**Rejected.** *Leaving the key out of the folder* is the finding. *A second secret for the key
file* (a recovery code, a printed key) is one more thing to lose on the day the first is
needed, and the passphrase already is that thing. *Storing the unwrapped key anywhere* was
never on the table. *A folder field in Site Settings* would have made the second disk a click
instead of an environment variable, and would also have made "where every credential is
copied to" something any holder of `settings.manage` can change from a browser; it stays a
setting of the machine. *A `--verify` command* was not added: the restore command is the
drill, and the write already opens every file again.

**What it costs.**

- **The folder is now enough to try passphrases against.** Before, a stolen backup folder
  held ciphertext and no key in any form. Now it holds the wrapped key, as `app.db` on the
  same disk always did: offline guessing, Argon2id at 64 MiB and three passes per guess. The
  passphrase is all that stands between a copied set and every session in it (SECURITY §9).
- **A key minted before §186 stops being bound to its machine** the next time the vault is
  opened. That binding is what made a copied `app.db` useless elsewhere; §186 gave it up for
  new keys so that a backup could be restored at all, and this gives it up for the old ones,
  for the same reason. An installation that wants it back has no switch for it.
- **A backup is written twice over in time**: every file is read back and an artefact is
  decrypted again. Seconds, on this installation's megabytes.
- **Half a set can exist.** A database that was sealed stays, with its key, when the archive
  after it fails; the failure is still reported and retried.
- **The read-back is not a scan of the medium.** The operating system may answer it from
  memory. It proves the file opens under its name today, and nothing about next year.

**Not done.** The restore has not been run on a second Windows PC; the steps are in OPERATIONS
§5 and that run is the operator's. `data/quarantine`, `inbox`, `exports`, `avatars`, `logs` and
`tglab` are not in a set and were not added.

**Amended the same day by D101.** *"A folder field in Site Settings"* is rejected above, and
the folder was an environment variable. The operator then asked for no `.env` at all, with
settings kept in the database. So the folder **is** a field in Site Settings now, for the
owner only, proved when it is chosen. The objection above was to any holder of
`settings.manage` moving it from a browser; the owner-only lock is what answers it.

**Reconsider if:** the vault key is ever rotated. Nothing rotates it today, and two sentences
depend on that: *any key file of the installation opens any of its backups*, and
`backup.key_file_beside` falling back to the newest key file. A rotation has to write its
date into the key file, or keep the old key files beside the old sets.

### D101 — There is no `.env`: a setting is a row in the database, or it is the default

*2026-11-12. Asked by the operator: "when user click the start.bat file then our project will
be automatically download and install and setup and everything and don't keep any env, make
automatically handle all the things — you can use db file or something you feel better". It
also answers review W8, found the same morning: the server had not read `.env` since
2026-10-13.*

**The rule.** Nothing reads a file of settings. What an operator changes is kept in the
database and changed in the app; everything else is the code's default. The process
environment (`TGSELL_…`) is still read, for a test, CI and a developer's window, and for the
few things that must be known before a database exists.

- *The server.* `Settings.model_config` has no `env_file`, on purpose now. A `.env` in the
  project folder decides nothing, and a test holds it there.
- *The launchers.* `start.bat` and `tunnel.bat` read no file. The port is the window's or
  8765. Whether to download without asking is the window's or yes. Whether to ask Windows for
  Administrator rights is the window's word, else the operator's choice in the app, else yes
  — and because the launcher acts on it before the app runs, it asks
  `python -m app.server.preflight launcher`, which reads the one row out of `data/app.db`
  with the standard library, read-only, and prints only what was chosen.
- *The two things that lived in the file.* **Backup folder** (`backups_dir`, a new `path`
  kind: a whole path, made and written to once before it is accepted, the owner's alone to
  change) and **Start with Administrator rights** (`run_as_admin`) are Site Settings rows.
  The proxy account has been connected in the app since 2026-10-07.
- *A file that is still there.* `.env`, `env`, `env.txt` or `.env.txt` in the project folder
  is said at every start and on the bell (`settings_file_not_read`), by the names of the
  settings in it and never a value. It is not read, not imported, not renamed and not deleted.

**Why.** For a month the app had one behaviour and three descriptions of another: the
documents, the launchers and a bell notice all said `.env` was read, and `b8cbf50` had deleted
the two lines that read it. The launchers still took the port from the file, so a port written
there sent `start.bat` to one port and the server to another. A setting that lives in a file
is also a setting nobody can see from the app, that does not travel with a backup, and that a
person must know the name of. The operator's instruction removes the file rather than
repairing it, and every setting an operator actually used in it already had, or now has, a
place in the app.

**Not imported, on purpose.** The obvious kindness — read the old `.env` once and write its
values into the database — would hand the next start a vault passphrase
(`TGSELL_PASSPHRASE` unlocks with no prompt), a data folder (an old `TGSELL_DATA_DIR` opens
an empty installation at the first-run screen) and a proxy identity (a stale one fails every
exit) from a file nobody has read since October. The file is named, its contents are listed
by name, and the operator sets what they still want.

**Rejected.** *Putting `env_file` back* is two lines and contradicts the instruction.
*A JSON settings file beside the database* is a `.env` with braces. *The port as a row* was
left out: the launcher and the server must agree on it before either can read a database,
it has one sensible value, and a window variable covers the rare machine where 8765 is taken.
*An automatic port* (take the next free one) would have to be told to three launchers, the
desktop wrapper and every upload link.

**What it costs.**

- **`start.bat` runs Python once more at each start**, before the Administrator prompt — about
  fifty milliseconds, standard library only, and skipped on the first click when there is no
  virtualenv yet.
- **A choice made in the app needs the database.** A machine whose `data/` is gone starts on
  the defaults, which is also what a restored backup does not do: the rows come back with it.
- **The batch files were changed and not run.** `cmd.exe` is not something a Linux container
  has. The three resolvers were edited to patterns already used in the same file, the tests
  read the text, and the Python half was run as a subprocess the way the launcher runs it.
  The first click on Windows is the test, and it is the operator's.

**Reconsider if:** a setting appears that an operator must change before the first start and
cannot have a sensible default. Nothing today is like that.

### D102 — A route is a screen's, or it says whose

*2026-11-12, from the operator, asked twice in one day: "frontend backend fully align each of
them? if frontend … have any gap then update", then "Backend + Frontend all updated??".*

**The finding.** 263 routes and 238 client methods, read against each other. Twenty-two client
methods had no caller. Some forty routes had no screen, and they were of two kinds that read
the same from outside: routes meant for somebody else (`start.bat` asking `/system/code`, a
script reading `/state`, the upload page), and finished work nobody could reach — a sale's
receipt and its correction, the recovery pass, the weekly clean-up of sold accounts and its
archive, two reports. Four fields were sent and typed nowhere, or typed and never sent. And
one of the reports had been wrong since it was written (`bugs.md`, 2026-11-12 cont. 2): it was
found the first time a screen drew it, which is the argument for this decision in one line.

**Decided.**
- **Every route is called by a screen, or is named in `app/server/api/callers.py`** with whose
  it is — `launcher`, `portal`, `program`, `kept`, `alias` — and why no screen needs it. The
  module is data; nothing at run time reads it.
- **`kept` is the honest kind.** A route nothing calls is not passed off as a program's. It is
  listed as kept, with the reason it is still there — *Add a proxy* came off the page on the
  operator's word and the server's half stays; the top bar draws one window button, not three.
  A `kept` entry with no reason left is a route to delete.
- **A client method has a caller or is deleted.** `client.ts` describes the interface that
  exists.
- **The fields are compared, not read.** Seventy-two pairs of TypeScript type and response
  model, by name, on every run.
- **Finished work gets its screen in the commit that finishes it.** The twelve routes that
  were waiting have theirs: Sales (a row opens the sale: the buyer's words, and *Correct this
  sale*), Live runs (*Recovery*), the Dashboard (*Stock health by country*), Settings →
  Scheduled work (*Clean-up of sold accounts*).

**Rejected.**
- *Delete what no screen calls.* Seventeen of them are an API somebody may be using with a
  key (**D75**), and deleting a route is not a reading of who calls it.
- *A screen for everything.* The internal reconciliation is three lists of offer ids; a person
  meets the same three facts on the bell, by number, each with the screen that settles it. A
  page of ids would be a worse copy of that.
- *Put the window's Minimise and Maximise back.* They were asked for on 2026-10-18 and the top
  bar has drawn only *Stop TG Sell* since at least 2026-10-20. Which of the two the operator
  wants is theirs to say, and a frameless window cannot be tried in this container.

**Cost:** one more place to touch when a route is added — which is the point. The text of
`client.ts` and of the screens is read by a Python test, so a method written in a shape the
reader does not know is reported as missing until the reader learns it.
**Reconsider if:** the web app stops being the only interface. A second client — a phone, the
programs of task 16 — is a second column in `callers.py`, not an exception to it.

### D103 — A wait Telegram asks of a stock account is written on the account

*2026-11-12, review **T3**, task 9 of the work list.*

**The finding.** Telegram answers too many requests with a wait: *do not use this account for
N seconds*. The operator's own accounts have written that down since 2026-09-08
(`seller_accounts.cooldown_until`, `sellers.open_seller`). A stock account had no column, so
its wait was known for the length of one call. A verify filed it *unreachable*, the word for
an exit that did not answer. A run wrote *"could not connect through its exit"* on an aborted
offer and put the number back to sellable, and an aborted offer is not one the buyer has seen
(**B6**), so the next run dialled the same number into the same wait. The row said *fix the
exit, then re-verify*, and every exit door agreed: *Fresh exit*, *Change proxy* and
*Fresh exit · N* offered a new IP for a signed-in account whose exit had just carried
Telegram's answer — the move `lessons.md` §28 records as what made Telegram revoke sessions.

**Decided.**
- **`accounts.flood_until`** is Telegram's own date, written by `verification.note_flood_wait`
  and never shortened.
- **One door.** Every connection to a stock account is opened by
  `verification.open_account`, which writes the wait before the error travels on. Eight
  callers asked the gateway themselves; none does now, and a test holds the services to it.
- **Nothing that only dials goes out inside the wait.** The queue's claim does not hand out
  such a task (`worker.WAITS_OUT_A_FLOOD_WAIT`); a verify answers `flood_wait` without
  dialling; the run's pre-flight refuses for free and the Sell dialog names it; the ladder
  does not queue before Telegram's time.
- **The date outlives the wait, until Telegram answers again.** Non-`NULL` means *the last
  miss was Telegram's, not the exit's*. While it is there the exit is not in doubt, the exit
  doors refuse (`account.flood_wait`), and `reproxy_and_verify` asks no exit and changes
  none. Any dialled answer clears it — alive, dead, or a miss that was not a wait.
- **The row says it.** *Telegram wait* with the time, then *wait over*; never *unreachable*.

**Rejected.**
- *Refuse at the door itself* (`open_account`, or `build_credential` as **D99** does for a
  missing exit). `settle_offer` writes the sale and then signs the account out inside a
  buyer's window, and `read_login_code` is read for a buyer who is waiting. A date on the row
  is not a reason to refuse either. If the wait is real they meet it and are deferred past it,
  as they always were; nothing is lost but one dial.
- *Hold every task that names the account.* The same two, for the same reason: holding
  `settle_offer` at the claim would hold the sale's own row back with it.
- *Skip a waiting account inside the claim's loop*, the way a leased account is skipped. The
  loop reads twenty candidates. A lease lasts minutes; a wait can last hours, and every
  account shares one `api_id` (**V5**), so twenty waiting accounts at the head of a lane would
  be the lane standing still. The condition is in the statement.
- *Keep T1's probe for this miss.* A probe is one TCP question, and one that misses moved the
  account to a new IP all the same. With the cause written down there is nothing to ask.
- *Clear the date when the wait ends.* Then the hour between the wait ending and the ladder's
  next pass reads as an ordinary *unreachable* again, and *Fresh exit* is back on offer for it.

**Cost:** a wait met by `who am I?` rather than by the connect holds back work that might
have gone through — a chat scan, say — until the date passes. Telegram's own figure is the
honest bound, and the two shapes cannot be told apart from the row.
**Reconsider if:** Telegram's waits stop being per account, or the stock stops sharing one
`api_id`: then the wait belongs on the installation, as `services/balancer` already treats the
lane, and not on the row.

### D104 — A call that is not answered ends, and so does the task around it

*2026-11-12, review **T4**, task 10 of the work list.*

**The finding.** The connect to a stock account has had a time limit since an exit that
accepted TCP and never finished the handshake stalled a 55-account import, and a verify bounds
its own three steps. Nothing else did. An exit that stops carrying a connection *after* it has
opened sends no answer and no error — Telethon reconnects through the same exit by itself —
so a sign-out, a clear, a reset, a scan or a login-code read waited until the app was
restarted. The worker renews a running task's leases for as long as the handler runs, so the
wait held one of the two interactive slots and the account with it. And a call with no
deadline cannot be cancelled either: the `finally` that puts the connection down waited on the
same exit.

**Decided.**
- **Every call on a stock account's connection has a deadline, inside the adapter.**
  `TelethonAccountSession` never awaits its client directly (`_ask`, `_answer`, `_each`).
  The figure is `verify_timeout_s` — one bound for one request through one exit — and no new
  setting. Putting the connection down has ten seconds and never raises.
- **`CallTimedOut` is a `TelegramError` and a `TimeoutError`.** The first gives it a sentence
  for every row that prints one; a bare `TimeoutError` prints nothing, and a settlement's
  *why the sign-out failed* would have been an empty line. The second keeps every caller that
  already reads a timeout as *not reached* reading it that way. It is never a verdict.
- **Silence ends a clear.** Each step of a clear is guarded on its own against a refusal,
  and stays so. A call that is not answered is not a refused step: the pass raises there,
  and nothing is written on the row as cleared.
- **Every async task kind names its ceiling**, or says it has none and why
  (`worker.CEILING_SECONDS`). A handler past it is cancelled, its `finally` runs, and the task
  fails with words — tried again, then dead with its notice. Several times what the work has
  been seen to take: a ceiling that stops work that is going well is the worse fault.

**Rejected.**
- *The ceiling alone.* It is the smaller change and it does not work: the cancel reaches a
  `finally` that waits for ever. The deadlines are what make the ceiling able to act.
- *Stop renewing the lease after a while.* The lease would lapse and the task could be
  claimed again — by a worker that is still running it, on a second connection to the same
  session file (**B23**). The slot would still be held. A lease is a claim, not a budget.
- *A deadline around each service's call* (`asyncio.wait_for` in settlement, possession,
  scrubbing…). Eight places to remember, and the ninth is the next finding. The adapter is
  the one place every call passes.
- *Record a clear's unanswered steps as failed and carry on.* Eight steps at a deadline each
  is six minutes to learn what the first one said, and a clear's per-chat guard makes it a
  deadline per chat.
- *One ceiling for every kind.* A verify is three steps; a clear of 950 chats ran nine
  minutes. One number is either too short for the second or no limit for the first.

**Cost:** a call Telegram would have answered in forty-six seconds is now a failure and a
retry. `verify_timeout_s` is the operator's to raise, and it moves every deadline with it.
**Reconsider if:** the operator's own connected account starts dialling through an exit.
Its calls are outside this decision because nothing stands between it and Telegram that can
swallow an answer; a proxy there would make T4 true of it too.

### D105 — A lease lost on the last attempt is a dead task, and being closed is not an attempt

*2026-11-12, review **W2**, task 11 of the work list.*

**The finding.** A task has three attempts. A task whose handler takes the whole app down
never reaches the code that counts the third as the last: the process is gone. The 2026-11-01
review closed that in `claim_one` — an expired lease on a spent task is dead — and in the same
change made startup give back *every* lease, as pending, without reading `attempts`. So the
row `claim_one`'s rule was written for no longer existed by the time it looked, and the task
was handed out again at every start: 4 of 3, 5 of 3, for ever.

**Decided.**
- **Startup applies the rule.** A task still leased when the app starts, on its last attempt,
  is filed dead with a sentence and left unacknowledged, so the bell shows it. It is not
  started again *in case it is what stops the app*, and the sentence says to try it again
  if it was not.
- **A stop the app was asked for is not an attempt.** From the next start, a stop and a crash
  are the same leased row. They are told apart by a mark in the data folder
  (`worker.STOP_ASKED_FILE`), written by whatever stops the app on purpose — the worker's
  loop when it is told to stop, and the desktop wrapper before it ends the server — and read
  once, then removed, by the next start. With the mark, each interrupted task gets its
  attempt back. Without it, the attempt stands.
- **A file, not a row.** One of its two writers is not Python and has no database.

**Rejected.**
- *The rule alone.* It is the five-line fix, and it turns an ordinary habit into a fault:
  every stop ends the process within three seconds (`services/window.py`, `desktop/main.cjs`),
  so closing the app three times during one long import would have filed the import dead.
- *Give every interrupted attempt back, always.* That is today's behaviour by another road:
  the task that takes the app down would have unlimited tries again.
- *Tell a crash by how soon after the start it came.* A guess with a threshold in it; a task
  that fails ten minutes in is as much a loop as one that fails at once.
- *Have the desktop app ask the server to stop, and wait.* The right shape, and a larger
  change to a part of the project that cannot be run here. The mark does not need the server
  to be alive to hear anything.

**Cost:** a power cut, a forced close and a crash still count, because nothing can tell them
apart from the task being at fault. On a machine that loses power often, a long task can use
up its three attempts without ever failing; it is then on the bell, and one click queues it
again.
**Reconsider if:** dead tasks reading *the app stopped, without being asked to* turn out to
be mostly power cuts. Then count lost leases apart from failures and give them a longer rope.

---

### D106 — A key changes something only through a route that asks for a permission

*2026-11-12, found while writing each route's needs into the API document (review §7 item 2),
task 16 of the work list. It amends **D75**.*

**The finding.** D75 gave a program a key bounded by the same permissions a person has, and
said a key with no scopes is read-only *"because every route that changes something names a
permission and this key holds none"*. The API document, once it carried what each route
needs, showed the premise to be false: thirty-six routes that change something name none.
Some decide inside the handler, and some are about the caller's own sign-in. The rest let in
anybody who was authenticated — and a key is. A key minted to read prices could put text on
this machine's clipboard, type into the phone plugged into it, point its ADB at another
device, launch a Telegram client for a stock account, and open folder windows on the desktop.
A friend's delivery key could do the last one too.

**Decided.**
- **One rule, where a key becomes a caller** (`deps._a_key_changes_only_what_a_permission_names`,
  inside `require_operator`). A request that changes something, on a route whose own
  dependencies name no permission, is refused for a key — whatever scopes it holds. A key's
  scopes are answers to the questions routes ask; a route that asks nothing was never a
  key's to open. A new route is covered the day it is written.
- **A route that only asks with a `POST` says so** — `Depends(asks_only)`, on the sell
  matrix and the marker test, after reading both handlers. A read-only key may still ask.
- **A route whose permission depends on what it is pointed at names the choices at its
  door** — `require_any_permission("inventory.write", "imports.run")` on a task's *Cancel*
  and *Retry*. The handler still decides which one; an importer's key still stops its import.
- **The document and the door read the same thing** (`deps.what_a_route_asks`). An operation
  a key is refused at says `x-person-only`; so the list of what a program cannot do is
  published, not discovered.
- **A person is not asked this.** A session is a cookie and the roles decide, as before.

**Rejected.**
- *Add a permission to each of the thirty-six.* It fixes the ones found and not the next one
  written. The gap was never one route; it was that nothing held the sentence in D75 true.
- *Refuse a key everything but `GET`.* A key with `imports.run` delivers a folder and one
  with `sell.run` starts a run; those are what keys are for.
- *Let a key through where the route cannot be found.* Not knowing what a route asks is not
  a reason to let a program change something.

**Cost:** a key can no longer use TG Lab, lock or change the caller's own sign-in, or open a
folder — none of which a program had a reason to do. A key that could cancel any task by
holding `inventory.write` still can; one that held neither permission is refused at the door
with the same sentence as before.
**Reconsider if:** a program has a real need for one of these routes. Then the route gets a
permission of its own, and a key that holds it is let in — the rule does not change.

---

### D107 — A request sent twice under one name is carried out once

*2026-11-12, review §7 item 3, task 16 of the work list.*

**The finding.** A program that asks for a change and does not hear back — a dropped
connection, a timeout, its own restart — cannot tell *it did not happen* from *it happened
and I missed the answer*. Its only move is to ask again, and for a change that is a second
backup queued, a second adjustment booked, a second run started. `docs/API.md` said an
`Idempotency-Key` header was required on two routes; nothing read it.

**Decided.**
- **A caller may name any change behind a sign-in** (`Idempotency-Key`), and for a day the
  name stands for that request. Honoured in `require_operator` — so it covers every such
  route without a line on any of them, and nobody's stored answer is shown to a caller that
  has not yet proved who it is. Names are scoped to the caller.
- ***Done* is written in the request's own transaction** (`db_session`). It commits with
  the change or not at all. That one fact carries the design: a name that is `done` was
  carried out; a name still `started` by a process that is gone was not, and may be reused.
- **The answer is kept afterwards**, by a wrapper around the app, once the request is over —
  which here is after the commit, because FastAPI commits a `yield` dependency after the
  response is sent. If the app stops in between, the repeat is told the change was made and
  its answer was not kept. It is never made twice.
  *(Since **D126**, 2026-11-18, the commit comes before the response is sent. The wrapper
  still runs after both, so this stands as written; only its reason changed.)*
- **A request that failed frees its name.** A failure is rolled back and changed nothing.
- **The same name on a different request is refused** (method, path, query, body). It is a
  bug in the caller; answering it with another request's result would hide it.

**Rejected.**
- *Reserve the name inside the request's transaction.* SQLite has one writer; a write at the
  start of every named request would hold it for the whole request, and the worker behind it.
- *Mark it done when the response goes out.* The commit comes after the response. A commit
  that then failed would leave a success on record for a change that never happened.
- *Keep failures and replay them too.* A refusal that was right at the time — no permission,
  a locked vault — would be repeated for a day after its cause was gone.
- *A key on the task.* `enqueue` has one, matched for ever; this is a caller's own name for
  one HTTP request, and it expires.

**Cost:** one more table, trimmed daily, and one wrapper on every changing request that
carries the header (none on the rest). A route that reads its own stream rather than
declaring a body is compared without the body. Answers over 256 KB are not kept.
**Reconsider if:** a caller needs a name to last longer than a day, or a route's answer is
too large to keep and its callers retry.

---

### D108 — A confirmation is a person's, and a key never reads a secret back

*2026-11-12, review §7 item 6 — the half that closes the door. Task 16 of the work list.*

**The finding.** A live run offers real accounts and signs them out when they are taken; it
cannot be undone, so it asks for a confirmation. The preview shows exactly which accounts
and hands back a token the start must present (**B15**). For a person that is *I have
looked at this list and I mean it*. A key holding `sell.run` could ask for the preview,
receive the token and present it a millisecond later: a program on both ends, and a token
that proved nothing. A hand sale's sign-out had the same shape. And two routes hand a secret
back — a stored password, a login code — to whoever holds a permission a key could be
given: `vault.reveal`, or for a login code just `sell.run`.

**Decided.**
- **A confirmation is issued to a person and accepted from a person.** A key's preview of a
  live run, or of a hand sale's sign-out, carries no token. A key's live start, or hand sale
  with the sign-out, is refused with `approval.required` — before the token is looked at,
  so a token a person was given is not spent by a program trying it.
- **A key keeps what changes nothing or can be undone:** the preview, a dry run, recording a
  hand sale without the sign-out.
- **`vault.reveal` is never a key's.** Refused at minting, not offered in the dialog, and
  taken off a key that was given it before (the row keeps the scope; the key loses its use).
- **The two routes that hand a secret back answer a person only** (`require_a_person`). Not
  `require_claimed`: the passphrase-only session of an unclaimed installation is still a
  person at this machine (**D55**).

**Rejected.**
- *Wait for the approval flow, and close this then.* The review's own order: this before any
  write tool. A door that is open while its replacement is built is open.
- *Let a key use a token a person obtained.* Then the token is a bearer credential for the
  most destructive thing the app does, valid for five minutes, and any program that sees it
  can spend it.
- *A new permission for "may start live runs unattended".* It would be given to keys.

**Cost:** a program cannot start a live run at all until a person can approve one it asks
for. That is the next piece, and the refusal's code is the one that flow will answer.
**Reconsider if:** never for the reveal half. For the run half, only through a person's
recorded approval of the exact accounts.

---

### D109 — A program asks for a live run, and a person answers

*2026-11-12, review §7 item 6 — the half that builds something to knock on. Task 16.*

**The finding.** **D108** closed the door: a key cannot give itself the confirmation a live
run needs. Closed, a program could not start one at all. That is safe and it is no use to
the program that watches prices and knows *now is the moment to sell these twelve*.

**Decided.**
- **A key may ask** (`POST /approvals/live-run`, with `sell.run`). The ask records the set
  that could be offered right now — the run's own filter — and its fingerprint. Nothing is
  started. It shows on the bell and under Settings → API keys.
- **A signed-in person answers**, and never a key, whatever it holds. A program that could
  answer its own ask would have asked nobody.
- **Approved, the run is the person's**, queued through the same steps as a run started at
  the Sell dialog (`services/run_queue`) and bound to the fingerprint recorded at the ask.
  If the stock has changed since, it is not that list any more: nothing starts, and the
  request reads *failed*, with why (**B15**, the rule a confirmation has). *Amended
  2026-11-18 (the merge review, finding 1; **D143**'s two tiers):* "changed" is the stable
  tier — a number sold, held, set aside, in another sale or offered since the ask. One that
  only went stale or met Telegram's wait while the ask waited does not fail the yes; the run
  carries the numbers asked for and skips that one at its turn, as a person's own run would.
- **The person types the buyer's name to approve**, as for a live run at the Sell dialog.
  The yes for a program's run weighs what the yes for one's own does.
- **Unanswered for thirty minutes, an ask lapses.** Prices and stock move; a yes to a
  half-hour-old list is a yes to something else. At most twenty wait at once, and the same
  ask sent again is the same ask.

**Rejected.**
- *Answer the direct start with 202 and a pending approval.* One route, two meanings: a
  caller written for `TaskOut` would read an approval as a task. Asking is its own route.
- *A standing approval* — "this key may always run this buyer". That is the unattended
  permission D108 refused, with one more step.
- *Approve from the bell.* The bell says there is something to answer; the answer needs the
  list in front of the person, and the typed name.

**Cost:** the ask checks that the numbers can be offered, not everything a preview checks.
A run that is approved can still be stopped by its own pre-flight — no connected account,
an exit that is down — and then says so on the run, as a person's own run would.
**Reconsider if:** a second action needs a person's yes for a program (a hand sale's
sign-out is the candidate). The table and the routes are built for more than one.

---

### D110 — The MCP server is a client of the API, and its tools are written by the API document

*2026-11-12, review §7 item 5, the last piece of task 16.*

**The question.** How an AI agent should reach this app, now that the API says what it does
(`api/openapi.py`), a key changes nothing a permission does not name (**D106**), and a
program asks a person for what needs one (**D108**, **D109**).

**Decided.**
- **A program of its own, `python -m app.mcp`, that calls `127.0.0.1` with an API key.** It
  is a client and nothing more, so the loopback guard, the key's scopes, the rate limit and
  the `key:<name>` audit line all apply to an agent without a line written for it.
- **The key goes to one door.** The address must be this machine or the server does not
  start; the request goes straight there, through no proxy, whatever the environment or
  Windows' own settings name; a redirect is not followed. Each is a way a request with a
  key in it ends up somewhere it was not sent — and the first version did both of the last
  two, because that is what an ordinary HTTP request does.
- **The tools come from the API document.** An operation is a tool when the document says it
  changes nothing, a key may call it, and its answer has a shape. Nothing is listed by hand
  but the order of the first thirty — so a new read is a tool the day it is written, and a
  route that changes something cannot become one by mistake.
- **Reads first.** One tool is not a read and is off unless asked for: *ask a person for a
  live run*, which starts nothing.
- **One request it cannot answer is one error.** The app not running, another program on
  its port, a message that is not the protocol's, a failure of its own: each is said to
  whoever asked, in the shape that asker checks for, and the session goes on.
- **Standard library only.** An MCP client starts it with whatever Python it is given. The
  protocol over stdio is small enough to speak directly, and one less package is one less
  thing that can differ between the client's Python and the app's.
- **The key it is given is one the secret scan knows.** This is the first thing that has a
  person write an API key into a file. `scripts/scan_secrets.py` refuses a commit with one
  in it, and `.mcp.json` is ignored by git.

**Rejected.**
- *Import the app and call its services.* It would be inside every guard instead of in
  front of them: no key, no scopes, no audit line, and a second way in to keep safe.
- *One tool per route, all hundred.* A tool list an agent has to read before it can do
  anything. Thirty first; the rest behind a setting.
- *A hand-written tool list.* The day a route changes and the list does not, an agent is
  told something false about what a tool does.
- *Claim the protocol's two newest revisions.* `2025-11-25` and `2026-07-28` exist, and the
  specification could not be read from where this was built. It claims the three it was
  written against; a client offering a newer one is answered the newest of those.

**Cost:** it speaks the protocol itself, so a change to the protocol is ours to follow.
Revision `2026-07-28` drops the handshake this server speaks; today's clients look for the
new way first and fall back, and a client that stops falling back will not connect.
**Checked with** the official client libraries (Python SDK 2.3.0, TypeScript SDK 1.32.2);
not yet inside a desktop application, and not on Windows (`docs/MCP.md`).
**Reconsider if:** clients stop falling back to the handshake, or the protocol moves faster
than this can follow — then take the official SDK — or a client needs something stdio
cannot give.

---

### D111 — The first run asks Windows, not the app: no device-access wizard

*2026-11-12. The operator: "when user first download and open the software it will take access
from powershell or cmd administration access when user yes then download all and install and
automatically setup".*

**The question.** A new PC opened on a three-step wizard — this workstation, device access,
ready — before anybody could sign in. It asked a person to grant the app's own capabilities,
right after `start.bat` had asked Windows for Administrator rights and installed everything.

**Decided.**
- **The Administrator prompt is the consent.** `start.bat` asks it before it downloads or
  installs anything (since 2026-10-21); saying *Yes* is the person agreeing to what the app does
  on this PC. The app asks nothing more on the way in.
- **Nothing is withheld by default.** This was already so before a choice is saved
  (`device_permissions._granted_names`); the wizard only asked a question whose default was the
  answer. *My account → Device access* is where it is changed, and where *Verify now* and
  *Restart as Administrator* already were.
- ***This PC* moved beside the capabilities.** The wizard's first step — what `start.bat` has put
  here and what is still to fetch — is a panel under Device access, read live.
- **The gate's choice of face is a pure function** (`gateFace.ts`), held by node tests, so the
  steps that come next (the PIN and the second factor after sign-in, the guided setup) are added
  to one tested place.

**Rejected.**
- *Keep the wizard and pre-tick everything.* A screen whose answer is always *Continue* teaches
  people to press Continue.

**Cost:** a person who said *No* to Windows' prompt is not asked anything either; the
capabilities that need Administrator rights read *Needs admin* under Device access, with
*Restart as Administrator* beside them. The device-access routes still answer this machine
without a person, as they had to before sign-in (`docs/TODO.md`).

---

### D112 — Each person's password opens the vault; the vault key becomes the recovery key

*2026-11-12. The operator asked for the app to open on an email and a password, and chose,
when asked what becomes of the vault key: "each person's login password unlocks the vault, and
a backup is restored with the owner's password".*

**The question.** Two secrets stood between a person and the app after every start: their
password, which says who they are (D55), and the vault key, which opens the encrypted store
and was typed on a screen of its own (§216). The first run asked for the vault key to be chosen
and typed twice, with no recovery.

**Decided.**
- **A copy of the vault's key for each person**, under their own password, in the vault's own
  row (`services/vault_keys`): the *machine* half with this PC's keyring pepper, which a
  sign-in opens; for an owner, a *backup* half without it, which opens a backup on a
  replacement PC. Written when a person is made, when they change their password or an owner
  resets it, and at a sign-in that finds it missing or behind.
- **The vault key becomes the recovery key.** For a new installation the app makes it — six
  groups of five from an alphabet with no 0/O, 1/I/L, U/V — and shows it once, on a screen
  the gate holds until the person says it is saved. It is asked for only when no password can
  open the vault, and it may be typed loosely (case, spaces, a forgotten dash). An
  installation made before keeps its chosen vault key as its recovery key, asks for it at one
  more sign-in, and from then on the password is enough.
- **A copy records the password it was made under** (`password_changed_at`, as the column
  stores it). A password changed while nothing held the key — a reset from a terminal — is
  seen as a copy behind, not tried and failed; the recovery key opens the vault that once and
  the copy is made again.
- **The command line, the restore and the scripts take the recovery key or a password**
  (`unwrap_with_anything`); the sign-in tries only the person's own copy.

**Rejected.**
- *Windows keeps the key and the vault opens by itself.* Anyone at this Windows account would
  have the vault open; the operator chose against it.
- *The password alone, no recovery key.* A forgotten password — or one reset elsewhere, as
  website accounts will be (task A6) — would be a lost vault. A key shown once and asked for
  almost never is the price of there being a way back.

**Cost:** a backup folder is as strong as the weakest owner's password now, not only the
recovery key (SECURITY §9). A copy is one or two Argon2id runs (~0.1 s each) when a person is
made or a password changes. And the recovery key is one more thing to keep — once.

---

### D113 — A person chooses a screen-lock PIN before the app opens; the second factor is the Saba Center account's

*2026-11-12. The operator: "if successful login then portal and also show the setup pin and 2FA,
but if user can skip 2FA for set latter" — and then, asked which second factor team members
should use once they sign in through center.sabamobela.com: "the center account's".*

**Decided.**
- **A PIN before the app** (A3). A signed-in person with no screen-lock PIN meets *Choose your
  screen-lock PIN* — the PIN twice and their password — before anything else opens
  (`gateFace` → `set-pin`). Every later sign-in ends on the lock screen (§217). A session that
  is nobody's (the vault-key-only session of an unclaimed installation, D55) is never asked.
- **No removing it.** *Remove it* came off *My account → Security*: a removed PIN would be asked
  for again at once. *Change PIN* stays; `DELETE /auth/screen/pin` stays for the API.
- **No second factor of TG Sell's own.** Team members sign in through the Saba Center gateway
  with their authenticator code there (task A6, the website's Phase 30). Until then the local
  two-factor settings stay as they are, and go with the local sign-in in A6.

**Rejected.**
- *The PIN as an optional step.* The curtain is the only thing between a session and a desk
  left for a minute; an operator who skipped it would have a lock button that does nothing.

---

### D114 — The app is the setup page until a Telegram account and the proxy account are connected

*2026-11-12. The operator: "after successfully login our system guide and setup whats need
before imports or something else. So user don't have any options setup first … First user
connect telegram account, then proxy account. After setup both then user click for imports or
go others pages — without set-up user can't do anything."*

**Decided.**
- **A setup page, and nothing else, until both are in** (`features/onboarding/SetupPage.tsx`,
  `/setup`). Three steps in the order the work needs them: *Connect your Telegram account*,
  *Connect the proxy account* (waiting until the first is done), *Import your accounts*. Each
  connect step opens the very modal *Connects* opens.
- **Every other page sends you there** (`setupGate.ts`, held by node tests), and the rail draws
  them with a padlock and a tooltip saying why, under a *Start here — Set up* item. *My account*
  stays open: the PIN, the sessions, signing out. The welcome tour waits until setup is done.
- **The facts are the Dashboard checklist's** (`GET /onboarding`): an authorised seller account,
  a proxy account's identity — read from the tables, never ticked by hand. Only these two hold
  the app shut; importing, verifying, prices and selling are what it is for.
- **A person who may not connect** (no `sellers.manage` or `settings.manage`) sees the step and
  *An owner connects it — you may not*, rather than a button that fails.
- **An installation that already has both sees nothing new.**

**Not done, on purpose:** the server refuses nothing for want of setup. What cannot work without
an exit is refused already (D99), and a program holding a key is not a person to guide.



---

### D115 — People sign in with their Saba MoBeLa account, through Saba Center

*2026-11-12. The operator: "center.sabamobela.com — only those users have account this site,
using the same credentials user will be login our software. Think about a central gateway we
can use this gateway for multiple project." Asked, they chose: team members with an access
switch per project, no licence; the second factor is the center account's authenticator code;
a PC that has signed in before may sign in offline for up to 7 days.*

**Decided.**
- **Saba Center checks the sign-in.** The email, password and authenticator code go from this
  app's own server to `POST /api/v1/center/desktop/sign-in` at `TGSELL_CENTER_URL` (default
  `https://center.sabamobela.com`; the website's `DOCS/center-gateway/plan.md`), which checks
  them, then the project switch *TG Sell*, in that order. Its refusals are shown in its words;
  a wrong password or code counts toward this PC's lockout as before. No proxy, no redirect,
  HTTPS unless the address is this PC (`infra/center.py`).
- **There is no account of this app's own.** The person is found here by their address, or made
  (`users.create_center_member`): the first person ever signed in through the gateway owns this
  PC, later ones arrive as members and are given more here by an owner. An account made before
  the gateway is found by its address and keeps its name and role. A person switched off here
  stays off whatever the gateway says.
- **The first sign-in on a PC makes the vault** and shows its recovery key once (D112). The
  password is kept here only as a hash of what the gateway last accepted; a password changed on
  Saba MoBeLa leaves the person's copy of the vault key behind, and the recovery key **or the
  previous password** opens the vault once, after which the new one does.
- **The gateway's tokens are kept as little as possible.** The refresh token is sealed with the
  vault key on the person's row (`users.center_refresh_enc`), so it can be read only while the
  vault is open; the access token is in memory only.
- **Seven days without the gateway** (`_sign_in_offline`). When it cannot be reached at all — no
  network, a timeout, a server error, something that is not the gateway — a person who has signed
  in here through it before may sign in with the password it last accepted, and no code, until
  seven days after it last answered for them (`users.center_contact_at`). Nobody new may; an
  account from before the gateway may not; the session says it is offline and until when.

**Rejected.**
- *An off switch for development.* A setting that turns the gateway off is a way round the team
  manager's switch on every PC; the tests use a fake gateway (`tests/fake_center.py`) instead.
- *Trusting a cached "yes" for ever offline.* The bound is the operator's: seven days, and a
  code is impossible without the gateway — written down here as the cost.

- **The sign-in stays true while the app is open** (`center_keep_alive`, every five minutes).
  For everybody signed in, the gateway is asked again — the access token, refreshed with the
  sealed refresh token when it has run out, each refresh the gateway's own re-check of the
  account and the switch. A no signs the person out here at once; no answer marks their
  sessions offline, and seven days after the last answer signs them out. Signing out of the
  last session here ends this PC's session at the gateway (best effort, three seconds at most).

**Cost:** a PC that has never reached the gateway cannot be used at all, so the website's
gateway (and the DNS record for `center.sabamobela.com`) must be live before this ships; until
the record exists, `TGSELL_CENTER_URL=https://sabamobela.com` reaches the same gateway. A person
switched off on the website keeps working here for up to five minutes. And a session that
ended by itself here (sixty idle minutes) leaves its gateway session to run out on its own.


### D116 — The app is Saba Center; only the names a person reads change

*2026-11-13. The operator: "rename the git repo — keep saba-center … in this project lots of places
we used TG Sell, so we need to rename … Saba Center". Asked how deep, they chose visible names only.*

**Decided.** Everything a person reads says **Saba Center**: the window and tab title, the
manifest, sign-in and setup, the rail, Stop, the console banner, the launchers, the installer
(`Saba-Center-Setup-<version>.exe`), the delivery portal, the CLI's help, the MCP description, the
recovery-key file. The repository is `muhammadrakib2299/saba-center`. Messages that called the
gateway "Saba Center" — *Saba Center cannot be reached* — say *the sign-in server* now, so the app
never seems to talk about itself; the documents call it *the Saba Center gateway*.

**Kept, on purpose.** The installed app's data folder (`%LOCALAPPDATA%\TG Sell Automations`), the
keyring service `tg-sell-automations` and the no-keyring pepper, the gateway's project key
`tg_sell`, the `TGSELL_*` settings, the Electron `appId`, the `tgsell` command, the
`X-Requested-With: tg-sell` header, the `tgsell.*` browser keys, the User-Agent strings, the
`/tglab` route. Each points at data that exists or at the website.

**Rejected.** *Renaming the identifiers too, with migration code.* It moves a vault, a pepper and a
data folder on the office PC for a name nobody sees, and the gateway key would have to change on
the website in the same minute.

**Cost.** The code and its comments keep the old internal names, and the window finder and the
tunnel's self-check accept both names for a window or portal an older build opened.

### D117 — The website's look, app-wide

*2026-11-13, after sabamobela.com/login and /register. The operator chose app-wide, and the
website's four-square mark beside the name.*

**Decided.** Through the tokens (`styles.css`) and the shared components (`ui.tsx`), so every page
changes at once: the website's red accent; **square corners** (the three radius names are 0);
Archivo 800 for titles and the wordmark beside IBM Plex for words and figures; a red `.eyebrow`;
flat fields on the sunken tint with a dark hairline and a red focus ring; a display-face primary
button with a `bar` form for forms (label left, arrow right); underlined links. The mark is the
four squares (`BrandMark`/`BrandWord`), in the favicon and the desktop startup window too.

**Rejected.** *The first-run screens only.* Two looks in one app read as two products.

**Cost.** All 52 contrast pairs re-checked (one green deepened). Charts, avatars and dots stay
round; everything else is square.

### D118 — One first-run frame, and no step strip on it

*2026-11-13. First: "when user click to open our software … show full workflows nicely";
then, on seeing it: "in sign in page step 1–5 text and also in top showing the 5 step line,
remove them".*

**Decided.** Sign-in, the vault, the recovery key, the PIN, Telegram, Proxy and Ready stand in one
frame (`JourneyFrame`): the brand over a dark rule, a title, at most one line, the form. Until both
connections are in, the journey is drawn **in place of the shell** — no padlocked rail beside it —
and *You're ready* is drawn once when they land. The welcome popup is gone; Ready is the welcome.
The five-step strip and the *STEP n OF 5* eyebrow were built, seen, and taken off the same day.

**Kept.** `journey.ts` still orders the steps; the setup screens use it to pick the next one.

### D119 — No banners: the status strip says it

*2026-11-13. "Development instance — Telegram is simulated — remove all this type of text, it
takes space."*

**Decided.** The strip across the top of every page goes. *Telegram simulated* and *offline sign-in
until …* (amber, the full sentence on hover) join the status strip at the foot, where *worker
stopped* already was. A problem on one screen is said on that screen.

**Cost.** An offline sign-in is quieter than it was — amber in the strip, not a band across the
page; it still ends when the seven days do (D115).

### D120 — Device access is two boxes

*2026-11-13. "Don't explain in UI … keep so simple and one or two checkbox type."*

**Decided.** *Allow device access* (all capabilities on or off, as the toggle was) and *Run as
Administrator* (checked and fixed when this copy is elevated; otherwise it offers the elevated
restart), each with its state in a few words — *On · 4 not working*, *No · 3 need it* — and a
refresh icon. The capability list, its descriptions and *This PC* are off the screen; the checks,
the confirmations and the restart are as they were. `GET /system/permissions/workstation` stays,
registered as kept in `api/callers.py`, for support.

### D121 — The app's own motion: loading and welcome

*2026-11-13. "Explore animejs.com … create our own animations for loading purpose and also
welcome."*

**Decided.** Worked out from anime.js's vocabulary — a staggered wave across a grid, a spring, a
line that draws itself, items that arrive one after another — and built from the brand's four
squares, in CSS (`components/motion.tsx`; *the mark moves* in `styles.css`): `MarkLoader` (the
squares take turns) for screens, pages, panels and the desktop startup window; `BrandIntro` (the
squares assemble, the name rises letter by letter) once per opening; `DrawCheck` on Ready.

**Rejected.** *anime.js itself.* A library for four effects CSS already does, and a second motion
system beside the one the style gate holds.

**Cost.** The reduced-motion rule stops all of it; a still mark has to say *loading* on its own,
so every loader that stands alone has a word beside it.

### D122 — A new light theme: white on near-white, framed in ink

*2026-11-13. "In light mode all pages, sections, each and every background color looks so poor —
try a different theme for light mode."*

**Decided.** White surfaces on a near-white canvas (`#F5F5F3`), fields on `#EFEEEC`, quieter
hairlines, and the rail in ink (`#1C1A19`) as the frame. The open rail item is drawn in the rail's
own colours with the red bar, and the mark's ink squares take the colour of the text around them,
so both read on the dark rail. The dark theme is unchanged.

**Rejected.** *The warm grey of D117's first day.* Page, field and rail a few shades apart: nothing
separated.

### D123 — TG Lab is Account Lab; Settings is App settings

*2026-11-13. "In future we import lots of platforms' accounts like WhatsApp, Tinder, FB … just now
rename the name only", and "setting — make App settings".*

**Decided.** The names a person reads — the rail, the page titles, *Open in Account Lab*, the
device-access capabilities, the messages, the API reference, the console banner. The route
`/tglab`, the code and the API stay.

### D124 — One close button

*2026-11-13. "I saw two close icons — keep one."*

**Decided.** Our × (*Stop Saba Center*) is drawn only when the native window frame was actually
taken off (`/system/window/strip-frame` answered `frame_stripped` or `already_frameless`). Where the
frame stays — a browser tab, a window the server could not find — its own × is the close.

### D125 — The app also runs on a server, at its public address, to signed-in people only

*2026-11-18. The operator: "we need to deedploy this app also in server inside this
https://center.sabamobela.com/", then "so you directly depoly … this as it is have day by day
we will udpate", and when told it could not go as it stood: "if the proeject is not ready to
deploy then make it ready first then deploy". Who uses it: "Only my own team."*

**The question.** The app answered the machine it runs on and nobody else (§193, D14, D75, and
`PRODUCT.md`: *serving anyone but this operator, over anything but 127.0.0.1* was a non-goal;
remote access *"declined… or taken properly, never half-taken"*). A good deal was safe only
because of that: routes that ask nobody who they are, cookies sent over plain HTTP, a key that
needs no password. Put on a server unchanged, the app would refuse every visitor, the operator
included.

**Decided.** One setting, `TGSELL_PUBLIC_URL`, makes a copy *the one on the server*. Without it —
every PC — nothing changes, and a test holds that. With it:

- **The door moves from *which machine* to *who*.** A request for the public name that came
  through the one proxy the server names (`TGSELL_TRUSTED_PROXY`) reaches the app. Every route
  that asked for a session still asks, and a session cookie is accepted there.
- **Only the proxy is believed about who is calling** (`main.TrustedProxy`): the last address in
  `X-Forwarded-For`, from that one address. Anybody else who sends the header is who they
  connected as.
- **Nothing that came through the proxy is this machine**, whatever it claims. The routes that
  need no sign-in — stopping the server, the window, the code-freshness check, device access —
  go on answering `127.0.0.1` alone.
- **A key from the public address delivers accounts and does nothing else**, as from any other
  device. It asks for no password and no code; reaching the whole API with one would be a second
  door beside the sign-in.
- **Nobody signs in without the sign-in server.** The seven offline days (D115) are a PC's: on
  a server, a password with no authenticator code would be a weaker sign-in that opens whenever
  the gateway beside it restarts.
- **The cookie is `Secure`.** On a server it travels over HTTPS or not at all.
- **A stranger is told nothing about the inside.** Not signed in, at the public address:
  `/health` says whether the app is up and nothing else; `/auth/session` says there is a
  sign-in to do, not whether the vault is open or how many people are in.
- **The vault never opens by itself there.** `TGSELL_PASSPHRASE` and server mode together are
  refused at start, and so is server mode with no proxy named, a plain-HTTP address, or a path.

**What this replaces.** The non-goal in `PRODUCT.md`, and §193's "a different product": it is
this product now, in a second place. D16's *nothing leaves the machine* stands as written for a
PC; the server is the operator's own machine too, and its copy keeps its own data.

- **An address that goes on guessing is stopped itself** (added the same day). On a PC every
  request is one address and the count per address was removed for that reason (§193); on a
  server the addresses are other people's, so there it is counted again, several names wide
  (`ADDRESS_FAILURES_FACTOR`), and a stopped address is refused before the sign-in server is
  asked.
- **The vault's pepper is a secret of the server** (`TGSELL_PEPPER`), not the keyring's and
  never the constant the app falls back to without one. Required there, refused on a PC.
- **The API document is read by somebody signed in**, at the public address. On this machine it
  is read freely, as before — by a person, and by a program finding its tools (D110).
- **Every door was tried.** One test walks all of the app's routes as a stranger at the public
  address — 260 of them, checked against the API document so that none is missed — and lists
  by hand the few that answer: the interface, *is there a sign-in to do*, *is the app up*, the
  delivery portal's page, and signing out or locking with no session, which ends nobody's.
  The first version of that test tried four routes and looked complete; its own count caught
  it.

**Not decided here, and not built yet:** the Windows-only parts hidden (Account Lab, device
access, the window, *reveal in folder*) — built 2026-11-18, `todo.md` V2b; the container and the road to it; and one sign-in for
`sabamobela.com` and `center.sabamobela.com`, which needs the vault to open without a typed
password (`docs/superpowers/specs/2026-11-18-saba-center-on-the-server-design.md`).

**Rejected.**
- *A switch that only opens the door.* Everything above except the first bullet is what was
  safe by accident. Opening the door without them is the half-taking D75 warned of.
- *Believing uvicorn's `forwarded_allow_ips` for the proxy.* It rewrites the caller's address
  and leaves no mark that a proxy was involved, so a forwarded request could not be told from
  a local one. The app does it itself and keeps the mark.

**Cost.** A second way for every access rule to be right or wrong, held by
`tests/test_the_app_on_a_server.py`. A server whose gateway is down lets nobody in. And the
copy on the server will hold Telegram sessions behind one sign-in: before the first account is
connected there, the server itself is to be made safe (the design, section 6).

---

### D126 — A request's transaction is committed before its answer is sent

*2026-11-18, found twice on one evening on the operator's new PC (`lessons.md` §44).*

**The finding.** Every route takes its database session from one dependency, and that
dependency is a `yield`: what follows the `yield` is the commit. The framework runs what
follows a `yield` **after it has sent the response**. So for a few milliseconds the caller
holds an answer the database does not yet say is true. On 2026-11-17 that signed a person out
at 19:32 UTC — their own next request could not see them (`bugs.md`, 2026-11-18, the second
entry) — and at 21:23, 21:29 and 21:40 it told the Imports page *No task with id 245 / 268 /
383*, each a moment after the import that made the task had answered with its id.

The sign-in was mended where it hurt: it commits before it makes a session. That was the
right fix for the wrong size of problem. The routes queue a task in twenty-four places, three
screens ask for a task the instant they have one, and any route may answer with something the
next request will ask about.

**Decided.**
- **The transaction is finished when the route's function has returned and its answer is
  built — and the answer is sent afterwards.** The framework's own switch for exactly this
  (`Depends(..., scope="function")`), used in one place: `deps.db_session` is now a plain
  dependency that takes the generator (`deps.request_transaction`) with that scope. No route
  changed. Every `Depends(db_session)`, written or still to be written, has the new order.
- **A commit that fails is the request's answer.** Before, the caller had already been told
  it worked, and the failure was a line in the log.
- **One test walks every route** and fails for one that leaves anything with a `yield` to be
  finished after its answer. A route that has to read the database while it streams would be
  named there with its reason; there is none — the four that stream build their whole answer
  first.

**What does not change.** *Done*, for a named request, is still the transaction's own word
(**D107**), and its answer is still kept by the wrapper once the request is over. A sign-in
still commits before it makes a session: that is about a token existing at all, and stands
on its own. A route that fails is rolled back as it was.

**Rejected.**
- *Commit in each route that hands something out.* That is the sign-in's fix, twenty-four
  more times, and the twenty-fifth route would be written without it.
- *Commit in `enqueue`.* A task would then be committed in the middle of a request that could
  still fail and roll the rest back.
- *Teach the screens to ask again on a 404.* The answer would still be untrue when it was
  given, and the next caller is a program that does not know to ask twice.
- *Write `scope="function"` at all 205 uses.* The same order, kept in 205 places instead of
  one — and a new route that forgot would be back to the old one, silently.

**Cost.** An answer waits for its commit: one write to the log file of a database on the same
disk. And a failing commit is now seen by whoever asked, which is the point.
**Reconsider if:** a route needs the session while its answer streams. It then takes
`request_transaction` itself with the request's scope, and is named in the walk with why.

### D127 — A new recovery key for a vault that stays

*2026-11-18.* The operator, stopped at the vault step of the server copy without the key:
*"showing there the vault key, but i don't [know] the vault key how i recover, add also
recover the vault key"*. The same week a PC's recovery key was typed into a chat (`todo.md`,
N7). The recovery key is shown once, to whoever makes the vault (**D112**), and until now the
only remedy for one that was lost or seen was a new vault.

**Decision.** An owner who is signed in, with their own password in the request, is given a
new recovery key. The vault's key is wrapped under it **in place of** the old recovery key —
both halves the passphrase has, the one with this machine's pepper and the one without
(`secrets.under_a_new_passphrase`) — and it is returned once, in that answer
(`POST /auth/vault/recovery-key`, `Cache-Control: no-store`). The vault's own key does not
change, and neither does anybody's copy of it: every password that opened the vault still
does, and nothing sealed in it is touched.

- **An owner**, by the permission that already means *the last lock is the owner's*:
  `safety.override`, owner-only and not grantable. No new permission. An admin locks the
  vault and manages people; what replaces the key that opens everything is not theirs.
- **The password again**, by the rule the screen-lock PIN and the second factor have
  (**D80**): a session found unattended must not be able to mint the secret behind it.
- **A person, never a program.** An API key is a string in somebody else's file; what this
  hands back would be in that file's hands. On a server it is behind the sign-in like every
  route, and a key from another device still delivers accounts and does nothing else
  (**D125**).
- **Refused:** no session; a locked screen; anybody but an owner; a wrong or missing
  password; a shut vault (the key is wrapped from memory, and there is none); and an
  installation that opens its vault from `TGSELL_PASSPHRASE` in its environment — a
  developer's convenience, whose next start would not open.
- **Written down:** `vault.recovery_key_replaced`, by whom and when. Never the key, old or
  new: not in the audit trail, not in the log.

**What it is not, said on the screen as well.** It is not a new vault. Because the vault's
own key is the same, a copy of the *wrapped* key from before — an older `app.db`, the key
file beside an older backup — still opens with the recovery key from before, and what it
yields decrypts today's data. So a backup made before the change opens with the old key (or
an owner's password, as always), which is wanted; and somebody who holds both the old key
and such a copy is not stopped by this, which is the limit of it. Stopping them is a re-key
of everything sealed, a different and much larger operation (`scripts/rekey_vault.py` is the
nearest thing, built for a vault nobody can open).

It also recovers nothing for a vault that is shut and that nobody can open. That is still
the recovery key's job, and what the vault step now says is who else can open it
(`bugs.md`, 2026-11-18).

**Rejected.**
- *Show the current recovery key again.* Nothing holds it: it is a passphrase, not a stored
  value, and keeping it to show would be keeping the key to everything in the clear.
- *Let the sign-in server reset it.* The sign-in server has no part of the vault and must
  not: it says who a person is, and the vault is this installation's.
- *A new permission.* One more owner-only key, for one button, that would have meant the
  same thing as the one there is.

**Reconsider if:** a recovery key is known to have leaked together with a copy of the
database or a backup. Then this is not enough and the re-key has to be built.

---

### D128 — One sign-in for both sites: the website vouches, the app finds or makes the person

*2026-11-18. The operator: "if the user already login sabamobela.com this site as a admin and
also acces abnd permission for saba center then user need to the full saba center in this
https://center.sabamobela.com/". The website's half is its commit `7a3cc44` (CG-15a).*

**The question.** Somebody signed in at `sabamobela.com`, with the *Saba Center* switch on for
them, opens `center.sabamobela.com` and meets a second sign-in. The website's session cookie
is its own host's and never reaches this app, and nothing should make it.

**Decided.** An authorization-code hand-off with PKCE, on a server only (on a PC both routes
are 404 and nothing changes):

- `GET /auth/handoff/start` makes a `state` and a verifier, keeps the verifier in this
  process's memory against the state (five minutes, at most 256 waiting, the oldest giving
  way), puts the state in a cookie of its own (`tgsell_handoff`: `HttpOnly`, `Secure`,
  `SameSite=Lax`, `Path=/api/v1/auth/handoff`, five minutes) and sends the browser (`303`) to
  the gateway's `authorize` under the address this app already has (`TGSELL_CENTER_URL`), with
  the project, the state and the verifier's SHA-256 — never the verifier.
- `GET /auth/handoff/callback` believes a way back only if its `state` is this browser's
  cookie's and a waiting one, and spends it before anything else. The website's
  `access_denied` and `temporarily_unavailable` end in words. Otherwise **one** exchange,
  server to server (`POST …/center/handoff/exchange` with the code and the verifier), never
  retried: a code shown twice ends the session its first use opened, so an exchange that got
  no answer is a hand-off that starts over.
- **Then the form's own rules** (`auth._admit_by_handoff`): the address lockout of D125 first
  (before the gateway is asked); no vault yet — refused, the first sign-in of an installation
  is on the form, where the recovery key is shown once; switched off here — refused; the vault
  shut — no session, the form opens it; then the person, found by their address or **made**,
  the first ever linked being the owner (as `_link_member`). The session is the form's: the
  tokens kept, `_complete_login`, the cookie exactly as the form sets it, `303 /`, audited
  `via: handoff`. Every failure is `303 /?signin=<reason>` from a closed list, with the
  hand-off cookie cleared; every answer `no-store` and `no-referrer`.
- **A person made by a hand-off has no password here** (`users.NO_PASSWORD_KNOWN`): none came
  with it. So no copy of the vault key is made for them, and what asks for a password — the
  PIN everybody chooses first (D113), a new recovery key — says *sign in here once* rather
  than *wrong password*. The session answer carries `password_known: false` and the PIN step
  says it before anything is typed. One sign-in on the form puts the password and the copy
  in place.
- **The gate.** *Continue with your Saba MoBeLa account* is the first button on a server, the
  form under it. A signed-out arrival goes there by itself, once per tab: not when it has just
  come back with a reason, not again in a tab that went or was signed in (so *Sign out* ends
  on the form, not signed straight back in), not in the middle of the form's vault step.

**What stops what.**
- *A forged sign-in* (a link somebody made, sent to somebody else): the state. A way back is
  believed only in the browser that was sent away, by its own cookie; a state learned
  elsewhere spends nobody's hand-off but its own.
- *An intercepted code* (the address bar, a log, a referrer): the verifier. A code is worth
  nothing to whoever cannot show what hashes to its challenge, and the verifier never left
  this process. The callback's answer says `no-referrer`, and a code of a shape the gateway
  never gives is not sent on.
- *An open redirect*: nothing a caller sends chooses an address. Out goes to the gateway
  address in this app's settings with this app's project; back goes to `/` on this host, with
  one of the service's own reasons.
- *A replay*: the state is spent on first use, whatever follows; the code is the gateway's to
  spend, and it ends the session of a code shown twice; this app never shows one twice.

**Rejected.**
- *Reading the website's session from here* (a cookie for the parent domain). One cookie for
  two applications is one theft for both, and it would make the website's session this app's
  credential with none of the gateway's checks.
- *A token in the address* (an implicit flow). It would sit in the history and the logs as a
  sign-in anybody could replay.
- *Retrying an exchange that got no answer.* The gateway revokes the session of a code shown
  twice; a retry would be the attack it guards against, made by us.
- *Making nobody* — the first draft. It refused anybody not yet linked here, so the hand-off
  worked only for people who had already used the form. The person is the website's to vouch
  for; what the hand-off cannot do is know their password, and that is said where it matters.

**Cost.** A person made this way meets *sign in here once* at the PIN step, and cannot pass
it otherwise. A shut vault still needs the form (or D129). A restart forgets the waiting
hand-offs: whoever was away presses the button again. Two more doors for a stranger, listed
by hand in `tests/test_the_app_on_a_server.py` and held by
`tests/test_one_sign_in_for_both_sites.py`.
**Reconsider if:** the website can pass a password-equivalent proof that opens a copy of the
vault key (it cannot, and should not), or the app leaves the server.

---

### D129 — The server opens its own vault for a person the sign-in server vouches for

*2026-11-18. The owner, asked whether the copy at `center.sabamobela.com` should open its own
vault for somebody the sign-in server vouches for: "go with your recommendations and take
best decisions" — the recommendation was yes. Decided that day: **on, for the hosted copy**.*

**The question.** The vault shuts with the last session, on a server as on a PC, and only a
person's own password opens it again (**D112**). On the server that has gone wrong twice in a
day: a second person with no copy of the key met a vault step they could not pass (`bugs.md`,
2026-11-18; `todo.md`, V10, V11), and one sign-in for both sites (**D128**) brings no password
at all, so a hand-off over a shut vault could only end on the form.

**Decided.** One setting, `TGSELL_SERVER_OPENS_VAULT`, **off unless set**, **refused on a PC**
(the app does not start with it there).
- **On:** while the vault is open and there is no current server copy, one is written
  (`services/server_vault.keep`, at every sign-in): the vault's key wrapped (AES-256-GCM)
  under a key derived with Argon2id from the server's pepper (`TGSELL_PEPPER`) and nothing in
  the data folder — a fixed label and salt, no secret of the folder's
  (`secrets.seal_for_the_server`). It is its own row (`settings[vault.server_copy]`), not part
  of `vault.key`, so a backup's key file does not carry it.
- When a person **the sign-in server has just vouched for** arrives — on the form, after the
  password, the code and the switch, or from the website after the exchange — and this
  installation lets them in (not switched off here), and the vault is shut: it is opened with
  that copy (`server_vault.open_for`), written down as `vault.unlocked` by `server`,
  `{"with": "server_copy", "for": <who>}`. On the form the person's own copy is then made
  while their password is in hand. A stranger, a refused exchange, a wrong password, a person
  switched off here: nothing is opened.
- **Off (the default):** no copy is written, and one found when the app starts is removed
  (`vault.server_copy_removed`), so turning it off takes back what it gave.
- **The vault still shuts** when the last person signs out, as before; with the switch on the
  next vouched sign-in opens it again. That answers V11 without the scheduled work running
  with nobody signed in.

**The trade, plainly.** With it on, **whoever holds both the data folder and the server's
environment file opens the vault without anybody's password.** The two sit on the same
server, so a full copy of that server is a full copy of everything sealed. With it off, one
sign-in works only while the vault is open, and a shut vault waits for somebody's password on
the form. The owner chose on; the code's default stays off, so that no installation gets it
without saying so.

**Rejected.**
- *Keep the vault open when the last person signs out* (V11 as asked). The key would stay in
  memory between sign-ins, and everything scheduled would run with nobody signed in.
- *Wrap it under something in the data folder.* Then the data folder alone would open it.
- *Let the website send something that opens the vault.* The sign-in server says who a person
  is; the vault is this installation's (D127).

**Cost.** One Argon2id run when a copy is checked or written (once per process, remembered
after). A pepper changed or lost makes the copy useless (it is written again at the next
ordinary opening). And the trade above, for as long as the switch is on.
**Reconsider if:** the server's environment file can no longer be kept apart from anybody
who may read the data folder, or the server is backed up somewhere both travel together.


### D150 — A run the app stopped under is not started again, even when the stop was asked for

*2026-11-18, an audit of how a run is run on the server side. It amends **D105**.*

**The finding.** D105 tells a stop from a crash: a stop the app was asked for leaves a mark,
and the next start gives each interrupted task its attempt back, because being closed is not
an attempt. Right for an import, and wrong for a run. A `sell_run` is queued with one attempt
(`run_queue`: *a run is never retried*), so the attempt given back was its only one: the next
start queued it again, with the payload it was queued with, and the run began by itself with
nobody there. Closed during its first number, before the number went out, the set it was
confirmed for is still the set — recovery gives that number back — so the fingerprint
matched and a **live** run started; a dry run carries no fingerprint at all.

**Decided.**
- **Work that is tried once is never queued again by a start.** `worker.TRIED_ONCE` names
  `sell_run`, and any task with one attempt counts too. Found on a lease at a start — the stop
  asked for or not — it is filed dead, unacknowledged, so the bell shows it, with the run's own
  sentence: *"The app closed during this run; it is not started again. Start it again from
  Inventory if you still want it."*
- **Everything else keeps D105.** An import closed half-way still gets its attempt back.
- The run's row and its offers are closed by the recoveries that already do it
  (`settlement.recover`, `selling.recover_abandoned_runs`). Nothing is re-sent.

**Rejected.**
- *Give the attempt back and let the fingerprint refuse the run.* The fingerprint is the set
  that was confirmed, and a run closed before its first number went out leaves that set as it
  was. The check that would have to stop it is the one that matches.
- *Queue it again, held, for a person to release.* The queue has no such state, and *Start it
  again from Inventory* is the same click with the preview in front of it: the stock and the
  buyer's prices as they are now, not as they were when the app was closed.

**Cost.** A run closed half-way is not resumed; the operator starts it again, and the preview
shows what is left. The numbers it had not reached are untouched.
**Reconsider if:** closing the app during a run becomes routine and starting again costs more
than the preview it buys. Then a run that is resumed by a person's act — never by a start.

### D151 — The queue starts one run per connected account, and gives each run its account

*2026-11-18, the same audit.*

**The finding.** WORKFLOWS §4 promises several runs at once, one per connected account. The
sell lane capped `sell_run` at the accounts that are free — which already leaves out the ones
mid-run — and then counted the same runs again as in flight. With two accounts and one run
going, *free* was 1 and so was the run in flight, and the second run waited for the first.

**Decided.**
- **A run is counted once.** The cap is the free accounts plus the runs already going
  (`balancer.admit`, given what the lane is carrying).
- **The queue chooses the account.** Counted once, two runs can be claimed in one pass, and
  `run_offers`, left to pick *whichever is free* by itself, picked the same account for both:
  each asked before either had written its row, and the second then failed on the account's
  lock with its confirmation already spent. So a run claimed without an account is given the
  first free one — in `sellers_for`'s order, the default first, which is the one `run_offers`
  would have taken — on its own task, as `seller_phone`, exactly as though the operator had
  named it; and the next claim counts it as taken (`promised_to_runs`).
- **A named account that is taken keeps its run queued** (`runs_waiting_for_their_account`).
  Claimed, the run would be refused (*already selling — run #N*) and, tried once, spent. The
  double count happened to hold it back; this does it on purpose.
- **Unchanged:** with no account able to sell, a run is let through to be refused by name.

**Rejected.**
- *A lock around `run_offers`' choice.* It ends the race between two runs, and only there:
  it cannot keep a run whose named account is taken off the queue, which only the claim can.
- *Count the runs from their rows.* A run claimed has no row until its eligibility read is
  done; counted from rows alone, a second run would be let in on the same account meanwhile.

**Cost.** The account a run left to *whichever is free* will use is fixed when it is claimed,
a moment before the run reads it. Should that account go into a flood-wait cooldown in
between, the run is refused by name rather than moving to another account.
**Reconsider if:** that refusal is ever seen — then the run is told the account it was given
as a preference rather than a name.

**Amended 2026-11-18 — a choice, not a name (the review of the merge of the sell-workflow
fixes, finding 4).** The account was written as a name and outlived the claim it was made
for. A run put back on the queue — its account in use (`SellerBusyError`, the audit's K),
ninety seconds at a time, or Telegram's wait, or a locked vault — was claimed next as a run
*named* to that account: held back while it was taken with another one free
(`runs_waiting_for_their_account`), and refused once it went into a cooldown. Now:
- **The task says the queue chose it** (`balancer.GIVEN_BY_THE_QUEUE` beside `seller_phone`).
- **A put-back takes the choice away** (`balancer.take_back_the_account_it_was_given`, from
  each of `worker._execute`'s waits), and the next claim chooses again from what is free then;
  a choice found still standing at a claim is not kept either.
- **Only the operator's word is waited for**: `runs_waiting_for_their_account` holds back a
  run whose *named* account is taken, never one the queue had chosen.
The cost above is left only for the moment between the claim and the run's own read.

**Noted 2026-11-18 — no more runs than accounts (the review of the merge, finding 8).** The
sell lane's cap could exceed the connected accounts able to sell, so a second run was admitted
for one account, or on a guess. The cap is now never more than the accounts able to sell plus
any still held mid-run (an account that went into a cooldown mid-run still counts for its
run); when that read fails, the lane admits one run at a time until it works again.


### D135 — Two numbers in a row handed over with no receipt stop the run

*2026-11-18. The owner's decision: the audit of that day asked whether a run should stop
after consecutive unconfirmed hand-overs, with the trade-off and a recommendation, and the
owner answered "go with your recommendations and take best decisions".*

**The problem.** A number whose login code went to the buyer, and whose answer settled
nothing, is held for a person (**D98**, `handover.unconfirmed`). Nothing is lost yet, but the
buyer may be signed in to it, and a person has to read the chat. One such number is that
number's story. A buyer that has stopped answering the way its markers read — a reworded
receipt, a bot gone quiet after the code — answers every number the same way, and a run of
three hundred walked all three hundred into it: three hundred held numbers, each one a chat to
read, each one possibly signed in at the buyer. **D98**'s own *Reconsider if* named this
guard.

**The rule.** When two hand-overs in a row end with the code sent and no receipt naming the
number (`handover.unconfirmed`), the run stops: `stop_reason = handovers_unconfirmed`, said as
*"two numbers in a row were handed over with no receipt from the buyer; stopped so no more are
handed over unconfirmed"*. Modelled on the two-refused-sign-outs rule beside it (§5.9).

- **Counted over hand-overs, not offers.** A number whose code never went — a pre-flight
  stop, a refusal before the code, a code that never arrived — says nothing about whether the
  buyer answers hand-overs, so it neither counts nor starts the count again.
- **A hand-over the buyer answered starts it again**: a receipt (even one held for a missing
  price, or one followed by a line naming no number), a sale, its own refusal.
- **Both transports**: a mini-app offer whose code went into the buyer's app and settled
  nothing counts the same way.
- Nothing is signed out, sent or priced by this rule. The two held numbers stay held; the
  numbers behind them stay in stock, unoffered, for the next run.

**Rejected.** *One is enough* — a single slow buyer or one odd number would stop good runs.
*Three* — one more number handed over into the silence, for no information the second did not
already give. *Counting offers rather than hand-overs* — a dead number between two silent
hand-overs would hide the signal.

**Cost:** a run can stop with numbers left that the buyer would have taken, when two
unconfirmed hand-overs were bad luck rather than a changed buyer. They are still in stock,
and the stop says why in words. **Reconsider if:** a buyer is seen to answer late as a matter
of course (minutes, not seconds), so that unconfirmed hand-overs are routine rather than a
signal — then the wait for its receipt is what to lengthen, not this.


### D140 — A number already sold is held back

*The owner, 2026-11-18, from the money audit of the same day: a number buyer A had paid for was
offered to buyer B. Numbered from D140 because another branch was adding decisions at the same
time.*

**The fault.** *Sold before* at import wrote a note and an audit row and nothing else
(`importing._note_prior_handover`, after Batch 8 of 2026-09-06): the number was dialled for
verification and became sellable. The preview (`selling.eligible`) and the pre-flight asked
only about the **same** buyer — one number, one sale, *per buyer* (2026-10-20) — so a number
another buyer had paid for, or was still holding, went out as fresh stock. `todo.md` I3 asked
what a re-imported sold number should be asked; this is the answer.

**Decided.**
- **At import**, a pair whose number has a sale at any buyer that is not refused
  (`rejected_at` empty: paid, waiting or blocked) or an **open receipt** (a buyer acknowledged
  the number on an offer that no refusal, no abort and no sale has closed) is taken in but
  **not dialled**, and is set aside (`quarantined`, no fate) with a dated line naming the buyer
  and when (`ledger.sold_before`). `schedule_scan` leaves it out, on *Scan again* too, and the
  import's report counts it as decided (`sold_before`), not waiting.
- **The preview and the pre-flight** skip a number another buyer has an unrefused sale for,
  with that reason (skip kind `sold_before`). The buyer the sale is with may still complete it
  — the re-open `ledger` exists for — and its own paid sale is `already_sold`, as before.
- **The nightly consistency pass** names an account that is not `sold` while an unrefused
  sale stands for its number (`unsold_with_a_standing_sale`, a money finding). *Amended
  2026-11-18 (the review of the merge, finding 5):* not one set aside with no fate — the
  state the import leaves such a number in, and the one the finding's own advice asks for.
  Counted, every number held back on purpose was named again each night while its sale
  stood. A released row, or one filed under a fate, is still named.
- **A person releases it by hand**, as any set-aside number. While the sale stands no other
  buyer is offered it; if the buyer gave it back, the sale is marked refused (**D142**) and the
  number is free at the next ask — nothing on the row has to be cleared.
- *Amended 2026-12-23:* **not dialled** is the rule for every dial, not the import's alone. It is
  refused where the dial is built (`verification.build_credential`, `BuyersNumberError`), so a
  door nobody has thought of meets it too, and at each door in words. 117 numbers held back at an
  import had been dialled two hours later, by a door that looked at the row alone. The one
  exception is the sign-out that ends the buyer's own sale.
- *Amended 2026-12-23:* **asked of every number that is not for sale**: set aside, never verified,
  held, or locked behind a password (`inventory.who_has_it`). One that is for sale is not asked
  about: a person released it, or a run put it back after the buyer's answer, and a run dials it.
  A waiting period that ends does not put such a number on sale. TG Lab does not open it. A held one
  may be given a new exit, because its sign-out needs one.
- *Amended 2026-12-23:* **a buyer has a number when its own chat says so**, with no run of ours
  behind it: its newest word is that it took the number, waits for it or paid for it, and no sale
  has been marked refused since. It is read from the messages and written nowhere, because
  `handover_ack_at` is what makes an offer owe a sign-out. It holds a number at import; one that
  was in stock already is not moved by it, and is refused at a dial unless it is for sale.
- *Amended 2026-12-23 (**D263**):* one that **is** for sale is found by the app and put to a person,
  who sets it aside or keeps it.

**What does not change.** Nothing already `sold`. Nothing is signed out, sent or priced. The
rule reads the books alone and never `imported_at`, which a re-import over a dead row does not
move (`reconciliation._stock_postdates` leans on it, and is left as it is).

**Rejected.**
- *Dial it to see whether the buyer still has it.* The number is the buyer's, and a dial can
  end the buyer's own session; Batch 8's number ended ours four minutes after we verified it.
- *Hold back only paid sales.* A waiting sale is a buyer holding the number.
- *Hold it back from the buyer the sale is with too.* That buyer's own waiting sale is finished
  by a re-offer to it (a sign-out that failed, offered again), and blocking it would strand the
  sale.
- *An open receipt in the preview as well.* A receipt nothing closed leaves the account `held`
  (**D98**), which the preview already skips; a person's *Release* of it is their word that the
  buyer does not have it, and **D98** lets the number go to anybody after one.

**Cost.** A number recorded against the wrong buyer, or twice, waits for a person.
**Reconsider if** a number is ever meant to go to two buyers, which no buyer here accepts.

### D141 — The listed price is recorded, and a low receipt raises an alert

*The owner, 2026-11-18, from the money audit of the same day.*

**The fault.** TG GET and TG-LioN ask for the login code before they quote anything: the
receipt names the price, any positive figure is accepted, and the account is signed out on it
(**D29**). The price the operator was shown when the number went was stored nowhere —
`sell_runs.expected_revenue_cents` and `routing_reason` have never been written, a hand sale
keeps the list price in `quoted_price_cents` and a run sale keeps the receipt's there. So a
buyer that listed $0.80 and receipted $0.40 was a sale like any other, and nothing said so.

**Decided.**
- **At pre-flight the offer records the listed price** for that buyer and country
  (`offers.listed_price_cents`, migration `e8b2c6f41d07`; `selling.listed_price` — the
  buyer's row for the country, not delisted, the figure the Sell preview's *Worth* is made
  of). On a pre-flight stop too: it is what was listed when the number was put up.
- **When the receipt is under it by the price-drop threshold** (Site Settings,
  `price_drop_alert_percent`, read as a price cut is: a fall of at least that much), a price
  alert with a new code, `receipt_below_list`, is written in the same transaction as the sale
  (`ledger.book`, once per offer, a re-opened pair's included). The receipt's own figure is
  read where it named one, else what is booked.
- **Shown wherever alerts are shown**: `GET /prices/alerts`, the live stream's `price.alert`,
  the bell as its own notice (`receipts_below_list`, which reading acknowledges) and the news
  as one line per receipt. Every code but `price_drop` used to be filed as *unreadable* there.

**What does not change.** No price, rank or route; nothing sent, refused or signed out
differently; the sale is the receipt's figure, as before. A hand sale records the list in its
quote already, and is not read against it.

**Rejected.** *Refuse a low receipt.* By then the login code has gone and the buyer holds the
account; refusing would leave a number with a buyer and no sale. *Write `expected_revenue_cents`
on the run.* It is a total, and a total cannot say which receipt was low.

**Cost.** One integer per offer and one look-up at pre-flight. **Reconsider if** a buyer starts
quoting before the code — then the quote can be read before the hand-over, and refused there.

### D142 — A person can mark a sale refused; stuck sales are on a worklist

*The owner, 2026-11-18, from the money audit of the same day.*

**The fault.** The bell's notice for money past the buyer's window said *"Ask the buyer, or
mark them refused"* (`notifications`, `sales_overdue`), and nothing could: `/sales/{id}` had
*adjust*, *verify* and *unverify*. A sale whose buyer would not pay, or had handed the number
back somewhere this app does not read, stayed waiting for ever — and since **D140** it also
keeps the number from every other buyer. A sale blocked on a live session never counted as
overdue at all, however long past the deadline the buyer gave.

**Decided.**
- **`POST /sales/{id}/refuse`**, with a reason category (`refused` · `unpaid` · `mistaken` ·
  `other`, which needs a note) and a note, writes `rejected_at` through `refusals`' own step
  (`void_sale`, shared with the buyer's refusal), so every figure — Sales, Dashboard, Buyers,
  the bell, a run's booked count, **D140** — reads it as a refusal. Audited
  (`sale.refused_by_hand`). A person's word: a program's key is refused, and a paid sale is
  put back to waiting before it can be refused.
- **Reversible**: `POST /sales/{id}/unrefuse` takes back a person's refusal (`sale.unrefused`);
  *Mark verified* overrules any refusal when the money came (the money audit's finding 1). The
  buyer's own refusal is still not undone on this screen. *Amended 2026-11-18 (the review of
  the merge, finding 2):* overruled **whole**, through the step a buyer's later credit takes
  (`refusals.overrule`). *Mark verified* cleared `rejected_at` alone, so a paid sale's offer
  still read *rejected* at $0 and a number handed back as spam stayed set aside as frozen.
  Now the offer reads *sold* at what the sale is worth and loses the refusal's code, the run is
  counted again, and the number goes to *sold* through the record pass's own door
  (`inventory.mark_sold_on_the_books`) — **where the refusal set it**: frozen by that offer's
  refusal and moved by nothing since. A number a person released or filed elsewhere meanwhile
  stays where they put it.
- **The Sales page** offers it on a waiting, overdue or blocked sale, from the sale's dialog,
  behind a confirmation that asks why — never as a one-click icon on the row.
- **The worklist**: the overdue notice names the action, lists the numbers, and counts a
  blocked sale past its deadline (the Sales page's overdue figure too:
  `overdue_blocked_count`).

**What does not change.** The offer keeps the buyer's last word and the account stays where it
is; nothing is sent or signed out. The buyer's own refusal path (**D62**) is the same function.
*Amended 2026-11-18 (the review of the merge, finding 3):* the Sales page said otherwise — *the
number is free for another buyer*, *the number can go to another buyer*. A sold number stays
sold (`sold` is terminal and only settlement reaches it), and one set aside under **D140** is
no longer kept back for this sale but stays set aside until a person releases it. The dialog's
words now say that (`features/sales/refuseWords.ts`); nothing about `sold` changed.

**Rejected.** *Let `unverify` write a refusal* — it is an undo, and **B18**'s rule stands:
nothing should write a refusal by looking like one. *Clear the sale instead of refusing it* —
a sale is append-only money (**B19**); a refusal keeps the row and its history.

**Reconsider if** a buyer publishes refusals somewhere this app can read; then the record pass
is the source and this is the exception.

### D143 — One check for the Sell preview and the pre-flight

*The owner, 2026-11-18, from the money audit of the same day.*

**The fault.** The preview (`selling.eligible`) asked some of the pre-flight's questions and
not the rest, so it admitted numbers the run's pre-flight then stopped for free: never verified,
verified too long ago, no exit, an exit whose last dial never reached Telegram, the buyer's own
prefix rule for the country, a clear still owed, a buyer with no script, another device a
policy-off installation will not hand over. The dialog's count, its *Worth* and the
confirmation the operator gave all covered numbers the run would not offer, and each became an
aborted offer on the run's console.

**Decided.** One function, `selling.stop_for`, holds every free question in the pre-flight's
order, with a stable `kind`, the sentence, the verdict the pre-flight records and **D57**'s
date. `selling.known_for` reads what it needs about a selection in a handful of queries, so the
preview asks it of a thousand numbers as cheaply as the pre-flight asks it of one. `eligible`
(the preview, the run's confirmed set, a program's request for a person's yes) and `preflight`
(each number as its turn comes) both call it. The preview passes the run's `dry_run`: a
rehearsal is not stopped for a shared account, and is for a rehearsal still open.

**What does not change.** Readiness's rules (only **B6**'s, finding 3); the run's lease, still
taken at the number's turn and the run's alone; any price, rank or message. The run's
pre-flight still asks, for what changed between the click and the number's turn.

**Cost.** A preview reads a few more columns. A stop the operator used to meet on the console
is met in the dialog instead, which is the point.

**Amended 2026-11-18 — two tiers (the review of the merge of the sell-workflow fixes, finding
1).** `eligible` is also what a live run's confirmed set was made of, so the fingerprint the
click hands a queued run came to depend on every question above — among them ones that change
by themselves. A run that waited in the queue for a free connected account, or ninety seconds
behind a price pass holding its account (**D151**, the audit's K), was refused whole —
*"The accounts changed since you confirmed"* — when one of its numbers went stale, met
Telegram's wait or had a wait run out, with the confirmation already spent at the click and
nothing offered. So:
- **The check has two tiers.** The **stable** tier (`selling.STABLE_KINDS`) is what the
  number *is* and what this buyer has had of it — still in inventory, still in stock (not
  sold, held, set aside, in another sale or locked for 2FA), not sold to this buyer and paid,
  not already offered to it: what moves when something is done to the number. The
  **pre-flight** tier is the rest, which comes and goes by itself: the verification's age
  and reach, Telegram's wait, the exit, the clear, a shared device's date, the country's
  capacity, the prefix rule, the 2FA gap, a rehearsal open, and another buyer's sale read
  from a record (**D140**'s own text has the pre-flight ask it again at the turn for that
  reason). The preview still asks both, so its count, *Worth* and names are as above.
- **A live run carries the numbers a person confirmed** on its task, beside their
  fingerprint (`confirmed_phones`; the click's `eligible`, and a program's ask as approved).
  It offers those and only those — a number the preview left out is never offered, however
  it has changed since (`not_confirmed` on the console) — and holds them to the **stable**
  tier at its start (`selling.held_to_what_was_confirmed`): one sold, held, set aside, in
  another sale, paid for or offered meanwhile still refuses the run, in words naming it
  (**B15**, as it always did). The **pre-flight** tier is each number's turn: one that went
  stale or met a wait is skipped then, with its reason.
- **A person's yes to a program's ask** (**D109**) is held to the same stable tier.
- A run queued before the numbers were carried is checked as it was.

*Chosen, and why:* a number **sold meanwhile still refuses** rather than being skipped. Both
keep **B15**'s guarantee — the run offers nothing outside the yes, and the pre-flight skips a
sold number at its turn anyway — but a confirmed number that left stock while the run waited
is the stock changed under the person's word, which is what the fingerprint is for, and it is
rare; the clock-driven changes are not, and those are the turn's.


### D130 — An ordinary stop finishes the account already in front of the buyer; the emergency stop stays immediate

*2026-11-18. The owner's decision, on the read of what the operator sees when selling
(`bugs.md`, 2026-11-18, F4 and E): "go with your recommendations and take best decisions".*

**The finding.** *Stop after this account* was described everywhere as finishing the account
in flight — *"Finishes the account it is on, then stops"*, *"never mid-settlement"*. The server
did something else. A run asks about a stop just before the number goes out and again while it
holds the login code (review **S4**), and it asked the same question for both stops. So an
ordinary stop pressed after the number had gone, before the code had, kept the code back: the
account was not handed over, and the buyer had been shown a number it would answer *already
exists* to the next time (**B6**) — burnt with that buyer, sold to nobody. The F4 words were
corrected to say so first; this is the rule they now describe.

**Decided.**
- **Before the number goes out, either stop keeps it back**, as review S4 made it.
- **Once the number has gone, an ordinary stop lets the account finish** — the code, the
  receipt, the sign-out, exactly as a run nobody stopped — and the run stops after it, before
  the next number. With *Sign out at the end of the batch* on, the batch's sign-out still runs
  for what the buyer received.
- **Only the emergency stop cancels inside an offer.** A login code it finds held is kept back;
  everything else about it is unchanged (`request_stop(emergency=True)`).
- The same rule on both transports: the chat dialogue and the mini-app exchange.

**What does not change.** When a sale is settled, how a buyer's reply is read, any price, and
what the emergency stop does.

**Cost.** An ordinary stop can take as long as one more account takes — a buyer that is slow to
ask for the code, or slow to send its receipt. The emergency stop is there for the moment that
is too long. **Reconsider if:** a buyer starts to take minutes between the number and its
request for the code; then the stop's words should say how long it may still take.

### D131 — A person's *Sign out* opens the account's window; a program's opens nothing

*2026-11-18. From the read of the run, server side (`bugs.md`, 2026-11-18, G). The owner:
"take best decisions".*

**The finding.** Safe mode is on by default, and the one-way door refuses on it first. The
account-scoped window that lets the door through (**D48**) was opened by a hand-sale recorded
with its sign-out and by a run around each account — and by nothing else. So the resume,
`POST /offers/{id}/settle`, behind Inventory's *Sign out*, answered *Sign-out queued* and died
three times on `telegram.safe_mode`. **D71** said it ran through *the same safety window*; it
had none. Two more doors met the same wall: a hand-sale whose sign-out failed relocks the
window, so the worker's retries were refused; and the window lives in memory, so a resume
queued before a restart found none.

**Decided.**
- **A person's resume opens the account's window**, for an offer the door would take
  (`check_sign_out_eligibility`), the way `manual_sales.record` does. The door shuts it the
  moment it is done, as before.
- **The worker opens it again for a sign-out a person asked for.** The task carries
  `by_a_person` — the resume, and a hand-sale recorded with its sign-out — and the handler
  re-opens the window before the door, so a retry after a failed sign-out and a resume that
  outlived a restart go through.
- **No extra typed confirmation for one resume.** The row's confirmation names the number and
  says it cannot be undone; that is the deliberate act. The bulk form keeps *SIGN OUT* typed
  out (**D71**): a list is not read the way one number is.
- **A program's key opens nothing.** It may still queue the resume, as it always could, and
  with safe mode on nothing lets it through: ending our session on a number is a person's
  act, as the hand-sale's own sign-out already is (review §7 item 6).

**What does not change.** Everything the door asks — the run's token over this number, the
buyer's receipt, the price and the window, the archive, the sale written first — and when a
run settles. Safe mode itself stays on.

**Cost.** A window open for up to six minutes on a number a person has asked to sign out,
which is what a hand-sale's has always been. **Reconsider if:** a program needs to finish
sign-outs on its own; that is an approval a person grants, as a live run is (**D109**).

### D132 — A price a run will not route on is not *Worth*

*2026-11-18. The owner's decision F, on the read of what the operator sees when selling
(`bugs.md`, 2026-11-18): "go with your recommendations and take best decisions". This is its
browser half; the Sell dialog's preview, which is to skip what the pre-flight skips, went to
the money side's worktree.*

**The finding.** Inventory's *Worth* column, its footer and the selection's total took every
price the price list held, however old. Readiness — and so the run — refuses a price older than
six hours (`pricing.DEFAULT_MAX_AGE`): the same country reads *blocked, no live price* in the
Ready column and a dollar figure in the Worth column beside it, and the total adds up money a
run will not ask for.

**Decided.**
- **A price older than six hours is left out of the worth** — the column, the footer total and
  the selection total — the same six hours readiness uses, read from the price's own
  `observed_at`, and recomputed each minute the page is open.
- **It is said, not hidden.** A country whose every price is that old reads *stale price* in the
  column, with when it was read; the totals say how many ticked accounts are on a stale price;
  the column's filter has a tier for it.
- A country with one fresh price is worth that price, whatever else it has that went stale.

**What does not change.** Readiness's own rules (another worktree's), what a run routes on, and
any price.

**Cost.** A country whose list is a few hours late reads *stale price* until the next read —
which is what the run would say of it anyway. **Reconsider if:** the six hours change in
`pricing`; the browser's copy is named for it (`worth.ts`, `PRICE_MAX_AGE_MS`).

### D175 — The app fixes an account that does not work yet, on its own; a working account's exit is never changed

*2026-11-18. The owner's decision, his choice in chat: **"Auto-fix stuck accounts"**. It amends
the choice of 2026-10-18 (`c50751c`) for the ladder alone.*

**The question.** Since 2026-10-18 nothing in the app checked accounts or proxies by itself.
Four jobs were off whatever the settings said (`jobs.AUTO_DISABLED_JOBS`): re-checking working
stock every twelve hours (`verify_sweep`), the hourly exit probe (`check_proxies`), the connected
accounts' whoami (`seller_health`) and the unreachable ladder (`unreachable_sweep`, §260,
**D88**). An account whose exit broke stayed broken until a person pressed *Try a fresh exit* or
*Change proxy*; the ladder's one proposal never came; and App settings → Workers went on
offering *Keep asking about accounts Telegram could not be reached for*, on, which did nothing
either way (`bugs.md`, 2026-11-18).

**Decided.** The app fixes an account that does not work yet on its own, in four steps:

1. **No proxy account connected for the account's exit → no dial.** Those accounts are checked
   when it is connected.
2. **A broken exit → at once, a fresh exit from the same provider in the same country,** tested
   with a real Telegram handshake before the account is moved onto it.
3. **Nothing working on that provider in that country → the other connected provider, in the
   same country.**
4. **Still nothing → the ladder:** 1 h, 3 h, 6 h, 12 h, then daily, for fourteen days; then one
   proposal to a person, with the evidence (`services/unreachable.py`, as **D88** designed it).

**A working account's exit is never changed.** `lessons.md` §28 and
`inventory.refuse_dial(new_exit=True)` stay law: an account that proved a sign-in through the
exit it is on keeps it, because a live session moved to a cold new IP is what Telegram revokes
(2026-10-20). Only an account whose exit is in doubt — its last dial never reached Telegram's
answer (**D43**, amended) — is given another. A miss that was Telegram's own wait is not the
exit's and moves nothing (**D103**).

**What stays off.** Re-checking working stock every twelve hours, the hourly exit probe and the
whoami: the owner's choice of 2026-10-18, kept today. They dial stock that works, and every exit,
to learn what a dial of the account itself learns when one is needed; the operator runs them
from the UI. `jobs.AUTO_DISABLED_JOBS` is those three, and a test pins it with every switch on
the settings page turned on, then off.

**Built.**
- **Steps 1 and 2** (step 3 was postponed with the rest that morning; see below), in the
  re-proxy and the proxy services (`services/reproxy.py`, `proxies.py`,
  `verification.py`, `proxy_provider.py`, `importing.py`, `infra/telegram/telethon_gateway.py`),
  in a worktree of their own the same day.
- **Step 4's switch.** `unreachable_sweep` follows *Keep asking about accounts Telegram could not
  be reached for* (`jobs.SWITCHES` → `retry_unreachable_accounts`, on by default), and
  `unreachable.sweep` asks it again when it runs. A start takes a queued pass out of the queue
  only while the switch is off (`jobs.checks_off_now`), so one queued before a restart runs
  after it. Opening the vault makes the ladder due again while it is on. Off leaves a stuck
  account to *Try a fresh exit* and *Change proxy*.

**Postponed, then built the same evening.** The owner asked for the decision to wait that
morning, and for it again in the evening (*"we need apply automatic workflows in inventory
page"*). What was added then:

- **Step 3.** `reproxy._the_other_provider`: when no fresh exit of the account's own provider
  carries Telegram in its country, the other connected provider is asked there — the same
  handshake, exits composed by `provider_exits.compose` — and the first that answers takes the
  account (`account.exit_moved`, marked `automatic`), which is then verified through it. **Not**
  for a stale provider account (`auth_failed`): connecting it again mends every account on it,
  and moving them one by one would spend the other provider's traffic on a setting. Not when
  the other is not connected (step 1), and not for an account the one door for new exits
  refuses (`provider_exits.refuse_move`: sold, offered, working, no country on record). When
  neither carries Telegram there the account keeps its exit, both are named, and no attempt is
  charged.
- **The switch's name.** *Fix stuck accounts automatically*, described as the four steps. The
  key is the one it always had, so a value somebody set is kept.
- **The state on the screen.** The standing brief: an automated behaviour needs an obvious UI
  state. A stuck row carries `retry_at` (`unreachable.next_try_at`, the rules `unreachable.due`
  reads) and Inventory says *unreachable · retry in 2h 5m*; a row nothing retries says so and
  names the two buttons.

*Amended 2026-12-23:* `seller_health` stays off, and a connected account that Telegram has signed
out is filed all the same, by whichever pass asks it who it is (`sellers.open_seller`). The
prices ask every minute. Filing it had been that job's alone, so the account read *connected*
for hours (`bugs.md`, 2026-12-23).

**Not decided here.** The button *Try a fresh exit* runs the same chain, switch on or off: a
person who asks for a fresh exit gets the other provider's when its own has none. The hand
move (*Change proxy → From a proxy account*) still tests its exits with the Bot API probe
(`docs/TODO.md`).

**Rejected.**
- *All four back on.* The owner kept the other three off.
- *The ladder off and the switch left as it was.* A switch that does nothing either way is the
  one thing a settings page must never show; if the ladder were to stay off, the switch would
  have to go.

**Cost.** One `reproxy_and_verify` per stuck account per rung, at most twenty a pass (**D88**),
in the verify lane; the proxy traffic of the fresh exits it tries. **Reconsider if:** Telegram slows verification across the installation (one `api_id` is shared by
the stock, **V5**): the ladder is the first thing to slow down, not the operator's own *Verify
now*.

### D176 — After a receipt, the run listens for the buyer's refusal before the door

*2026-11-18, the owner's rule: only accounts the buyer's bot confirms are logged out; refused,
failed, duplicate, frozen, banned — not.*

The receipt is the confirmation the door opens on (**D29**), and TG GET and BOT - STAR refuse by
editing that receipt seconds later. So the final wait after a receipt is a refusal watch: it
listens in five-second looks, past repeats, until the buyer's word on this number, for at most
**15 seconds** (`selling._REFUSAL_WATCH_SECONDS`). A refusal heard there leaves the account
signed in and filed by its words; one later than that is read back after the sign-out (**D62**)
and voids the sale. The cost is up to ten seconds per account; the live run that set the figure
saw TG GET refuse 2.7 to 4.2 seconds after its receipt. Every answer a buyer gives is a marker:
*rejected due to* anything is a refusal (`classifier.REJECTED_DUE_TO`), and the answers the chats
held that read as nothing are read (migration `f3a9c2d7e1b4`).

### D177 — A price pass on a fallback account asks only the buyers that account knows

*2026-11-18, from a live run: the default account was selling, and the hourly pass asked BOT - STAR
and NewOne through an account that had never talked to either.*

The first price-capable account asks every buyer, as it always has. When it is busy or
unreachable and the pass reads through the next account (**D74**), that pass asks a buyer only if
the account has an **observed route** to it — the buyer's bot in that account's own scanned chats,
the rule the books pass already kept — or if no account has a route to it at all (nothing scanned
yet: knowing nothing is not a reason to stop asking). A buyer it skips is asked through the first
account on the next pass. A mini-app that answers `referral_required` on such a pass is a buyer
not asked, not a failure; through the first account it stays an error, because then nobody reads
that buyer. Why: a fallback that cold-opens chats cannot even address a bot it has never seen, and
it turned each run that overlapped the hour into two warnings and a red Sync runs row.

### D178 — The rail's foot is the person; the screen lock and a tunnel are the desktop app's; API keys is a page

*2026-11-19, the owner, of `center.sabamobela.com`: "in sidebar bottom showing profile, screen
lock, theme toggle, and sidebar toggle button icon. Now in this site we don't need the screen
lock, keep this in the desktop app. So in sidebar bottom keep my profile like you just built in
admin portal. And then `/settings?tab=keys`, separate this page, because of maximum times we
need to use API's to real time connect the desktop app."*

- **The foot of the rail is the person signed in**: their picture or initials, their name and
  their role, and their menu (My account, Login activity, Lock the vault, Sign out), as the
  website's Admin Portal draws it. It reverses the operator's 2026-09-05 wish that the rail not
  name the person; the owner's word is the later one. Folded, the rail shows the picture alone.
  The **fold** moved to the rail's head, beside the brand; the **theme** to the top bar, beside
  the bell.
- **The screen lock (D80) is the desktop app's.** On the copy on a server there is none.
  Nobody chooses a PIN before the app opens there (**D113** is a PC's rule now), no sign-in ends
  on the lock screen (§217 likewise), it is not offered in the menu, the palette, `Ctrl+Shift+L`
  or My account, and the server refuses locking and choosing a PIN in one sentence
  (`deps.pc_only`, as V2b's parts are). A PIN chosen there before this day stays in the database
  and is asked for by nothing. On a PC nothing changes; the lock is in the person's menu, with
  its shortcut.
  **What this gives up, knowingly.** Until now a person with a PIN who came over from the
  website by the hand-off (**D128**) still met the PIN, so a website session left open was not,
  by itself, this app. On a server it now is. What stands in front of the app there is the
  website's own sign-in: its password, its authenticator code, and the switch that lets the
  account in. The owner asked for the lock to go from the site; this is what going means.
- **A tunnel is the desktop app's too.** It gives a PC an address outside its WiFi; the copy on
  a server has one, and the server refuses a tunnel. The network answer there is the site's own
  public address. Until now it was worked out as on a PC, from the container's address on its
  own network, so the page offered an upload link and a push address nobody could reach.
- **API keys is a page of its own** (`/api-keys`, in the System group after Connects), out of
  App settings, because a key is how another program comes in -- the desktop app that is to keep
  in step with `center.sabamobela.com` among them -- and that is reached for daily. `?tab=keys`
  follows it there.

### D179 — What is a Windows PC's own is not on the server's Settings

*2026-11-19, the owner, of `center.sabamobela.com/settings`: "currently showing lots things and
pages, now we need keep only those are we need".*

- **A setting can be a PC's own** (`app_settings.Definition.pc_only`). Two are: *Start with
  Administrator rights*, which `start.bat` reads on Windows, and *Backup folder*, which is there
  so the copies can go to a second disk. On the copy on a server neither is listed, neither can
  be changed by a request that names it (404, in one sentence), and each is its default whatever
  a row in the table says.
- **Why the backup folder, which a server does have.** The container writes to its one volume
  and to nothing else (`deploy/docker-compose.yml`, `read_only`). The only other folder that
  passes the page's *can it be written* check there is `/tmp`, which is memory: a backup set
  written there is gone at the next start, and the page would have called it saved. Where a
  server's backups go is the deploy's to say. A copy *off* the server is still owed (`todo.md`,
  V7), and no setting on this page could give it.
- **Everything else stays**, because it acts on a server as it does on a PC: the safety guard,
  the selling rules, the lanes, the prices, the sign-in lockout (on a server it counts per
  address), the session's length, when backups are taken and how many are kept.
- **The words.** The vault step, My account and the backup's confirmation said *this PC* to a
  person at a website. There they say *this site* (`onAServer.thisPlace`), which closes
  `docs/TODO.md`'s AF3.
- **Not decided here.** The owner's sentence may be about *pages* as well. No page was taken off
  the hosted copy on a guess: Account Lab was already a PC's (V2b), API keys became a page of
  its own that day (D178), and the rest are the work itself. Which of them the site should not
  have is the owner's to name.

### D180 — The installer is built on a PC by one command and proves itself first; the window keeps its port and opens what the app asks it to

*2026-11-19, the owner: "we need to prepare this project to deploy and build the exe for desktop
app". GitHub Actions, until then the only written way to an installer, had not started a job on
the account since 2026-11-18 (billing).*

- **`python scripts/build_installer.py`** does on a Windows PC what the workflow does, in the
  same order: the interface, PyInstaller, Electron and NSIS. It finds a Python from 3.12 to 3.14
  by itself and installs into `.tools/installer-venv`, never into that Python. The workflow is
  left as it was -- it could not be run to prove a change to it -- and
  `tests/test_the_installer_is_built_the_same_way_twice.py` holds the two lists together.
- **The bundle is started before it is wrapped.** The script runs `dist/tgsell-backend` as the
  desktop window does, in a data folder of its own that is thrown away, and asks it
  `/api/v1/health`. PyInstaller ends well on a bundle that cannot import half the app; until now
  the first to find that out was whoever installed it.
- **The installed app has Saba Center's icon** (`desktop/build/icon.ico`,
  `scripts/make_desktop_icon.py`): the four squares on a light tile, each size drawn on whole
  pixels. It had none, so Windows drew Electron's.
- **The window asks for the same port at every start** (`desktop/port.cjs`). The interface keeps
  a person's choices in the browser's storage, which is filed under the page's address, port
  included. A new free port at every start was a new address at every start. The port that was
  free the first time is written beside the data folder and asked for again; only when
  something else holds it is another found, and remembered in its place.
- **A page may open the app's own pages in a window, and other sites in the person's own
  browser** (http and https only). Every window was refused before, which kept other sites out
  and also made *API reference* do nothing in the installed app. No window may be taken
  anywhere but the app's own address; the guard is set for every page as it is made.
- **Not signed.** Windows SmartScreen says it does not recognise the publisher. A code-signing
  certificate is the owner's to buy; `docs/DESKTOP_BUILD.md` says where it then goes.

*2026-11-25 — the workflow, too* (install review, installer A3 and A14, startup A4). "The same
order" was true of the script alone, and the test held PyInstaller's arguments, the rule for a
version and the installer's name, not the steps. The workflow left as it was is the build that
published 0.2.1: it never started its bundle and ran none of the window's tests. It runs both
now, the start through the script's own `--prove-only`, and the test holds them (**D242**).

### D181 — One identity for people and programs: the website

*2026-11-20, the owner: "take decisions, make plan … then start coding and built as the planned",
of a platform where clients sign up on sabamobela.com, download a desktop app and connect it to
center.sabamobela.com. The whole design: `docs/superpowers/specs/2026-11-20-saba-platform-design.md`.*

- **Who someone is, is the website's alone.** Passwords, authenticators, roles, licences and the
  list of installations live on `sabamobela.com`. The hub and both desktop apps keep no
  password and no second list of people; they trust what the website signs.
- **Why.** Two lists of people already went wrong once: on the hosted copy the first person to
  sign in became its owner, and that was the Admin member, not the owner (found 2026-11-20).
  Roles that come from one place cannot disagree.

### D182 — The hub is a new service; Telegram work stays on the desktops

- **`app/hub/`**, its own process, its own PostgreSQL, many clients from its first table. It
  shares code with `app/server/` (the account model, the importer's checks, the delivery guard)
  through a common package, not by running the desktop app on a server.
- **The hosted copy of the desktop app leaves `center.sabamobela.com`** once the hub's
  dashboard does what the team uses it for. Until then it keeps running as it is.
- **Why.** The hosted copy was built as one installation: SQLite with one writer, sessions in
  memory, a vault that locks when the last person signs out (`services/auth.py:297-304`), files
  readable on disk, one owner. Each is right for a PC and wrong for a hub that serves many
  desktops and many clients around the clock. The owner: *"user don't run whole saba center
  app in this site"*.

### D183 — Three names for three audiences

- `sabamobela.com` — people: the website, the client portal, sign-in.
- `hub.sabamobela.com` — programs: the hub's API and WebSocket. Public, because desktops connect
  from anywhere, and refusing everything but a token bound to an installation.
- `center.sabamobela.com` — staff: the hub's dashboard, behind a zero-trust gate (Cloudflare
  Access or a VPN) in front of the sign-in. Invisible to everyone else.

### D184 — Program tokens are signed with Ed25519 and checked by the hub itself

- The website signs access tokens for programs with **Ed25519** and publishes the public keys
  (**JWKS**, with key ids, two keys during a rotation). The hub checks a token with no call to
  the website and holds no secret of the website's.
- Today's tokens are HS256 with a key derived from the website's `SECRET_KEY`: only the website
  can check them, so a hub would ask `/me` on every request (60 a minute per session). The
  website keeps accepting its own HS256 tokens for one release while Ed25519 takes over.
- The claims the hub reads: `iss`, `aud`, `sub`, `sid`, `did` (installation), `knd` (`client` or
  `team`), `ten` (tenant), `scope` (space-separated, RFC 9068), `cnf.jkt`, `iat`, `exp`, `jti`.

### D185 — A desktop signs in through the person's own browser

- *Sign in* opens the browser at `sabamobela.com` (RFC 8252: PKCE, a one-time code handed back to
  the app on `127.0.0.1`). The app never sees a password or an authenticator code.
- **Why.** The person types their password only on the real address, which is what defeats
  phishing; passkeys become possible; there is one sign-in page to defend instead of one per
  program. Today the desktop app takes the email, password and code into its own form and
  sends them on.

### D186 — Every installation has its own key; every token is bound to it

- On first start the app makes a key pair; Windows keeps the private half (DPAPI, through
  Electron's `safeStorage`; a TPM-held key later). The website records the public half with the
  installation. Every token carries the key's thumbprint (`cnf.jkt`), and every request carries a
  proof signed by the key (**DPoP**, RFC 9449).
- **This is the owner's "dedicated API key" for each desktop**, done so that it cannot be copied:
  a stolen token is useless on another machine, and one installation is revoked without
  touching the others. Plain API keys stay for programs that are not desktops (integrations,
  agents), scoped and expiring.

### D187 — Two desktop apps from one codebase

- **Saba MoBeLa Desktop**, for clients: sign in, choose account files, check them, seal them, send
  them, see what became of each. **Saba Center**, for the team. Shared: sign-in, the
  installation's key, the connection, the outbox, the uploader, the local encrypted store.
- **Team code is never in the clients' build** — left out, not hidden. A switch inside a
  program the client holds is not a lock.
- The hub enforces it as well: a client's token carries only `hub:intake` scopes; the team app
  needs `tg_sell:access` and an authenticator, as the gateway already requires.

### D188 — Every hub row belongs to a tenant, and PostgreSQL holds the line too

- Each client is a tenant. Every table with a client's data has `tenant_id`, and **row-level
  security** is on for it: the code's own check is the first lock, the database the second.
- Every time a member of staff opens anything of a client's, it is an event in the log.

### D189 — Account files are sealed before they leave the PC and kept encrypted file by file

- The clients' app seals each file to the hub's **intake key** (fetched from the hub, signed by a
  key built into the app). Uploads are chunked and resume after a dropped line.
- A **sandboxed worker** (its own container: no network, read-only, limited memory and time) is
  the only holder of the intake private key. It opens and checks each file with the importer's
  rules, takes the country from the number, finds duplicates across all clients by a keyed
  fingerprint, and stores the file **encrypted with its own key**, which is wrapped by a master
  key kept in a key service, not in the database.
- A team desktop gets the file **and its key re-wrapped to that installation's public key**: the
  hub never sends a readable file, and only the one assigned installation can open it.
- Today's `.session` files are plaintext on disk (`infra/secrets.py:28-30`); on the hub no file
  is ever readable at rest.

### D190 — One holder per account

- An account is worked by one installation at a time: a **lease** with an expiry, renewed by
  heartbeat, and a **fencing number** that grows with every lease. A second lease is refused. A
  result that carries an old fencing number is not applied; it goes to review.
- A lease that runs out because a PC went silent puts the account into *review*, not back in the
  pool: its session may have been used.
- **Why.** Telegram ends a session that is used from two places (`infra/telegram/gateway.py`).
  Today one database's leases prevent that; with a hub and many desktops, the hub must.

### D191 — One WebSocket per desktop, and an outbox that loses nothing

- Each running app holds one outbound WebSocket to `hub.sabamobela.com` (no port is opened on
  any PC): commands come down (`lease.granted`, `device.revoked`, `config.changed`, …), events
  go up. Every message is one envelope with an id, a type and a version.
- Everything that matters is first written to a local **outbox** with the installation's next
  sequence number; the hub keeps `(installation, sequence)` once and acknowledges the highest it
  holds; the app resends the rest after a reconnect. Commands carry ids and are applied once.

### D192 — One central event log, tamper-evident

- Every event of the platform — deliveries, assignments, leases, sales, sign-ins seen by the
  hub, staff actions, errors — goes into one **append-only** table, partitioned by month, each
  row holding the hash of the one before. The day's last hash is copied off the server, so a
  rewritten history shows.
- Metrics, traces and debug logs are another matter and go to a monitoring stack
  (OpenTelemetry), not into the log.

### D193 — Stage 1 is PostgreSQL alone

- Queues with `SELECT … FOR UPDATE SKIP LOCKED` (as the task table already does here), fan-out
  between processes with `LISTEN/NOTIFY`. Redis, more servers and object storage are added when
  measurements ask for them (spec section 9), not before.
- **Why.** Every service added is one more to secure, back up and watch.

### D194 — MCP on top of the hub's API

- A separate Streamable-HTTP MCP server, an OAuth resource server with the website as the
  authorisation server and tokens bound to its own audience. Every tool calls the hub's own
  service functions with the caller's permissions. Read-only tools first; any tool that changes
  something comes later, behind its own scope, a person's confirmation and an audit line. No
  tool returns a file, a key or a secret.
- The local stdio server (`app/mcp`, D110) stays, for an agent on the same PC.

### D195 — A security baseline before the first outside client

- The list is the spec's section 8.2: Cloudflare in front and the origin locked to it; the staff
  dashboard behind a zero-trust gate; SSH off the public internet; timed restarts for security
  updates; auditd; memory and process limits; the hub on networks of its own; secrets out of
  `.env`; off-site, encrypted, immutable backups with a monthly restore; signed installers and
  updates; CI scans; a penetration test.
- **Why now.** Read on the server on 2026-11-20: 1,297 SSH attempts in a day, the origin's address
  in public DNS with nothing in front, every backup on the same disk, a kernel restart pending.

### D196 — Not built: creating Telegram accounts automatically

- The owner's brief has the desktop app create accounts in bulk. Making Telegram accounts by
  automation goes against Telegram's terms and is how most spam and scam accounts are made;
  Claude does not design or build it. Everything else in the design works for account files
  that arrive however the owner sources them.

### D197 — On the server, connecting Telegram is optional: the guided setup holds nothing shut there

*2026-11-20, the owner, of `center.sabamobela.com/profile`: "here for center.sabamobela.com don't
need mendatory this workflow connect telegram, remove this for center.sabamobela.com - keep
optional".*

- **The guided setup (A4, `setupGate.ts`) stops at the server's door.** On the desktop app,
  until a Telegram account and the proxy account are connected, the app is the setup page — the
  operator's words of 2026-11-12, unchanged. On the copy on a server, `setupState(…, onAServer)`
  reports both connections as they are and is *done* regardless, so no page is redirected and no
  rail item is drawn shut.
- **Both connections stay offered**: on the Dashboard's checklist and on Connects, to be made if
  wanted.
- **Why.** Telegram work runs on the desktops (D182): a server holding the whole app shut until
  a Telegram account is signed in there contradicts the design it now serves. It showed the same
  night: the owner, made an owner on the hosted copy, disconnected and deleted its one seller
  account at 20:46 UTC, and from then on every page sent him to *Connect Telegram*.

### D198 — A delivery of up to 250,000 account files arrives in pieces, and the page is rebuilt for it

*2026-11-20, the owner, of `center.sabamobela.com/upload`: "also update this page UI and also find
is there any bugs or gaps … user upload at time 1- 100000 acounts files, so that url capbable to
imports and also it will be must be too much faster".*

- **What stood in the way.** A delivery was one request: a form of every selected file, which
  Starlette refuses past **1,000 files** (`max_files`), read whole into memory, zipped again there,
  and capped at 256 MB — a few thousand accounts, lost whole when a line dropped. The page had no
  folder picker, kept the key in the browser without asking, and told a partner abroad to be "on
  the same WiFi network".
- **A delivery is opened, filled in pieces, and finished** (`services/delivery_uploads.py`,
  `POST/GET/DELETE /imports/uploads[/{id}]`, `POST …/files`, `PUT …/zip?offset=`, `POST …/finish`):
  a folder's files a few hundred per request, each written to disk as it arrives under its own
  path (the same path again is the same file, so a retried batch counts once); or one ZIP in
  chunks at stated offsets, a wrong offset refused with how far the server got (`409`,
  `errors[0].received`), so a dropped line resumes. Finished, it is an ordinary incoming delivery
  that waits on the Imports page for a person to accept it.
- **Bound to the key that opened it** (its prefix — names are not unique): to any other key it
  does not exist (`404`). Every piece route is a delivery route (`deps.is_remote_route`, used by
  both the door and the key check) and nothing else under the id is; the size guard refuses an
  oversized piece before its body is read (`delivery_guard.ceiling_for`).
- **Limits** per delivery: 250,000 account files, 8 GB, a session file 16 MB and a sidecar 1 MB,
  64 MB and 500 files a request, five open per key, 2 GB of disk always left free, abandoned after
  a day. A ZIP that arrived in pieces is checked with the large limits *and* per member — no
  member larger than an account file or compressed more than a thousandfold — and the manifest
  remembers it (`large`), so accepting it later does not apply the small ones.
- **A folder stays files** (`layout: files`): nothing is zipped again; accepting links them into
  the import's working folder with hard links, and the delivery keeps its own, so an import that
  does not finish can be accepted again.
- **The page** (`/upload`): a folder picker and folders dropped whole, a count of accounts before
  anything is sent, batches of 500 files four at a time, ZIP chunks of 16 MB, retries with
  back-off that honour `Retry-After` (now sent with every 429), speed and time left, pause and
  cancel, a warning before the tab is closed mid-delivery; the key kept only when *Remember* is
  ticked, and the old page's unasked copy removed.
- **Measured** on the server (Linux, 2 CPUs, in-process client): 100,000 files (50,000 accounts,
  1.37 GB) received in 64 s, finished in 19 s, accepted in 45 s. A key's 120 requests a minute
  allow 60,000 files a minute, which is about what the server takes; the partner's line is
  what sets the pace.
- **Not yet:** the importer's own work on 100,000 accounts after acceptance (measured next), and
  whether verification and chat scans should run by themselves for a delivery that large.

### D199 — The hub's database: pg8000, and row-level security keyed by a transaction's own setting

*2026-11-20, building H-10 (D182, D188, D193), on the owner's word to build the platform as
planned.*

- **pg8000, the website's driver.** The hub's PostgreSQL is reached through `pg8000==1.31.6`,
  pure Python, the version the website uses (its owner decision of 2026-10-07): nothing compiled
  on a PC, in CI or in the image, and one driver's behaviour to know across the platform.
- **Its own migrations.** `alembic -n hub upgrade head` (`alembic.ini`'s `[hub]` section,
  `app/hub/migrations`, revisions `h001` onwards, metadata `app/hub/models.py`). Nothing in it
  touches the desktop app's SQLite.
- **The tenant is said per transaction, never per connection.** `as_tenant` and `as_staff`
  (`app/hub/db.py`) set `saba.tenant_id` / `saba.staff` with `set_config(…, true)`, which ends
  with the transaction, so a pooled connection cannot carry one request's client into the next
  one's. The tenant id is parsed as a UUID before it reaches the database.
- **Two policies, written once.** `saba_current_tenant()` and `saba_is_staff()` (h001) are what
  every client table's policies read: a tenant's transaction sees and writes only rows with its
  `tenant_id`; a staff transaction sees every row; one that says neither sees none. Row-level
  security is **forced** on each such table, so the owner is held to it too.
- **The hub's role is neither a superuser nor `BYPASSRLS`**, and owns nothing it is limited by:
  either would switch the second lock off without a sound. The deployment creates it and grants
  its rights (H-15); migrations grant nothing. The tests prove the policies as such a role
  (`SET LOCAL ROLE`), because the local cluster's role is a superuser and a test run as it would
  pass whatever the policies said — the mutation that drops the role switch fails five tests.
- **The proof ids every process shares** (`proof_ids`, H-11's follow-up): an id is taken once,
  in one statement that also frees one whose time is up; the rest are swept at most once a
  minute. With `SABA_HUB_DATABASE_URL` set the hub uses it; without, one process's memory.

### D200 — A team program's rows belong to no tenant, and a team transaction sees only those

*2026-11-20, building H-12 (D188, D199).*

- **Installations are recorded as their caller** (`app/hub/installations.py`): a client's as its
  tenant (`as_tenant`, and its tenant row on the first contact), the team's as the team
  (`as_team`), so row-level security holds the hub's own bookkeeping to the caller's rows like
  everything else.
- **A third context, `saba.team`** (`saba_is_team()`, h002): a team transaction sees and writes
  the rows whose `tenant_id` is null -- the team's own -- and never a client's. Without it the
  team's bookkeeping would need either a tenant it does not have or the staff's reach over every
  client, which is for the dashboard's recorded reads alone.
- **An installation id that exists but cannot be seen is somebody else's**, and refused; so is a
  token that names a recorded installation with another key or kind, and a revoked one (for
  good). `last_seen_at` is written at most once a minute, or when the address or version
  changes; the version is what the program says in `Saba-Client-Version`, shown, never trusted.

### D201 — The event log: one hash chain over JSONB's own text, kept once per receipt, and append-only by trigger

*2026-11-20, building H-13 (D191, D192).*

- **Kept once, by a receipt.** `(installation, sequence)` is unique in `event_receipts`, not in the
  log: a unique key on the partitioned log would have to include the month, and an event resent
  across a month's end would then be kept twice. The answer to a batch is the highest sequence
  held with nothing missing before it (`device_cursors`); an early event is kept and counted in
  once the gap fills.
- **One chain, its head one locked row.** `event_chain_head` sits outside row-level security, so a
  client's append extends the one chain without reading anybody else's entries; every append
  holds it for its transaction, which orders appends — enough at stage 1 (D193).
- **What is hashed is what is read back.** A link is the SHA-256 of the previous hash, the entry's
  fields as canonical JSON (times in UTC, the tenant as a UUID), a newline, and `data::text` —
  computed by the database in the very INSERT — because JSONB normalises what it keeps, and a hash
  of the request's own JSON could disagree with any later reading. `verify_chain` recomputes from
  the stored rows and names the first link that fails, or 0 when the head is not the chain's end.
- **Append-only for everyone**: a trigger refuses UPDATE, DELETE and TRUNCATE whoever asks, the
  owner included; the hub's role is granted SELECT and INSERT on the log and nothing more.
  Retention (two years, the spec's section 8.2) is an operator dropping a whole old partition.
- **Partitioned by month**: one partition per month from 2026-11 to 2028-12 made by h003, a
  default partition so no append ever fails, and `saba_event_partition(month)` for an operator or
  a maintenance job to make the next ones before 2028 ends (a task for H-40).
- **`POST /hub/v1/events` needs the `hub:events` scope** (403 `insufficient_scope` without it): a
  client's token carries the intake scopes only (D187). The website's bound tokens say `center`
  today; giving the team's `hub:events` is the website's next step for the team app to post.

### D202 — The website's revocations: a batch signed with its published key, kept by id, refused at the door

*2026-11-20, building the hub's half of the website's HB-15 (D184, D186, the spec's section 6.7).*

- **Signed, not secret.** The website sends what it revoked as one compact JWS signed with the
  Ed25519 key it signs program tokens with (`typ` `revocations+jwt`, `iss` the website, `aud` the
  hub, `exp` five minutes, and `items`: `{"seq", "kind": "session"|"installation", "id", "at"}`).
  `POST /hub/v1/revocations` checks it with the key set the hub already holds (D184): no program's
  token and no shared secret — only the website can make one, and an access token cannot pass for
  one (its `typ` is `at+jwt`, and it carries no `items`). A batch with one wrong item, or more than
  500, is refused whole (401). One sent twice changes nothing: a revocation is only ever applied,
  never undone, so neither its `jti` nor any order is kept.
- **Kept by id, refused at the door.** `revocations` (h004) keeps each revoked session (`sid`) and
  installation (`did`). `require_installation` refuses a token naming either before anything of
  it is recorded — even an installation the hub has never met, whose token could still be live for
  minutes. A revoked installation the hub knows is marked revoked as well
  (`revoked_on_the_website`), so H-12's own check refuses it too. A session's row goes a day after
  it arrived (no token outlives its session by that much); an installation's stays.
- **As staff, without a person.** A batch's installations may be any client's or the team's, so
  `apply_revocations` writes as staff (`as_staff`): an instruction the website signed, about ids —
  not a read of a client's data, so nothing is recorded as a staff read (D188). `revocations` holds
  ids and times only, so it has no row-level security; the hub's role is granted SELECT, INSERT
  and DELETE on it.
- **The website's half** (its m025): triggers write every revocation of a key-bound session and of
  an installation in the transaction that revokes, so no way of revoking can forget the hub; the
  API sends what the hub has not taken every 5 s, 500 a batch at most — `MAX_ITEMS` here, and the
  two move together — and marks a row delivered only on the hub's `200`. The hub hears within
  seconds, and nothing is lost while it is down. Its address is the website's `HUB_URL`
  (`http://hub:8770` on the server, H-15): what travels is signed, so the channel need not be
  trusted.
- **Not yet:** closing a revoked installation's socket (H-14), ending its leases (H-30), and the kill
  switch per client and for everything (H-33).

### D203 — The hub on the server: its own image and PostgreSQL, provisioned by the deploy, private until its name exists

*2026-11-20, building H-15's first part (D182, D193, D199), at the owner's word (*"doyourself"*,
after *"i give you full permisson"*).*

- **Its own image** (`deploy/hub.Dockerfile`): `requirements.txt`, `alembic.ini` and `app/hub`,
  nothing of `app/server`; the desktop app's image carries nothing of the hub's. Run as `hub`
  (uid 10002), read-only, every capability dropped, no port published.
- **Its own PostgreSQL** (`hub-postgres`, PostgreSQL 18, its own volume) on `hub-db`, an
  `internal` network that only the hub and its one-shot share: no way out, and none in.
- **Two roles.** The database's owner (`saba_hub_owner`, the image's superuser) is used once per
  deploy, by `hub-migrate` -- `python -m app.hub.provision`: the migrations to head, then
  `saba_hub_app` made or set right (login; not superuser, not `BYPASSRLS`, no databases, no roles,
  no inheritance; its password given again every time, so a rotation is a changed `deploy/.env`
  and a deploy), then all its rights taken away and `app/hub/grants.py` given back, exactly. The
  hub only ever connects as `saba_hub_app`. The tests make their role with the same code, so what
  is proven is what is deployed; a test holds the grant list to the hub's tables.
- **The passwords** (`HUB_DB_OWNER_PASSWORD`, `HUB_DB_APP_PASSWORD`, 64 hex characters each) are
  made by `deploy/deploy.sh` once, in `deploy/.env` beside the pepper, and never printed.
- **Reached privately.** The hub is on the website's `edge` network as `hub`: the website's API
  sends revocations to `http://hub:8770` (its `HUB_URL`), which is safe in the clear because what
  travels is signed (D202). It fetches the website's keys at the website's public name, mapped
  inside the server to Caddy, so the certificate it checks is the real one (as the app does).
- **Every deploy proves it:** the hub healthy, `http://hub:8770/hub/v1/health` answering from beside
  the website's API, and the website's key set fetched from inside the hub -- or the deploy fails.
  CI's release gate first builds the image and brings the same Compose services up: healthy, run
  as `hub`, reachable as `hub`, a batch nobody signed refused, the role neither superuser nor
  `BYPASSRLS`.
- **Not yet public.** `hub.sabamobela.com` has no DNS record, and Caddy would only fail to get a
  certificate for it, so it routes nothing there; desktops need it (H-14's WebSocket, the intake),
  the website does not. Adding the record is the owner's; then one Caddy block in the website's
  `infrastructure/contabo/Caddyfile` (`reverse_proxy hub:8770`). Off-site backups of the hub's
  database come with H-03's, of everything.

### D204 — The dial shows the registrator's own device and language on every PC, and a thin sidecar borrows the delivery's credentials rather than being shelved

*2026-11-22, on `D:\Saba`, at the owner's word after a walk through both import workflows: three
changes the operator asked for on 2026-11-18 were built that day in the worker copy at
`C:\SbPro\TG-sell` (the same product, not under git) and never committed on any branch
(`git log --all -S`). They are brought into git here, each file made equal to that copy's, with the
tests that prove them. The marks they write keep the old `tgsell` name (`api_completed_by_tgsell`,
`device_assigned_by_tgsell`) so a pair already stamped on a worker PC still reads the same.*

- **The same device on every PC** (`stable_device`, `Importer._fill_device`). A `.session` whose
  sidecar names no `device` was dialled as Telethon's default `Desktop · Windows · 1.0` under the
  official Android `api_id` — a Windows desktop on an app version that does not exist, a shape no
  real client has. It is now given one of the registrator's own phones, chosen by `SHA-256(phone)`
  into `STABLE_DEVICES` (twelve real models read off the operator's own inventory) plus a constant
  `STABLE_APP`: the same number gets the same phone on any PC, any delivery, any day — not a
  neighbour's, which is the same only while two PCs import the same folder — and it is written into
  the stored sidecar so it travels with the pair. Android `api_id` (4, 6) only; any other id is
  left as it is. **Append only** to `STABLE_DEVICES`: the pick is an index, so reordering it would
  hand a number already placed on one PC a different phone on another.
- **The language pack is actually sent** (`_replay_lang_pack`, `_REFUSED_LANG_PACKS`). `lang_pack`
  is a fingerprint key so a re-dial "does not look like a different machine", but Telethon builds
  `initConnection` with `lang_pack=''` whatever it is handed. The gateway now writes the file's own
  pack onto the init request, sent as written on every dial. A pack Telegram refuses
  (`CONNECTION_LANG_PACK_INVALID`) costs one connect: the client is closed, it reconnects with no
  pack exactly as every dial did before, and does not offer that pack again until the app restarts.
- **A thin sidecar borrows the delivery's credentials** (`_write_completed_sidecar`,
  `_note_completed_sidecar`). A sidecar the registrator wrote without `api_id`/`api_hash` could
  never be dialled and was quarantined as a broken pair. Where the rest of the delivery agrees on a
  pair, those two fields are borrowed — both together, because a hash means nothing without the id
  it was issued for — every other field (its exit, its country, its cloud password) is kept, and
  the ordinary path runs so Telegram decides; it is the same reading a lone session with no sidecar
  already gets, and a better one, because only the credentials are borrowed. With nothing in the
  delivery to learn from, the pair is still quarantined. A number so admitted clears any earlier
  `BAD_SIDECAR` shelf for it, so the Quarantine page stops saying *the account could never be
  dialled* about one that now is.
- **Why the port, and only this way.** The running worker copy carried import behaviour the git
  source — and so the deployed server, which builds from git — did not; its own newer work
  (deliveries in pieces, D198) was already in git, so this is the reverse direction. Only the three
  changed files move (`services/importing.py`, `infra/telegram/telethon_gateway.py`, and the two
  tests); `account_files.py` was already identical. Nothing of the git repo's own later work is
  touched, and the two tests that came with the changes are what hold them
  (`test_a_thin_sidecar_borrows_the_deliverys_api_credentials`,
  `test_every_pc_dials_an_account_as_the_same_device`).

### D205 — Read-only real-time Prices Check API (`prices.read`) and workflow fixes across `/imports`, `/api-keys`, `/api/docs`, and `/upload`

*2026-11-22, on `D:\Saba`, at the owner's word: "review this https://center.sabamobela.com/imports,
https://center.sabamobela.com/api-keys, https://center.sabamobela.com/api/docs,
https://center.sabamobela.com/upload, also verify all url workflows, and try to find gaps, bugs,
errors, you wil get bugs, problem, also we need to fix them and i need realtime prices check api,
read only".*

- **The gap on the server copy.** On `center.sabamobela.com` (`via_proxy=True`, D125), `is_local`
  is always false, so `deps.require_operator` refused every API key on every route outside the
  account delivery routes (`REMOTE_ROUTES`). Meanwhile `/api-keys` promised *"For another program or
  a partner: imports, prices, the live feed"*, leaving no way for a remote partner or price-checking
  program to read live buyer prices with an API key.
- **One explicit scope (`prices.read`), and three strictly read-only endpoints.**
  - Added grantable permission `prices.read` (*Read live prices*), included in `OWNER`, `ADMIN`, and
    `MEMBER` roles for signed-in people, and selectable on `/api-keys` (with a one-click *Prices
    preset*). Keeping it a distinct scope from `imports.run` ensures an external account supplier
    holding an `imports.run`-only key cannot scrape live buyer prices (`403`), and a price-monitoring
    program holding a `prices.read`-only key cannot upload accounts (`403`), trigger Telegram price
    syncs (`401` remotely, `403` locally), or touch inventory/state (`401`).
  - `GET /api/v1/prices/realtime` (`RealtimePricesOut`, `Cache-Control: no-store`): returns live
    per-country best price and winning buyer (`routing.best_buyer`), all buyer quotes (`price_cents`,
    `price_usd`, `capacity`, `available`, `closed_by`, `qty_wanted`, `source`, `observed_at`,
    `age_seconds`, `stale`, `delisted_at`), and per-buyer feed health (`listed_countries`,
    `last_observed_at`, `age_seconds`, `stale`). Supports `?country=us,de`, `?buyer=tglion`,
    `?only_open=true`, `?max_age_hours=6`, and `?include_delisted=false`. Queries only `Buyer`,
    `BuyerCountryPrice`, and `CountryCapacity` — zero stock, account, phone, session, or balance
    fields ever leave the endpoint.
  - `GET /api/v1/prices/realtime/{country}` (`RealtimeSingleCountryOut`): single two-letter ISO
    country lookup (answers unpriced countries with `best_buyer: null, quotes: []` and rejects
    malformed ISO codes with `409`).
  - `GET /api/v1/prices/realtime/stream` (`text/event-stream`): read-only Server-Sent Events stream
    emitting `hello`, an optional initial `snapshot`, live `price.updated` frames, and public market
    `price.alert` frames (`price_drop`, `delisted`, `short_list` only — never `receipt_below_list`,
    which contains masked phones and offer IDs). Re-checks `still_signed_in` on every tick so
    revoking a key closes its stream immediately.
- **Workflow bugs found and fixed across the four `center.sabamobela.com` pages.**
  - `/imports` (`ImportWizard.tsx`, `useImportRun.ts`, `IncomingDeliveriesCard.tsx`,
    `ImportHistory.tsx`, `dropFiles.ts`, `api/client.ts`):
    1. Folder drag-and-drop onto *"Drop a ZIP or account folder here"* read `dataTransfer.files`
       flatly and silently dropped directory entries. Added recursive `webkitGetAsEntry()` traversal
       (`readDroppedEntries`) preserving relative subfolder paths, plus an explicit error when a
       drop or selection contains no `.zip`, `.session`, or `.json` files.
    2. Browser uploads on `/imports` previously sent everything in one `POST /imports/upload` (capped
       at 32 MB and 1,000 files, and stripping `webkitRelativePath`). Wired single-ZIP and folder/file
       uploads on `/imports` through the D198 piece-by-piece endpoints (`POST /imports/uploads`,
       chunked `PUT /zip` with 409 resume, batched `POST /files` preserving subfolder paths, and
       `POST /finish`) with live byte/file progress.
    3. Fixed `IncomingDeliveriesCard` duplicate number rendering (`"5 account 5 pairs"` →
       `"5 account pairs (10 files)"`), replaced dead axios-style `err?.response?.data?.detail`
       with `problemOf(err)?.detail`, and disabled server-local `/imports/folders` polling when
       `onAServer` is true.
  - `/upload` (`upload_portal.py`, `delivery_guard.py`):
    1. `DeliveryGuard` now passes `via_proxy=bool(scope.get(VIA_PROXY))` to `is_local_request` and
       formats small-body 413 refusals (64 KB JSON endpoints) in KB instead of `"1 MB"`.
    2. `/upload` now scrubs legacy `?key=` query strings from the address bar via
       `history.replaceState` (alongside `#key=`), removes aborted XHRs from `state.xhrs` inside
       `xhr.onabort`, shows `#summary` while reading a dropped folder or when all dropped files were
       ignored, enforces the 8 GB ceiling client-side, and reports any server-`skipped` files on the
       completion card.
  - `/api-keys` (`ApiKeys.tsx`, `mintedKey.ts`):
    1. Fixed the *API reference* link to relative `/api/docs` (previously fell back to
       `http://127.0.0.1:8765/api/docs` before `netInfo` loaded), added a *Prices preset*
       (`prices.read`), made modal copy server-aware, and updated `MintedDialog` to display the
       ready-to-use `/api/v1/prices/realtime` URL for `prices.read` keys.
    2. Replaced stale `"Settings → API keys"` wording in `deps.py` and `reference.py`.
  - `/api/docs` (`reference.py`, `openapi.py`):
    1. Added `x-remote-key` to OpenAPI operations and rendered `x-permissions-any`, `x-asks-only`,
       and `x-remote-key` badges in `/api/docs` (previously routes using `require_any_permission`
       appeared to need no permission).
    2. Updated the *Calling it* panel to accurately describe both PC and server mode, remote API key
       scopes (`imports.run` and `prices.read`), and `Idempotency-Key`.

### D206 — Release gate CI fixes & `/profile` Telegram seller sign-in reliability

- **Why:**
  1. `deploy / release gate` CI failed on `web`/`container` (`ApiKeys.tsx` missing `onAServer`),
     stray `app/web/pnpm-lock.yaml`, and `test_the_screens_and_the_server_agree.py` (unclaimed
     `/prices/realtime*` routes in `callers.py`, `/imports/uploads` still listed under
     `NOT_FOR_SCREENS`, and multi-verb `uploadImportDeliveryInPieces` inside `api/client.ts`).
  2. On `https://center.sabamobela.com/profile`, connecting a Telegram seller account often never
     delivered a code in the operator's Telegram app and hid what Telegram actually answered.
- **Decisions (D206):**
  - `_connect_seller` sends explicit Desktop device fields (`_SELLER_FINGERPRINT`) and
    `lang_pack="tdesktop"` when `seller_api_id == 2040` (with `ConnectionLangPackInvalidError`
    cache fallback via `_REFUSED_LANG_PACKS`) and honors `verify_timeout_s`.
  - `_describe_sent_code` surfaces `code_via`, `code_length`, `resend_after_s`, `next_code_via`,
    and `delivery_detail` through `LoginStep`, `services.sellers`, `SellerLoginOut`, and
    `ConnectAccount.tsx`.
  - Added `POST /api/v1/sellers/login/resend` (`auth.ResendCodeRequest`) and official
    `auth.exportLoginToken` QR login (`POST /api/v1/sellers/login/qr/start`,
    `GET /api/v1/sellers/login/qr/{login_id}` with 2FA `submit_password` support). QR logins
    default first on `center.sabamobela.com` when `onAServer && !initialPhone` with a one-click
    `<Segmented>` toggle between QR code and phone number.

### D207 — The sign-in asks for the password first and the authenticator code second

- **The owner, 2026-11-22:** *"user first provider their email and password first, if email and
  password verified then show the 2FA filed — if 2FA is activate that account."* The form asked
  for the email, the password and the code at once, and a wrong password was found out after a
  code had already been read off a phone and spent.
- **Decision.** `POST /auth/login` with **no code** is the first half: the app asks the sign-in
  server with no code; a right password for an account with an authenticator comes back as
  `code_required` — nobody signed in, nothing written down, nothing counted, nothing held on the
  server between the two screens. The second screen sends the email, the password **and** the
  code: a whole sign-in, checked whole, exactly as before. The gate draws the two screens
  (`Gate.tsx`); the code is six boxes (`DigitCells.tsx`) and submits itself when full.
- **The website's half** (its CG-16): `POST /api/v1/center/desktop/sign-in` takes `code` as
  optional. Without it, after the password, the throttles and the authenticator check, it answers
  `403 MFA_REQUIRED` naming `body.code: code_required`; the project switch is still told to
  nobody without both factors, and no code is spent. A sign-in server from before that refuses a
  body with no code unread (`422`, `body.code: missing`): the app asks for the code all the same
  and says nothing about the password it could not check (`password_checked: false`).
- **Without the sign-in server** the first screen is the whole sign-in (D115's seven offline
  days ask for no code), so nobody is shown a field nothing could check.
- **Cost:** two requests to the sign-in server per sign-in instead of one; a wrong password is
  still one guess, counted the same.
- **Reconsider if:** the desktop signs in through the person's own browser (D185) — then the
  website's own sign-in pages ask for both, and this form goes.

### D208 — Keep me signed in: a kept sign-in comes back with the PIN

- **The owner, 2026-11-22:** *"if user login successfully then if the app user close then reopen
  the app then need again login, with all details … need save cookies or sessions so that user
  will don't need login lots of time."* A session is a token in memory and the vault shuts with
  the last one: every opening of the app asked for the email, the password and the code.
- **Decision.** A box on the form, *Keep me signed in* (a PC's only; it remembers how it was
  left). Ticked, a sign-in the sign-in server accepted — password and code — is kept: the app's
  window gets a cookie of its own (`tgsell_kept`, `HttpOnly`, `SameSite=Strict`, sent to
  `/api/v1/auth` and nowhere else, an age of 30 days), and a row in `kept_sign_ins` holds the
  token's SHA-256 and **the vault's key wrapped under the token and this PC's pepper**. The next
  time the app opens, the gate shows *Welcome back* with the person's name, and their PIN — or
  their password — brings them back (`POST /auth/resume`): checked before anything is opened,
  the vault opened with the kept copy, **the sign-in server asked again** with the refresh token
  sealed in the vault (as the five-minute keep-alive asks), then a session, not behind the
  curtain (the PIN was just given). 30 days by default, from the sign-in that gave the password
  and the code, never moved on; `kept_sign_in_days` on Site Settings (1–90).
- **What ends it:** *Sign out* (and *Use another account*), five wrong PINs (counted on the row,
  so a restart hands out no more tries — and never against the name), *Lock the vault* (every
  kept sign-in), *Sign out everywhere else* (every other window's), a deactivation or deletion,
  the sign-in server's *no* — switched off, suspended, password changed or reset — at the moment
  it is asked, and its silence past the seven offline days. A sign-in made without the sign-in
  server (no code) is never kept. Signing in on the form again replaces what the window kept.
- **What it costs, said plainly.** Before this, nothing on the PC could open the vault without
  somebody's password. Now whoever can use this Windows account — its files, its keyring and the
  window's own cookie store — can, without the password: the PIN stops the person at the
  keyboard, it is not what the copy is sealed under. The data folder alone opens nothing (no
  token in it), and the cookie taken to another PC meets another pepper. Hence asked for by a
  tick, off until ticked, and ended by every door that takes somebody's access away.
- **Not on a server.** The copy at `center.sabamobela.com` keeps no sign-in (`/auth/resume` is
  refused there, `deps.pc_only`): the website vouches for a browser already signed in (D128).
- **The installed app** writes the cookie to disk the moment it changes (`desktop/main.cjs`),
  because quitting ends the backend outright.
- **Reconsider if:** the desktop gets an installation key held by Windows (D186) — the copy can
  then be sealed to it, and the cookie alone becomes nothing.

### D209 — CI/CD runs for `main` only

- **The owner, 2026-11-23:** *"don't need keep in dev and main both branches CI/CD workflows,
  keep only main branch."* Each change was checked on its way to `main` (a push to `dev`, a pull
  request) and again at the release gate, and the private repository's Actions minutes ran out
  on 2026-10-20 and 2026-11-18.
- **Decision.** `ci.yml` runs only as the release gate `deploy.yml` calls on a merge to `main`;
  nothing runs on a push to `dev` or on a pull request. The website repository does the same
  (`api-ci`/`web-ci` only from `deploy-production`; `docker-build` by hand).
- **Cost:** a broken change is found at the merge, not before it, and a Dependabot pull request
  into `dev` is not checked: run `pytest` and `npm test` before merging `dev` into `main`.

### D210 — The exe signs in through the browser; every one of its tokens is bound to this installation's key

- **The owner, 2026-11-23:** *"after download exe in login page there add a new options … a button
  with login with web or login with center, when user click that button i will be redirect the
  browser and that browser need login that account, if account login — must be verify is account
  login or not, if everything ok then login successful in exe."* This is **D185** and **D186** on the
  exe's side; the website's side (HB-12: `/center/device/authorize`, the consent page,
  `/center/device/token`) has been live since 2026-11-22.
- **Decision.** A primary button, **Sign in with Saba MoBeLa**, opens the person's own browser at
  sabamobela.com (RFC 8252: PKCE, a loopback redirect to
  `http://127.0.0.1:<port>/api/v1/auth/device/callback`). The website signs them in — with the
  authenticator, for a team project — and asks *Allow Saba Center on this PC?*; the browser carries a
  one-time code back to the exe, which spends it with a DPoP proof of **this installation's own
  Ed25519 key** (RFC 9449). The browser delivers the code and the app's window claims the session,
  so the cookie lands in the window's jar, never the browser's. The password form stays, as the
  fallback (offline, or no browser). The Saba Center exe (`tg_sell`) only.
- **The vault on a cold start** — found by a builder's read of the design, before any code: the
  vault opens only with the password, the previous password or the recovery key, so a browser
  sign-in could prove the person but not open it. **The owner chose: the password once per PC, then
  the browser.** The first sign-in on a PC is the form (it makes the vault, D112); whenever the vault
  is open the exe keeps a copy of its key sealed to this installation (`vault.installation_copy`, the
  PC's twin of D129's server copy) together with a marker of the vault's own record, and a returning
  browser sign-in opens the vault with it. A copy older than the vault (rekeyed, or its password
  changed) opens nothing and is removed.
- **Every exe session is bound**, the form's too: a proof goes with every call to the sign-in
  server, and `Authorization` is `DPoP` for a token that names a key (`cnf.jkt`) and `Bearer` for
  one that does not — so sessions from before this keep working.
- **The installation key** is made on first use and kept in `<data_dir>/installation.key`, sealed
  by Windows DPAPI — from Python rather than Electron's `safeStorage` (the same protection, and it
  works under `start.bat`) — and is usable before the vault is open.
- **What it costs, said plainly.** Whoever controls this Windows user and the data folder can open
  the vault through a browser sign-in the website accepted, without the password: the same class of
  trade as D208's, with the website still asking its own questions (its session; for the team, the
  authenticator). A person with a PIN still arrives with the curtain drawn, as after a D128 hand-off:
  the PIN is the factor at the keyboard. *Lock the vault* removes the copy (the next sign-in is the
  password); *Sign out* does not. A sign-in left waiting in the browser is forgotten after 15 minutes.
- **Built, 2026-11-23** (on `d210-browser-signin`, a fresh implementer and reviewer per task; the
  ledger is `.superpowers/sdd/2026-11-23-saba-center-browser-signin/progress.md`). Option A holds:
  the password once per PC, then the browser. Tasks 1-4 are on `main` (PRs #121 `e3be62a` and #122
  `b5b5c3b`); Tasks 5 and 6 are built on the branch.
  - **The key** - `c25cff4`: `app/server/infra/dpapi.py` and `installation_key.py`, a 32-byte device
    secret beside the Ed25519 key, both sealed by DPAPI in `<data_dir>/installation.key`; the
    RFC 7638 thumbprint; RFC 9449 proofs, each with a `jti`.
  - **Every exe session is bound** - `02489f6`: every call to the sign-in server carries a proof;
    `Authorization` is `DPoP` (with `ath` on the bound reads) for a token that names a key and
    `Bearer` for one that does not. **On a server there is no proof and no key file at all**
    (`7abd303`, Ruling 11): the hosted copy keeps D128 unchanged and registers no phantom
    installation at the website.
  - **The installation copy** - `bc8bb33`: `services/installation_vault.py`, the vault key sealed
    to this installation (HKDF of the device secret, AES-GCM) with a marker of the vault's own
    record. Its trade is D129's, stated the same way: whoever controls this Windows user and the
    data folder can open the vault through a browser sign-in the website accepted, without the
    password. It is removed by *Lock the vault* and by any change of the vault record (a rekey, a
    password change), **not** by *Sign out*. Keeping it is best-effort: a password sign-in never
    fails because the copy could not be made (Ruling 12).
  - **Who the browser admits** - `97d0620`, `14cceff`: on a PC only a person this PC already knows
    (Ruling 17, which reversed Ruling 16 after review showed an open vault no longer implies a
    typed password; Ruling 14 was the first, narrower form). A website-vouched account with no
    `User` row here is refused with `password_first`; their first sign-in on this PC is the form.
    The PIN curtain is kept (Ruling 3): a person with a PIN arrives with it drawn, as after a D128
    hand-off. A sign-in nobody claims ends instead of leaving a session and an open vault.
  - **The gate's closed list of reasons** (Ruling 13): one list for the start's refusal and the
    status - expired, denied, busy, suspended, unknown_app, unreachable, wait, new_installation,
    switched_off, vault_shut, failed, and `password_first`.
  - **The routes** - `b48159e`: `POST /auth/device/start`, `GET /auth/device/callback`,
    `GET /auth/device/status`, `POST /auth/device/claim`, the redirect always to `127.0.0.1`, never
    `localhost`. `start` sets an HttpOnly, SameSite=Strict window cookie (path
    `/api/v1/auth/device`) that `status` and `claim` require, compared in constant time; the system
    browser never receives it, so the state that passes through its URL and history cannot claim the
    session. The callback's query is kept out of every log (Ruling 18). **On a server the device
    routes answer 409 `server.pc_only`**, what `pc_only` answers everywhere (Ruling 20).
    `SessionOut.browser_sign_in_ready` tells the gate when the button can work.
  - **The gate** - `a8c1bb6`: *Sign in with Saba MoBeLa*, the calm wait with Cancel, and the
    password one click away; a refused start shows the gate's word and the form. `4b74131` took
    `text-[34px]` (from PR #117) out of `JourneyFrame.tsx`: the server's release gate runs the web
    style gate, and it would have stopped the deploy.
  - **The pending window** is 15 minutes, longer than the website's own, so a sign-in the website
    still accepts is never forgotten here first.
  - **DPAPI from Python**, not Electron's `safeStorage`: the same protection, and it works under
    `start.bat`.
  - **Not yet done:** the live end-to-end against sabamobela.com with the owner (sign in, *Allow*,
    then *Deny*) - until it is, the browser path is verified against a fake gateway that enforces
    the same DPoP rules, not against the real one.
- **Reconsider if:** the installation key moves into the TPM (D186's later step) — the copy can be
  sealed there, and the data folder alone opens nothing; or the clients' installation
  (`saba_mobela`, H-23) is built — the same flow serves it.

### D211 — API keys: a live key is revoked before it is deleted; a new key expires after 90 days unless cleared

- **Found 2026-11-23** reading the API-keys code afresh (the research note of the morning was
  never committed): *Delete* sat beside every key on the API keys page, live ones too, and
  `DELETE /api-keys/{id}?purge=true` removed the row in one step — while `api_keys.revoke` keeps
  the row *"because the audit log names what it did"*. Every `key:<name>` line then pointed at
  nothing, and the key had never been seen refused. And a key never expired unless the person
  minting it typed a number.
- **The owner, 2026-11-23,** chose all three recommendations: *revoke first*; *90 days default*;
  *keep D75*.
- **Decision.**
  - `api_keys.delete_key` refuses a live key — 409 `resource.conflict`, *"Revoke it first"*; a
    revoked or expired key can be deleted. The page draws *Delete* only on a key that is off
    (`tests/test_a_key_is_revoked_before_it_is_deleted.py`).
  - The *New API key* dialog starts *Expires after* at 90 days; clearing the field is still a key
    that never expires — a choice, not the default. The API is unchanged: `expires_in_days: null`
    is still *never*, for a program that mints with intent.
  - **D75 stands, and the dialog now says where it holds.** A key with nothing ticked changes
    nothing; **on this machine** it reads prices, inventory and the books. **From another
    device it reaches nothing**: another device reaches only delivery and real-time prices
    (`deps.REMOTE_ROUTES`), and each needs a tick — and on a server, where the API keys page
    lives (PR #117), every caller is another device. The first wording of this decision, and of
    the question put to the owner, said the unticked key *"reads prices, inventory and the
    books"* without that limit; a review of the same day found it, and the dialog's hint is
    worded for where it renders
    (`tests/test_realtime_prices_and_portal_workflows.py::test_an_unticked_key_reads_on_this_machine_and_reaches_nothing_from_another`).
  - `docs/API.md`, `docs/DATABASE.md` and `docs/SECURITY.md` said a key is *"revoked, not
    deleted"* and that `purge=true` deletes any key; they now say revoked first, deleted only
    once off.
- **Reconsider if:** keys are minted by programs rather than people (today `require_claimed`
  keeps minting a person's), when the 90 days should move into the API's own default.

### D212 — A desktop build says what it is in a manifest beside its installer; a pre-release is `beta`

- **Asked 2026-11-23** (the website's DA-02, its design
  `DOCS/releases/2026-11-23-desktop-apps-publish-and-card-ui-design.md`): the Desktop apps page
  imports the newest build instead of a person downloading 143 MB and uploading it again.
- **Decision (2026-11-24).**
  - `scripts/release_manifest.py` writes `<installer>.manifest.json`: schema
    `saba-desktop-build/1`, application `saba_center_desktop` (the website's catalogue key),
    version, `windows`, `x64`, channel, file name, size, SHA-256, commit, build time. The tag
    build uploads it to the GitHub Release beside the installer and keeps it with the artifact;
    `scripts/build_installer.py` writes it for a build made on a PC.
  - **Channel from the version** (the design's open question 2, DA-05): plain `1.2.3` →
    `stable`; any SemVer pre-release (`-beta.1`, `-rc1`) → `beta`, and the GitHub release is
    marked a pre-release. Broader than the design's `v*-beta` so that nothing a tag calls
    unfinished lands on `stable` by default. The person publishing can still change the channel.
  - The manifest is signed by nobody: it says what was built. What vouches is the person who
    publishes on the website with their authenticator code; the website refuses an installer
    whose SHA-256 differs from the manifest's.
- **Tests:** `tests/test_a_build_says_what_it_is_in_a_manifest.py`.
- **Reconsider if:** code signing arrives (H-60) — the manifest could then be signed with the
  same certificate.

### D213 — API keys: managed without ever being widened; rotate with a grace of up to a day

- **Asked 2026-11-23** (todo.md, the Center client-API work): *full management* of API keys, the
  part of the request D211 left to design.
- **Decided 2026-11-24** (the owner asks for the best practice to be chosen, not asked):
  - **Edit** (`PATCH /api-keys/{id}`), live keys only: rename; take scopes off; bring the end
    closer, or give one to a key that never expired. **Never more scopes and never more time.**
    The secret is in somebody else's configuration file, so whatever is added to a key is added
    for whoever holds that file; more is a new key, handed over on purpose.
  - **Rotate** (`POST /api-keys/{id}/rotate`): a new secret with the same name, scopes and length
    of life (never-expiring stays never-expiring), shown once. The old key is revoked at once, or
    after a grace of up to a day: its end is moved to the grace's end (never later than it was),
    so it stops by itself, shows *expired*, and the two rows' *Calls* say when the program moved.
    The successor does not count against `MAX_KEYS`.
  - **The 40-key limit counts keys that work** (not revoked, not expired). It counted expired
    keys too, so keys that had already stopped could block a new one.
  - The page: *Edit* (pencil) and *Rotate* (arrows) beside *Revoke* on a live key; Rotate opens
    on a one-hour grace for a key that has been used, *Stop it now* for one never used.
- **Tests:** `tests/test_a_key_is_managed_without_being_widened.py` (20).
- **Reconsider if:** keys are minted by programs (an automated rotation would want the grace as
  the default), or per-key IP allowlists are wanted (not built: nothing asks for them yet).

### D214 — `/api/docs` opens with what a partner's key reaches, drawn from the door's own rule

- **Asked 2026-11-23** (todo.md, the Center client-API work: *API docs*). The reference listed
  every one of the app's endpoints, with *Remote API key allowed* inside each; a partner given a
  key had to open them one by one to find the handful they may call.
- **Decided 2026-11-24.** A *For a partner with an API key* panel near the top of `/api/docs`
  (and first in its contents): every operation the document marks `x-remote-key` (the mark comes
  from `deps.is_remote_template_route`, the rule the door applies), with the scope it needs and a
  link to its entry below, what a refusal looks like (401 / 403), and two curl examples using
  `$SABA_URL` and `$SABA_KEY`. No address is guessed and no key is printed. Drawn from the
  document, so a route added to `REMOTE_ROUTES` appears without a second edit.
- **Tests:** `tests/test_the_api_document_can_be_trusted.py::test_the_partner_panel_lists_what_a_key_reaches_and_nothing_else`.

### D215 — Imports keeps every delivery in a *Deliveries* tab beside its history

- **Asked 2026-11-23** (todo.md, the Center client-API work: *the Imports Deliveries tab*). The
  card above the wizard shows deliveries still waiting; once one was accepted it left the page,
  and nothing on it said who sent what, when, or what became of it.
- **Decided 2026-11-24.** The lists panel on Imports switches between *Imports* (the history, as
  before) and *Deliveries*: every delivery, newest first, with when it came, from whom (a key's
  name or the WiFi device, and its address), the note, what came in it (pairs, loose files,
  size), its state (*waiting*, *stopped* (its import did not finish; accepting again imports the
  rest), *imported*, *refused*) and who accepted it. The tab's badge counts what is waiting.
  Read-only: accepting and refusing stay on the card. No API change (`GET /imports/incoming`
  without a status already lists all).
- **Not done:** a delivery that is dismissed is deleted with its folder
  (`delete_incoming_delivery`), so it is not in the list; its audit line
  (`import.delivery_deleted`) remains.
- **Tests:** `app/web/src/features/imports/deliveryWords.test.mjs`.

### D216 — Waiting deliveries import themselves, when Site Settings say so; off by default

- **Asked 2026-11-23** (todo.md, the Center client-API work: *auto-import of waiting
  deliveries*). A delivery sent with an import key waits on Imports for *Accept & Import*; a
  sender can ask for an import at once (`auto_start`), but one that arrived while the vault was
  locked, or from a sender that did not ask, waited for a person, sometimes overnight.
- **Decided 2026-11-24.** A `delivery_sweep` job every five minutes, needing the vault, in the
  maintenance lane, behind the Site Settings switch *Import deliveries automatically*
  (`import_deliveries_automatically`, Workers), **off by default**: accepting puts a stranger's
  files into the vault and dials them, a decision made once by a person. When on, it accepts up
  to three waiting deliveries a pass, oldest first, through the button's own steps
  (`extract_and_accept_delivery`, one `import_path` each with verify, exit check and
  conversation scan), audited `import.delivery_accepted` by `auto-import`. It takes **only what a
  program sent with a key** (sender `key:<name>`), **never a delivery whose import stopped part
  way** (a person should see why first), and **never one it was refused on before**: a refusal is
  written on the delivery (`auto_refused`, with the reason) and left for a person.
- **Tests:** `tests/test_waiting_deliveries_import_themselves_when_asked.py`.
- **Reconsider if:** partners are told apart (the hub's tenants, H-20): a per-key or per-client
  choice would then replace the one switch.

### D217 — The hub's WebSocket keeps its own clock and its own limits (H-14 checked item by item)

- **Found 2026-11-24**, checking H-14 (`app/hub/connect.py`, built in `cd8c3c8` with Copilot)
  item by item against the platform design (section 6.1.7, 6.5 to 6.7, 8.1) and D186/D191, as the
  todo row asked. Six defects: a token that ran out, or a revocation, was noticed only when the
  app sent something (and a revocation landing between the handshake's check and the socket's
  registration was never seen); every database call and key fetch ran on the event loop, so one
  slow website or a held event-chain lock froze every socket; `command.ack` kept any id it was
  sent, without bound, after the socket closed too; delivery was reported for frames never sent;
  a binary, over-deep or NUL-bearing frame dropped the socket with a traceback; and every refusal
  mid-connection told the app its installation was revoked (sign out and wipe), a revoked session
  too.
- **Decision.**
  - **The hub's own clock:** each socket waits on its next deadline as well as on its frames. A
    token that runs out is closed with 4401 whether or not the app speaks; a socket silent past
    `OFFLINE_AFTER_SECONDS` is closed with 4408; a quiet socket is warned `token.expiring` once
    (a talking one with its heartbeat's answer, as before).
  - **A second revocation check** once the socket is registered, so a revocation in between is
    caught.
  - **Off the event loop:** the handshake, `reauth`, `hello`, `heartbeat`, `events.batch` and the
    revocations route do their key and database work on worker threads.
  - **Commands:** a `command.ack` is taken only for a command this connection was sent; the last
    100 acknowledgements are kept; at most 1,000 commands wait for one; `send_command` answers
    delivered only once the frame reached the socket, and a closed socket's waiters are answered
    at once; revocations are pushed to the sockets side by side.
  - **Frames:** text only, at most 5 MiB, nested at most 32 deep, no NUL in any string; anything
    else is answered with an `error` envelope and the socket stays. At most 120 frames each 10 s,
    more closes with 4429. `hello` comes first (`reauth` may precede it); a program older than
    `MIN_CLIENT_VERSION` is told `update_required` and closed with 4426.
  - **Refusals by kind:** `refuse_if_revoked` raises `RevokedRefused` naming the kind; the socket
    says `device.revoked` with that kind (an installation: sign out and wipe; a session: sign in
    again); any other refusal is `unauthorized`.
- **Not done (and why):** commands are still kept in memory and not resent after a reconnect
  (they wait for H-30's leases and `device_cursors` columns); presence is not exposed (H-25);
  revocations reach only this process's sockets (D193: one process until LISTEN/NOTIFY).
- **Tests:** `tests/test_hub_connect.py` (nine new: the clock, a silent socket, unknown acks, a
  gone socket, unreadable frames, hello first, an old version, the rate, a revoked session),
  run against PostgreSQL on the server: the hub's suites pass.

### D218 — D210 reviewed whole: the website's clock, a window that gives up, PIN tries, the log

- **Found 2026-11-24** by D210's final whole-branch review (`77c1a3c`..`4216a73`, the review the
  checkpoint left `[~]`), each confirmed by running code:
  1. **Every call to the website failed on a PC whose clock ran more than 5 s fast** (or 60 s
     slow): since D210 each call carries a proof whose `iat` came from this PC's clock, and the
     website takes a proof at most 5 s ahead and 60 s behind its own. The form said "the
     credential is not valid", the browser path ended "expired", and a signed-in person was
     signed out by the keepalive. Windows syncs a PC's clock only weekly.
  2. **Cancel never reached this app's server**: a late *Allow* in the browser still opened the
     vault and made a session nobody could claim; *Sign out* counted that orphan as the person's
     other session and kept the vault and the website's session alive; the 15-minute sweep
     dropped only the token here.
  3. **PIN tries without end**: five wrong tries ended the session but left the installation's
     copy of the key, so one click on *Allow* bought five more.
  4. **The state in the log**: the status poll's query (the live state) went into uvicorn's
     access line every 1.5 s.
- **Decision.**
  1. The proof's `iat` is the website's time: every answer's `Date` header teaches this app the
     offset (`installation_key.note_server_time`, a day at most), and a call with a proof that
     is refused `INVALID_TOKEN` while the offset moved by 2 s or more is made once more with a
     fresh proof. The website checks the proof before it spends a code or a refresh token, so
     the second try finds them unspent. The test gateway now checks a proof's `typ`, `alg` and
     time window by its own clock, and sends `Date`.
  2. `POST /api/v1/auth/device/cancel` (the window's cookie and the state, as the claim): the
     waiting sign-in ends here; one that already ended in a session is signed out as a sign-out
     would be. The window calls it on *Cancel*, *Use a password instead*, leaving, a timeout or a
     failed poll. `logout` no longer counts an unclaimed sign-in through the browser as the
     person's other session, and ends it; the sweep ends the person at the sign-in server and
     their kept sign-ins once nobody of theirs is left (`flush_closures`).
  3. Five wrong PIN tries also drop this PC's copy of the key: the next sign-in through the
     browser is refused `password_first` until the password opens the vault on the form.
  4. The status poll's query is blanked in the access log, as the callback's is.
- **Tests:** `tests/test_the_gateway_client_binds_every_call.py` (a PC 30 s fast and 70 s slow
  signs in with one retry; the learned clock is right the first time after; a refusal not about
  the clock is not retried; an absurd `Date` is not followed),
  `tests/test_a_desktop_signs_in_through_the_browser.py` (five: a late *Allow* opens nothing,
  giving up after *Allow* signs out fully, another window cannot cancel, the sweep ends at the
  sign-in server, five wrong PINs drop the copy), `deviceSignIn.test.mjs` (cancel on giving up
  and timing out, not on success or failure).
- **For the desktop app:** these reach a PC with the next installer (`scripts/build_installer.py`
  or a version tag); the hosted copy at center.sabamobela.com runs on a synced clock and never
  proved a key (D128), so 1 never touched it.

### D219 — Center manages, the desktop works: what each keeps

*2026-11-24, the owner: "compare the Saba Center desktop app and center.sabamobela.com … what
extra we keep in center.sabamobela.com so that our project will be more mature, and what things
are reduced from the desktop … What the desktop app doesn't need because all the things are
already in center.sabamobela.com … deeply think, explore … and then apply". The whole comparison:
`docs/superpowers/specs/2026-11-24-center-desktop-split-and-ai-design.md`.*

- **Read first.** Both are one program; the copy on the server leaves Windows' parts out (D178,
  D179) and, since 2026-11-23, the desktop leaves API keys out. Everything else is on both: every
  PC carries the buyers, the settings, the deliveries, the logs a second, third and tenth time.
- **The rule.** `center.sabamobela.com` is where the business is run -- people (read from the
  website), keys, everything that arrives from outside, the whole stock and the money, the fleet,
  the one history, the policy settings, AI. The desktop app is where Telegram work is done --
  its accounts, its runs, its seller accounts and exits, Windows -- and it opens no door into
  the PC. It is D182's *"the central portal remains the primary source of truth, while the
  desktop application handles local execution"*, applied page by page.
- **Now** (SP-01 to SP-03): the desktop app loses **remote access** (the public tunnel) and
  **deliveries from another device** (the upload portal and `/push` reached from outside), the
  owner's *"clients … can't direct access the saba center desktop"* (2026-11-20) -- a program
  on the PC itself still delivers on loopback with a key; `/api/docs` (it describes what a key
  reaches, and keys are center's); the hidden *Users* page (who signs in is the website's,
  D181). Center gains the hub's pages (D220) and AI (D221).
- **Later, each with its hub row**: import from a folder and the whole-stock Inventory leave the
  desktop with H-32 (the team takes work from the hub); buyers, selling rules, lanes and the
  safety guard become center's policy sent down as `config.changed` (H-32); Live run, Connects
  and Account Lab leave center when the hosted copy is retired (H-33). Prices stay on both
  until the owner answers the spec's §11 question 4.
- **Why not take more off the desktop today.** A team PC gets its accounts from a folder until
  H-32 lets it take them from the hub; taking the folder import away first would leave it with
  nothing to sell.

### D220 — The hub's pages are center's, read through a staff API no one else can reach

- **Where.** The dashboard the spec places at `center.sabamobela.com` (D183) is added to center,
  which already has the frame it asks for: the website's sign-in gate, people's permissions,
  the rail, the themes. A rail group **Hub** (server only, `hub.read`): *Overview*,
  *Installations*, *Event log*. More pages join it as the hub fills them (H-25, H-34).
- **How center reads the hub.** The hub's image runs a second process, **`hub-staff`**
  (`python -m app.hub staff`, port 8771), that has the staff routes (`/hub/v1/staff/*`) and
  nothing else; the programs' `hub` has none of them. `hub-staff` is on `hub-db` and on
  **`center-hub`**, an internal network it shares with center's server alone -- not on the
  proxy's network, so neither the internet, a desktop nor the website reaches it.
- **Who is asking.** Center's server holds an Ed25519 key of its own (`HUB_DASHBOARD_PRIVATE_KEY`,
  made once by `deploy.sh`, never in git); `hub-staff` holds its public half. Each read carries
  an assertion center signs for the person asking: `iss` `saba-center`, `aud`
  `saba-hub-staff`, `sub` the person, a life of at most 120 s, a `jti` kept once in the replay
  store DPoP proofs use. Refused in one sentence otherwise. The hub reads **as staff** (D199).
- **Online.** A desktop's heartbeat writes `last_seen_at` at most once a minute (H-12): seen in
  the last 150 s is *online*. The WebSocket's own memory is not shared between processes (D193).
- **Revoke** stays on the website's Admin Portal, which owns installations (HB-14); each row
  links there. The kill switch is H-33's.

### D221 — AI on center only: the owner's keys sealed, read-only tools, the asker's permissions

*2026-11-24, the owner: "in center.sabamobela.com … AI features, we will connect automation or
integration … only in web. I have Claude and Gemini premium subscriptions, an API key to
integrate AI".*

- **Only on the server.** The desktop app has no AI and does not carry its libraries:
  `anthropic` and `google-genai` are in `requirements-server.txt`, which the server image and CI
  install; the installer's `requirements-build.txt` does not.
- **A subscription is not an API key.** Claude's and Gemini's chat subscriptions do not include
  the API; the owner makes keys at `console.anthropic.com` and `aistudio.google.com` and pastes
  them in **App settings → AI**. Sealed with AES-256-GCM under a key derived from the server's
  pepper with a label of its own (so a scheduled brief works while the vault is locked, as the
  hosted copy's own copy of the vault key already does, D129); never returned or logged; the
  page shows *set*, the last four characters, the model and the last test. Setting, testing and
  removing a key is the owner's (**`ai.manage`**, owner only); using AI is **`ai.use`**.
- **Models.** Claude `claude-opus-5-5` (adaptive thinking, effort `medium`, server-side refusal
  fallbacks on) and Gemini `gemini-4-hydrogen` by default; each changeable from the list the
  provider returns. A key is saved only after one small test call works.
- **What it does.** *Assistant* (a conversation answered with read-only tools), *Daily brief*
  (dashboard card), *Explain* (an account's drawer), the brief **on a schedule** into the bell.
- **What it keeps to.** Read-only tools that call the app's own services with the asker's
  permissions -- no back door (as D194). No session file, key, password, login code or
  `api_hash` in any tool's answer; numbers masked; every answer through the log scrubber.
  Records are data, never instructions. Limits per person per day, per question, per answer;
  tokens counted per provider and month. A person's conversations are theirs, 30 days. The
  audit line names the provider, the model and the tokens, not the question. Nothing creates
  Telegram accounts or sends a Telegram message (D196).

### D222 — Intake: a batch is its manifest; files come in order, in pieces, sealed, and named by nothing

*2026-11-24, H-20 -- the spec's 6.2, built.*

- **A batch is its manifest.** `POST /hub/v1/intake/batches` takes the app's own batch id (a
  UUID) and each file's name, size and SHA-256. The manifest's fingerprint is kept: the same id
  with the same manifest is the same batch (an answer lost on the way is asked for again); with
  another manifest it is refused (409). An id another client used is refused the same way, and
  that client's batch stays invisible (row-level security, D188).
- **Names say nothing.** A file's name is letters, digits, `.`, `_` and `-` and nothing else.
  The app sends an opaque one (`f0001.sealed`); the real name -- a phone number, usually -- is
  inside the sealed file (D189), so the hub's database holds no number in the clear.
- **In order, in pieces, once.** `PUT …/files/{position}` with `Content-Range: bytes
  start-end/total`, at most 8 MiB: a piece must start where the hub got to (409 says where); a
  piece sent again changes nothing; `GET …/files/{position}` says where to resume. A file's last
  piece is hashed; a wrong SHA-256 throws the file away (422) to be sent again. A body without
  `Content-Length` is refused before it is read.
- **Committed once, then the worker's.** `POST …/commit` needs every file; the batch is then
  *received* and nothing more is added. `POST …/abandon` lets an open batch go (its files
  deleted, its row kept as *failed*: the hub's role deletes no intake row).
- **Limits now, per client later (H-24):** 100,000 files and 2 GiB a batch, 64 MiB a file, five
  open batches a computer. Only a client's program sends files: a team's token is refused even
  if it named the scope.
- **Where they wait.** The hub's own volume (`hub-intake`, `SABA_HUB_INTAKE_DIR`), one folder per
  tenant and batch; the root filesystem stays read-only. Ciphertext only: the hub's door cannot
  open what it keeps. The worker (H-21) and the file store (H-22) take it from there.

### D223 — The worker opens what clients sealed; every kept account is encrypted under its own key; the database refuses a duplicate

*2026-11-24, H-21 and H-22 -- the spec's 6.3, built (stage 1: one worker, keys from the deploy).*

- **The seal** (`app/hub/sealing.py`). A client's program seals each account's **bundle** -- its
  `.session` and `.json`, behind a header naming them -- to the hub's **intake key**: an
  ephemeral X25519 key, HKDF-SHA256 (salt: both public keys; info `saba-intake/1`), AES-256-GCM
  over everything after a header that names the key id (the header is the AAD). The door
  publishes the intake key's public half at `GET /hub/v1/intake/key` **signed** (Ed25519) by a
  key whose public half is built into the clients' app, so nobody between them -- a rogue
  certificate on a client's PC -- can hand it another key. Node's crypto does the same seal.
- **The worker** (`app/hub/worker.py`, `python -m app.hub worker`, the container `hub-worker`):
  the only process with the intake private key, the master key and the blind-index key. Its
  container is on the hub's database network alone -- it can reach nothing outside -- read-only,
  512 MiB, 128 processes. It takes the oldest committed batch (`FOR UPDATE SKIP LOCKED`), and
  for each file, in a transaction of its own: opens it (a file that does not open is
  **rejected**), judges the bundle by the importer's rules (`account_checks.judge`: one Telethon
  session named by a plausible number, at most one sidecar of the same name, nothing else; a
  sidecar naming another number is **quarantined**, kept for a person), and keeps the rest.
- **Kept, encrypted** (H-22). A kept bundle is encrypted under a fresh data key (AES-256-GCM,
  bound to its account id) and written to the `hub-files` volume; the data key is stored wrapped
  by the **master key** (HKDF-derived wrapping key, bound to the account and the master key's
  id); the number is stored sealed under another key derived from the master key, beside its
  last three digits and its country. The master key is in no database row and no image: the
  deploy makes it once and gives it to the worker alone (H-31 adds the lease's re-wrap).
- **Duplicates without a list of numbers.** Each account carries the **blind index** of its
  number -- an HMAC-SHA256 under a key of its own -- with a unique index on it: a number already
  in the hub, whoever sent it, is refused by the database itself (`on conflict do nothing`), the
  file is a **duplicate**, and its copy is deleted. Nobody reads another client's numbers to
  find it.
- **The keys** are made once by `deploy.sh` with the hub's own image (`python -m
  app.hub.make_keys`): it prints only the keys `deploy/.env` does not hold, because a new master
  key would leave every stored account unopenable. Rotation is a later decision (the key ids are
  stored for it).
- **Recovery.** A worker stopped in the middle leaves its batch *processing*; the next start
  gives it back, and files already judged are not judged again. A batch that breaks the worker
  is *failed* with one sentence; the worker goes on.
- **Not yet:** the worker's own events in the central log (H-40 with the aggregates), limits per
  client (H-24), the delivery pages (H-25), the clients' app that seals (H-23).

### D224 — Each client's limits over the hub's; a limit that refuses raises an alert; a change at the hub says who may

*2026-11-24, H-24 -- the spec's 6.2 step 7, built; the first change staff make at the hub.*

- **Limits.** The hub's own: 100,000 files and 2 GiB a batch, 50 batches a day a client, 20 a
  computer, 5 open at once a computer. A client's own (`tenants.limits`, h007) are only what
  staff changed -- whole numbers from 1 to a ceiling (100,000 files, 8 GiB, 10,000 a day, 50
  open); anything else is dropped, never trusted. A batch sent again with its manifest is never
  refused by a limit: it is the same batch.
- **An alert, even when refused.** A limit that refuses a client raises an alert (`alerts`,
  h007) in its own commit, so the refusal does not take the alert with it. A client's
  transaction may insert an alert about itself and read none (row-level security); staff read
  them all and mark them seen (who and when). The monitoring's own alerts join them (H-40).
- **A change at the hub says who may.** The staff API's first write: center's assertion now
  carries `may` -- the hub permissions the person holds, today only `hub.manage` (*Set clients'
  limits*, grantable). The staff process refuses a change whose assertion does not say it
  (403), and records it as an alert already seen, by whom. Center records `hub.limits_changed`
  in its audit trail too. Reads never need `may`.
- **On center**: the Hub page's *Clients* (each client's computers, batches, accounts, its
  limits -- changed in a dialog by a person with `hub.manage`) and *Alerts* (unseen first,
  marked seen with one press).


### D225 — Saba MoBeLa Desktop: the clients' program signs in in the browser, seals to a key it checks, sends through an outbox, and its window reaches nothing

*2026-11-24, H-23 and H-61 -- the spec's 6.2 on the client's side, built (`client-desktop/`).*

- **Its own program** (D187): Electron, its own folder and installer (`Saba MoBeLa Desktop`,
  `com.sabamobela.desktop`), no code of the team's program. It checks, seals, sends and shows;
  it opens no account and speaks no Telegram.
- **Sign-in in the browser** (D185, D186): the gateway's `device/authorize` for the project
  `saba_mobela` with PKCE (S256), a 43-character state and the installation key's thumbprint; a
  one-time listener on `127.0.0.1`; the code spent once at `device/token` with a DPoP proof.
  The installation key (Ed25519) is made on the PC and never leaves it. Refresh tokens rotate:
  one refresh in flight at a time, every caller waits for it; a refresh the website refuses ends
  the sign-in, a network failure does not. Proofs are dated by the server's clock (D218).
- **The intake key is checked, not trusted.** `GET /hub/v1/intake/key` answers the key, its id
  and the door's Ed25519 signature over `saba-intake-key/1\n{kid}\n{key}`; the program checks it
  against the hub's signing key **built into it** (`HUB_SIGNING_PUBLIC_KEY`, set at build time by
  `npm run configure`) before sealing a byte. A copy built without it sends nothing and says so.
- **One format on both sides.** `lib/seal.cjs` writes exactly what `app/hub/sealing.py` opens;
  `tests/fixtures/client_app/vectors.json` (test keys only) carries a file sealed by each side,
  and each side's tests open the other's.
- **Through an outbox.** Each batch is sealed into its own folder of the program's data folder
  -- ciphertext named `f00000.sealed`…, the manifest written last so a folder without one is half
  a batch and is thrown away -- then opened at the hub (the same id and manifest find the same
  batch), sent in 4 MiB pieces, resumed where the hub got to (it is asked, file by file, after a
  stop), committed, and deleted. A closed program, a dropped connection or a limit: the batch
  waits, sealed, and is sent the next time; the person may also let it go (*abandon*).
- **Problems by number, on this PC only.** The hub never learns a file's real name, so the
  program keeps each sent batch's numbers in order (the newest 300 batches) to show a refused
  file as the number it held.
- **The window reaches nothing.** Its page is served from `app://ui` with a policy that allows
  no connection; sandboxed, context-isolated, no Node; every permission, navigation, new window
  and web view refused; the default session cancels any http(s)/ws request. Every call is made
  by the main process, in a session of its own. The installation key and the sign-in are one
  file encrypted by Windows for this user (`safeStorage`); where that is unavailable nothing is
  written. An installed copy goes only to the addresses it was built with; a copy run from the
  source tree may be pointed at a local stand-in.
- **H-61:** the packaged program's fuses: no `RunAsNode`, no `NODE_OPTIONS`, no inspector
  arguments, only its own `app.asar`, cookie encryption on, no extra `file://` privileges. The
  asar's integrity check waits for code signing (H-60), which waits for the owner's
  certificate; no source maps exist to ship.
- **Tested** with Node alone (`npm test`, in the server's CI) against stand-ins of the hub and
  the gateway that check every proof; `npm run smoke` drives the real program's window in
  Electron end to end (sign in, choose, send, see).

### D226 — A client's deliveries are read by the website on the client's behalf, one signed read at a time

*2026-11-24, the website's HB-18 -- the client portal's* My deliveries.

- **The website asks; the hub decides what it may see.** `GET /hub/v1/tenant/deliveries` takes
  no program's token: a compact JWS the website signs for each read with the key it signs
  everything with (`typ` `tenant-read+jwt`, `iss` the website, `aud` the hub, at most two
  minutes, `scope` `deliveries.read`, `ten` the client's account -- the tenant, D188). The hub
  checks it with the key set it already fetches, as it checks the revocation batches (HB-15):
  no secret is shared (D184). Its `jti` is taken once, in the store the DPoP proofs use
  (prefix `tenant-read:`).
- **One tenant, read as that tenant.** The answer is the tenant's newest batches (at most 50)
  in the shape the clients' program reads, and its totals (batches, files, accepted, already
  there, refused, held, accounts held), read under row-level security as that tenant: a read
  for one client can show nobody else's. It reads; nothing at the hub changes.
- **On the website** (its HB-18): `GET /api/v1/deliveries` signs the read for the signed-in
  account only, follows no redirect, checks the answer's shape before passing it on and drops
  the hub's opaque file names; *My deliveries* in the client portal shows the figures and the
  batches, problems by their place in the batch (the program on the PC names them by number,
  D225).

### D227 — Leases: staff assign, the team's computer leases, the database allows one holder, a silent holder sends the account to review

*2026-11-24, H-30 and H-34 -- the spec's 6.4 and D190, built at the hub and on center.*

- **Assigned, then leased.** Staff with *Assign accounts* (`hub.assign`, grantable) give free
  accounts to one of the team's computers (an installation the hub has met), take them back
  (unless a lease is live) and settle the review queue -- through `hub-staff`, the assertion's
  `may` saying `hub.assign`, recorded at the hub (`assigned_by`) and in center's audit trail
  (`hub.assigned`, `hub.unassigned`, `hub.review_settled`).
- **One holder, said by the database.** `leases` (h008): the installation, its member and the
  session that asked; an expiry of ten minutes, renewed by every heartbeat (`heartbeat` names
  the leases held; `heartbeat.ok` says which were renewed and which were *lost*) or by
  `POST /hub/v1/leases/renew`; a **fencing number** from an identity column. A partial unique
  index allows one live lease per account whatever the code asks.
- **How a lease ends.** *Released* -- the account is free again, still assigned; *completed* --
  `done` or `gone`; *expired* -- the worker's sweep ends a lease past its expiry and puts the
  account in **review** ("its session may have been used"), and asking for that account ends it
  too; *revoked* -- a revocation from the website (installation or session) ends its leases,
  accounts to review. A result from a lease that had ended, or with another fencing number, is
  never applied: 409 `LEASE_ENDED`, the account to review.
- **The team's reach.** The team has no tenant and works its clients' accounts: the hub's lease
  functions ask as staff and name the calling installation in every statement. A client's
  program is refused (403) even if its token named the scope; the website gives the team's bound
  tokens `hub:assignments` (its HB-19).
- **On center** (H-34): the Hub page's *Accounts* (the inventory by state, client, holder and
  lease -- the last digits of a number, never the whole, never a file; pick and assign, take
  back) and *Assignments* (held now with time left, the review queue settled with one press, the
  last lease that ran out). *Activity* is the Event log; *Alerts* was H-24's.

### D228 — A leased account's file goes to its holder alone: ciphertext from the door, the data key sealed by the worker to that computer's own key

*2026-11-24, H-31 -- the spec's 6.4, step 4.*

- **A delivery key per team computer.** The team's program makes an X25519 key on its PC and
  registers the public half (`PUT /hub/v1/installations/me/delivery-key`), in a call its own
  DPoP proof signs: the key is that installation's. A new key has every live lease's key sealed
  again (the old ones are taken away at once).
- **The worker seals; the door serves.** The worker -- the only process with the master key
  (D223) -- unwraps each leased account's data key and seals it to the holder's delivery key in
  the intake's format (X25519, HKDF-SHA256, AES-256-GCM; the key named by its id), kept on the
  lease (`holder_key`, h009). The door, given the file store **read-only**, answers
  `GET /hub/v1/leases/{lease}/file` to the holder of a live lease alone: the stored ciphertext
  (`saba-file/1`) and the sealed data key; *PREPARING* until the worker has sealed it. The door
  never holds a key that opens anything.
- **Only while the lease lives.** Every way a lease ends takes the sealed key away, and the
  database refuses one on an ended lease (`ck_leases_holder_key_only_while_live`).

### D229 — The desktop works from the hub: leases taken by the minute, files opened with its own key and imported, results and the log sent back

*2026-11-24, H-32 -- the spec's 6.4 and 6.5 on the team's desktop.*

- **A switch, off by default.** *Work from the hub* (Site Settings, `TGSELL_WORK_FROM_THE_HUB`):
  never on the server copy (D219). A job (`hub_sync`, every minute, while the vault is open)
  does one turn; the address is `TGSELL_HUB_URL`.
- **Whose sign-in.** The token of a person signed in here with this computer's key (bound,
  D210) -- the hub refuses any other; refreshed as the keep-alive refreshes, one at a time.
- **A turn.** The delivery key (X25519, made here, sealed by Windows beside the installation
  key) is registered once; the leases held are renewed (HTTP every minute against a ten-minute
  lease); each assigned, free account is leased (ten a turn); each new lease's file is fetched,
  its key opened with this PC's delivery key and the file with it, and the account's files are
  handed to the importer in `deliveries/hub/<lease>/` as an `import_path` task, verified as
  every import is; the folder -- readable -- is removed once the import has read it.
- **Results.** An account sold here completes its lease *done*; one set aside as banned, dead,
  deleted or frozen completes it *gone* -- each with the lease's fencing number.
- **A lease the hub ended** (expired, revoked, `LEASE_ENDED`) is not worked here any more: its
  account is **held**, with the hub's reason, out of the sellable pool. Its files are kept for
  now: deleting a session copy cannot be undone, and the spec's *deleted when the lease ends* is
  left for the owner to confirm.
- **The outbox** (`hub_outbox`): events written here first, numbered from one, sent in order to
  `POST /hub/v1/events`, let go once the hub acknowledges them -- lease taken, account
  received, lease completed, lease lost; ids and states only, never a number in full or a secret.

### D230 — The kill switch: a computer, a client, or everything, thrown at the hub by staff with a reason

*2026-11-25, H-33 -- the spec's 6.7, the hub's own switch beside the website's revoke.*

- **One computer, or one client's computers.** Recorded as the website's revocations are -- a
  `revocations` row and the installation revoked, reason `stopped_at_the_hub` -- so the door
  refuses it from its next request, a live WebSocket hears `device.revoked` (sign out and wipe)
  at its next frame, and its leases end with their accounts in review. For good at the hub; the
  website's own revoke is still how its session family ends there.
- **Everything.** The `fleet_stopped` flag (`hub_flags`, h010): while on, the door refuses every
  program, the clients' and the team's alike (503 `STOPPED`, read at most every three seconds),
  handshakes included, and turned off the same way. Nothing is revoked by it.
- **Who.** `hub.stop` (*Stop computers*, grantable) in the assertion's `may`; a reason of three
  characters or more; each stop an alert already seen, by whom, and a line in center's audit
  trail (`hub.stopped`, `hub.client_stopped`, `hub.fleet_stopped`, `hub.fleet_started`).
- **On center**: the Hub overview's switch (a red bar while everything is stopped), a stop on
  each computer and each client, each asking why.
- **Not done here:** retiring the hosted copy (the server's own Telegram work) is a change to the
  live service and waits for the owner's word.

### D231 — The event log's daily anchors: written once at the hub, kept again on center, sent off the server when the owner says where

*2026-11-25, H-41 -- D192's "the day's last hash is copied off the server", built.*

- **At the hub.** The worker writes, for each finished UTC day, the last entry recorded before
  its midnight -- its place in the chain and its hash (`chain_anchors`, h011). The hub's role may
  add an anchor and nothing else: no update, no delete. The staff check (`/staff/events/verify`)
  now also checks every anchor against the log and names the first day one no longer holds;
  `/staff/anchors` lists them.
- **Kept again on center.** Every hour the server copy with the hub connected (`hub_anchor_copy`)
  copies each anchor into its own database, once (`hub_anchors`); what the hub says later for a
  day already kept is written beside the first copy, never over it, recorded in the audit trail
  (`hub.anchor_changed`), and the bell rings critical: the hub's log was rewritten after it was
  anchored -- which a rewrite of the hub's whole database cannot hide.
- **Off the server.** With `TGSELL_HUB_ANCHOR_WEBHOOK` set (HTTPS, a place the owner controls),
  each anchor is also posted there once. Unset, center's copy is the only one, and the Event log
  tab shows them for the owner to keep.

### D232 — The hub's alerts reach the owner's bell; daily aggregates and OpenTelemetry wait for the measurements and the stack

*2026-11-25, H-40 -- what is built and what is deliberately not.*

- **Alerts to the owner.** Every five minutes the server copy with the hub connected
  (`hub_alerts_check`) asks the hub how many alerts are unseen and which is newest, and keeps the
  answer; the bell reads that -- never the hub itself, since it is read on every poll -- and
  shows *The hub has N alerts nobody has seen*, opening the Hub's *Alerts*, until they are seen.
- **Daily aggregates: not yet.** Every Overview figure is counted from the tables as it is
  asked (indexed by day and tenant); D193's stage 1 says a precomputed table comes when a
  measurement says the counts are slow, not before.
- **OpenTelemetry: not yet.** It needs a monitoring stack the owner chooses (a collector and
  where its data lives); the hub and center already log structured events. When the stack
  exists, the exporter is configured by `OTEL_EXPORTER_OTLP_ENDPOINT`, not built into the log.

### D233 — The remote MCP server, first stage: on center, with the site's own API keys, the assistant's read-only tools

*2026-11-25, H-50 -- D194's server, built in two stages.*

- **Where.** `POST /api/v1/mcp` on center.sabamobela.com (the server copy alone), MCP's
  Streamable HTTP transport, protocol 2025-06-18: one JSON-RPC message per request and one JSON
  answer -- every tool is one quick read, so no stream (`GET` answers 405); notifications 202.
- **Who, now.** An API key of this site (D75) as `Authorization: Bearer`, allowed from another
  device for this route alone (`REMOTE_ROUTES`) and marked *asks only* (it changes nothing). A
  browser's cookie is refused; so is an `Origin` other than the site's.
- **What.** The assistant's lookups (D221): read-only, offered by the key's own permissions,
  answers cleaned of secrets and numbers masked, bounded. No tool changes anything or returns a
  file, a key or a secret.
- **Why two stages.** D194's resource server takes tokens from the website's OAuth -- which
  needs an authorisation server there (client registration, consent, an MCP audience). That is
  the second stage; the tools, the checks and the address do not change with it, only how the
  agent proves who it is for. The local stdio server (D110) stays for an agent on a PC.

### D234 — Files sent to center's /upload go into the hub, for the client the key is tied to

*2026-11-25, H-26 to H-29 -- the owner: a client who sends account files to
center.sabamobela.com/upload "will successfully upload in database and also the admin user can
pull the account files". Asked which, he chose: each key is tied to one client; the team's own
desktop imports go under one house owner (the next decision); connects are shared through the
hub (the one after).*

- **What was wrong.** Center had two stores of accounts. A client's own program sent to the hub
  (D222); a client with a key sent to center's `/upload` (D198, D205), where the files stayed on
  center's disk and in its SQLite. The hub knew nothing of the second, so nobody could be
  assigned those accounts and no desktop could lease them (D227, D228).
- **One store.** A delivery that arrives at `/upload` with a key is handed on to the hub by
  center's server and becomes a client's batch like any other: the same tables, worker, file
  store and leases. *Pulling* is the lease path that exists; no file is downloaded in a browser
  (D194 and D221 stand).
- **A key is tied to a client** (H-26): a tenant, which is the client's sabamobela.com account
  (D188). Staff choose it when they make the key. It is read from the key's own row, never from
  what a sender says; it is set once and not changed (D213's *never widened*); a key without one
  is refused at `/upload` until it is given one. This amends D75 and D213.
- **The hub's second door** (H-27): `app/hub/staff_intake.py`, on the staff process. Center
  signs the assertion it always did, with one permission that lets it write -- `hub.deliver`,
  which center gives its hand-off job and no person. The tenant is in the path, must be one the
  hub knows and has not suspended, and every step runs through `app/hub/intake.py`'s own
  functions as a `Sender` for that tenant: under row-level security as that tenant alone, so
  the database refuses a row for any other. Files arrive sealed to the intake key, as a
  program's do (D189); this door cannot open them. A client the hub has never met is made known
  first (`PUT /staff/tenants/{tenant}`, `hub.manage`), not by sending files.
- **What a batch says** (h012): `source` (`client` or `center`) and, for center's, `sender` --
  what center calls the key. A center batch names no computer and nobody signed in, because
  there was none; a client's names both, as before. Limits (D224) are the client's whichever
  way files come; the per-computer ones do not apply to center, which is counted against the
  batches it has open for that client.
- **What changes in earlier decisions.** D220: the staff process was read-only and held no
  volume; it now writes batches and mounts the intake volume, and holds the intake key's public
  half and no key that opens anything. D222: a client's program is no longer the only sender;
  it is still the only *program* that sends, and a team desktop is still refused there (that is
  the next decision). D188: a tenant may be named by center's assertion as well as by a token.
  D226: a client's *My deliveries* shows what center handed over for them too. D215 and D216:
  a delivery tied to a client is not accepted on Imports and does not import itself on center;
  it is sent to the hub (H-28, H-29).
- **What this trusts.** Center's key could always read every tenant at the hub; it can now
  write a batch into any tenant too. Row-level security and the fixed tie between key and
  client keep a mistake from crossing tenants. They do not contain a center that has been taken
  over, which could name any tenant: that is the price of center being the carrier, and why the
  staff process is on a network center alone shares with it.
- **The hand-off** (H-28). Center pairs the delivery's files as the importer does, splits them
  into parts, and for each part seals every account to the intake key and writes the sealed
  files and a batch id down **before** telling the hub -- sealing is random, so this is what
  makes a part sent again the same batch. When every part is committed center removes its own
  copy, plain and sealed, and keeps the manifest. The hub out of reach is waited for; what the
  hub refuses parks the delivery with the hub's sentence, for a person to send again.
- **Built:** H-26 to H-29, on `dev`. Deployed, a key that uploads and has no client is refused
  until staff give it one: each such key is to be given its client in *API keys* first.
- **Amended the same day, after an independent review of the unmerged change.**
  - *Center's copy outlives the commit.* It was removed as soon as every part was committed,
    when the hub held the files sealed and had opened none. The hub's worker throws away a
    file it refuses and never returns to a batch it gave up on, so both left accounts on
    neither machine. Now the files go only when the worker has finished every part and
    refused nothing. A part it gave up on parks the delivery, files still here, and *Send
    again* sends that part as a new batch. A refused file leaves the delivery *done* with its
    files kept and its card saying how many, until a person dismisses it. A delivery in the
    hub's hands is not dismissed from under it.
  - *The server image carries the seal.* Center seals with `app/hub/sealing.py`, and its
    image copied `app/server` alone: every test passed from the checkout, and the deployed
    server would have stopped at the first hand-off. The image now copies the hub's package
    marker and its seal, the desktop's bundle names it, and
    `tests/test_the_seal_goes_where_it_is_used.py` holds both, with what the seal imports.
  - *One delivery never stands in the way of the rest.* An archive that cannot be read (a
    password, a damaged member) is parked with what is wrong; before, it failed the pass
    every minute and nothing newer was ever reached.
  - A session's name is put as the hub reads one when it is sealed (`+90 537 ...` becomes its
    digits). Neither a client's program nor center adds to, commits or lets go the other's
    batch at the hub. A 422 parks. A batch that was let go before it was whole is sealed and
    sent again, never taken for committed. Center's *Hub -> Deliveries* reads a batch that
    names no computer.

### D235 — What a team member's desktop imports goes to the hub, under one house tenant

- **Date:** 2026-11-25
- **The owner asked** that when a team member imports account files with the desktop program,
  "the imports record and imports account files must be upload in the database", and chose
  *one house owner* for them. Until now a team desktop's stock existed on that desk alone: the
  hub knew nothing of it, and center could not see or move it.
- **The house** (h013, `app/hub/house.py`): one tenant whose `kind` is `house`. Every other
  tenant is a client's website account (D188); this one is nobody's. The hub draws its id at
  random the first time a team computer sends, and a partial unique index keeps it to one. No
  client's token names it and no read on a client's behalf can ask for it. It starts with
  limits for a team rather than for one client, and staff change them where they change any
  tenant's. Suspended, it takes nothing.
- **A team computer sends** (H-35). The website gives a bound team token `hub:intake
  hub:intake.read` (its HB-20). At the hub's intake a team token is a `Sender` for the house
  with `source` `team`, naming its computer and its person; the token names no tenant, so the
  hub says whose the files are. Every desktop sends for the one house, so a desktop reads,
  adds to and lets go only the batches its own installation sent.
- **One holder from the start.** The desktop that imported an account holds its session. An
  account the worker keeps from a team batch is therefore born **assigned to the sending
  installation**, by `import`: nobody is handed a second copy of a session that is in use on a
  desk unless staff take it off that desk first. The desktop's assignments say which batch and
  place each account came from, so it knows its own imports.
- **What changes in earlier decisions.** D222: a client's program is no longer the only
  program that sends. D234: "a team desktop is still refused there" ends here. D188: one
  tenant is not a client. D187 and D201: the team's scopes gain the two intake ones. D227: an
  account can be assigned by an import as well as by staff.
- **What this trusts.** Any signed-in team computer can write into the house; which member
  may import is the desktop's own permission (`imports.run`), which a token does not carry.
  The files are sealed on the desk to the intake key, as a client's are (D189).
- **It stays on its desk.** Staff neither give an imported account to another computer nor
  take it off the one that imported it (`leases.assign`, `unassign`), until that computer is
  signed out for good -- then what it held is theirs to place. Moving an account between two
  working desks needs the first to give it up, which is not built.
- **The desktop sends** (H-36, `services/hub_upload.py`). When an import ends, the accounts it
  added are written down as an upload -- never a duplicate, never one that came from the hub
  under a lease. The hub turn (every minute, vault open, somebody signed in with this
  computer's key) seals them here to the intake key and sends them in parts, by the same code
  center hands a client's delivery over with (`services/hub_sending.py`): a part's sealed
  files and batch id are written down before the hub is told, so a part sent again is the same
  batch. A session file is copied through SQLite's backup, so one Telethon has open is whole.
  The hub out of reach is waited for; so is a sign-in that does not carry the scope yet; what
  the hub refuses parks the upload, for a person to send again from Imports.
- **The import's record** is an event in the hub's log (`import.sent_to_hub`: the import, how
  many, which batches, the importer's own counts -- no number in full, D229), and each batch's
  note names the import. The per-number list of an import stays on the desk.
- **What became of them.** An account sold on the desk, or set aside as banned, dead, deleted
  or frozen, is said to the hub: the desk takes a lease on its own account and completes it at
  once (*done* or *gone*). No lease is held meanwhile, so a desk that is switched off for the
  night sends nothing to review. A desk that works from the hub passes its own imports by: it
  never fetches them back.
- **The switch:** *Send imports to the hub* (Site Settings, a desktop only), **on** -- the
  owner said *must*. Off, an import stays on the desk alone. *(Gone since **D257**: no switch,
  and what was imported before is caught up.)*
- **Limits, said plainly.** The intake key is taken from the hub over TLS and not checked
  against a key built into the desktop, as the clients' program checks it. Stock imported
  before this is not sent. What the desk changes later -- a cloud password, an exit -- is not
  sent again: the hub holds the files as they were imported.
- **Built:** H-35 to H-37 on `dev`, and the website's HB-20.
- **Amended the same day, after the review.** The hub turn commits what the leases' work
  wrote before the upload runs (they share a session, and the upload rolls back when it
  fails). An unexpected error while sending waits, longer each time, and never stops the
  turn. A part the hub's worker gave up on parks the upload instead of showing *at the hub*.
  An event's number is one more than any this computer has used: SQLite numbered a new row
  above the highest still in the table, the outbox is emptied as the hub acknowledges it, and
  every second record took a number the hub already held and was never sent.
- **And from the review's second half** (the desktop's sender, the hub's tenancy).
  - *A pass has its own time.* The hub turn is one task; while it sent a large import, nothing
    else of it ran, and the leases it renews last ten minutes. A pass now sends for three
    minutes and leaves the rest to the next turn, with nothing counted as failed; parts are
    200 accounts; a part that got through starts the waits over.
  - *A sign-in that runs out is renewed.* An access token lasts ten minutes. The hub's *this
    token has run out* is answered with a newer one and the same request again, and a sign-in
    refreshed at the start of a turn is committed before anything else is tried.
  - *A desk finds its own imports by batch.* The hub cut a computer's assignments at the 5,000
    oldest, in any state, and an import is assigned at birth and for good: past that, nothing
    newer was seen. The list is now what is still to be worked, and `GET /assignments?batch=`
    gives a desk its accounts of one batch. A result is committed account by account, so the
    database is not held locked across the network.
  - An account in review at the hub is asked about again in an hour, not given up. What the
    hub's worker had kept of a part before it gave up is still found after the part is sent
    again (the entry remembers the earlier batch). A part's state at the hand-over is always
    *received*: how it came out is asked for, with its counts. A number with no country
    (+888) is kept with none, where it failed the whole batch. Center's door puts no client's
    files in the house. Files left on center by a stop after the hub stored them are removed
    by the next pass.

### D236 — Account Lab is the site's page; the desktop app shows a person's details read-only

- **Date:** 2026-11-25
- **The owner asked**, after installing the Windows app: "in the exe TG Lab is in the sidebar,
  remove that in the desktop exe, keep the TG Lab page in center.sabamobela.com only", and "in
  the sidebar bottom keep only the logged-in user's information, read-only, user can't edit
  anything; keep edit, update, all those actions in center.sabamobela.com". Both ran against
  D219 (center manages, the desktop works) and V2b (Account Lab a PC's alone), so he was asked
  how before anything was built: Account Lab could not go to the site as it was, because every
  one of its launchers drives the PC it runs on. He chose **a web Account Lab on the site** and
  **a read-only menu that keeps signing out and the two locks**.
- **Account Lab, on the site.** `/tglab` is one of the site's pages (`onAServer.ts`), so a PC's
  rail, palette, `g l` and address leave it out, and the account drawer's *Open in Account Lab*
  follows. On the site it is what a server can do: the accounts with their filters, the number
  to copy, the login code the server reads from the account's own chat
  (`/accounts/{phone}/login-code`, `sell.run`), the 2FA password (`vault.reveal`, audited), the
  2FA recovery batch, and the account's drawer. The rail asks `sell.run` for it.
- **What it cannot be on the site.** Telegram Portable and Android behind the account's
  loopback exit (D94), ADB, scrcpy, the server's clipboard, the profile folder. A server has no
  desktop to open them on. A person signing in from their own Telegram does so from their own
  network, not the account's exit, and the page says so in a callout. The site sees only the
  hosted copy's own stock: accounts held on desktops or at the hub (D228, D234, D235) are not
  in it.
- **The launchers are kept, dormant.** The `/tglab` routes stay on the backend, refused on the
  server (`deps.pc_only("Account Lab")`), and are named in `api/callers.py` as *kept*; the
  client methods nothing calls are deleted. Bringing Account Lab back to a PC is the page and
  those methods, not a rebuild.
- **A person's details on a PC.** Name, username, email, phone and picture are read there and
  changed on the site: `deps.site_only`, the mirror of `pc_only`, refuses `PATCH /me` and the
  picture's `PUT` and `DELETE` on a PC in one sentence naming the site (a key is still refused
  first, at the door). The session carries `account_url`, center.sabamobela.com's My account.
  The rail's menu on a PC: name, role and email to read, *Manage on center.sabamobela.com* (the
  system's browser), *View my account*, *Login activity*, *Lock the screen*, *Lock the vault*,
  *Sign out*. My account on a PC draws the details as rows with the same link and no picture
  buttons. Device access, the screen PIN and the vault key card stay there: they are this PC's,
  and the site can reach none of them.
- **The address is not changed anywhere here.** A sign-in through Saba MoBeLa finds its person
  by email (`users.find_by_identifier`). Changed in My account or on the Users page, the next
  sign-in made a new member and left the owner's role and their copy of the vault key behind.
  `users.update_profile` refuses a change of address for anyone linked through the gateway
  (`center_linked_at`), on the site too, and both forms draw it read-only.
- **Not done, and the owner's to decide.** A change made at center.sabamobela.com's My account
  changes the site's own row only: nothing carries it to a PC, which takes the name from the
  gateway only while its own is empty (`services/auth.py`). Either every PC follows the Saba
  MoBeLa account's name at each sign-in, or the desktops read their people from the site; until
  one is chosen, the two can differ.
- **What changes in earlier decisions.** V2b and D219's table: Account Lab is the site's, not a
  PC's. D178 (the owner's menu of 2026-11-19): read-only on a PC. The hosted copy's retirement
  (D182, H-33) would now take Account Lab with it.

### D237 — The installed app keeps its own window; what is start.bat's stays start.bat's

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center and photographed the way in. The sign-in had
  Windows' title bar; right after it the window had none: no minimise, maximise or close, and
  nothing to drag it by. The page had asked the server to take the frame off (D124), as it does
  for `start.bat`'s Chromium window, and the server took the first visible Chromium window
  titled *Saba Center*: the installed app's own, which Electron makes with Windows' frame. The
  setup journey then drew no window button at all. After it, the top bar's one ×, *Stop Saba
  Center*, posted WM_CLOSE to that window and stopped the server under the shell, which said
  its service had exited unexpectedly, and the app said to start it again with `start.bat`,
  which the installed app does not have. The same title search can take a browser window
  instead: the browser sign-in's page (D210) is titled Saba Center and is in front at that
  moment. *Start with Administrator rights* and *Restart as Administrator* were `start.bat`'s
  too: the first changed nothing there, and the second always failed, naming `start.bat`.
- **Decided.** A PC is one of two places: started by `start.bat` from a copy of the code, or the
  installed app, which says so. `desktop/main.cjs` starts its server with
  `TGSELL_WINDOW_SHELL=electron` (`Settings.window_shell`, read as `installed_app`), and the
  session carries `installed_app` to the screens. In the installed app:
  - **The window is the shell's.** The window routes (`open`, `strip-frame`, `minimize`,
    `maximize`, `close`) are refused first, in one sentence (`deps.launcher_only`, 409,
    `installed_app.launcher_only`). The window service touches no window there and answers
    `own_frame`, `/stop` included, which stays the server's own. The page does not ask for the
    frame to come off, so it never draws its own ×: Windows' frame stays from the sign-in on,
    and its close is the shell's *Exit*.
  - ***Start with Administrator rights*** is read by `start.bat` alone: not listed, not changed,
    and always its default (`app_settings`, `launcher_only`).
  - ***Restart as Administrator*** is `start.bat elevated`: `can_elevate` is false, the route is
    refused, and Device access draws its first box alone. That box does not count the three
    Administrator capabilities among those *not working* (`deviceAccessWords.ts`, the second
    review): a person with standard rights read *On · 3 not working* with nothing saying which
    or why, though nothing in the installed app uses them and nothing there could give them.
  - The screens hold the three in `onAServer.ts` (LAUNCHER_ONLY): offered where `start.bat`
    started the app, and nowhere else. The types refuse a question about one of them that does
    not say whether this is the installed app.
- **A `start.bat` server on the same PC leaves the installed app's window alone too** (the
  second review, 2026-11-25). Its search took the first visible Chromium window whose title
  held *Saba Center*: the installed app's, open beside it or minimised, since Electron's window
  is Chromium's class and titled from the page; or a browser's own window, which names itself
  after the page, such as the browser sign-in's *Saba Center - Google Chrome*, in front when
  the page asks for the frame to come off. That one lost its caption, and `start.bat`'s window,
  which kept Windows' own, drew its × as well, which closed the sign-in's window as it stopped
  the server. `services/window.find_app_window` now takes a window titled exactly as the page
  is, as Chromium's app mode titles `start.bat`'s and no browser titles its own, or by its
  address before the page has a title; and it passes over one whose program is
  `Saba Center.exe` (or `electron.exe`, the shell run from its source). By the program's name,
  not by the process `start.bat` started: a second Chromium hands its address to the one
  already open and exits, and the window is the first one's. Where Windows does not name the
  program, the window is taken to be `start.bat`'s, as every window was, and the log says so
  (`window.program_unknown`, install review, second round): a lookup that stopped working
  would otherwise take the installed app's title bar off again with nothing to show why.
- **Started by `start.bat`, nothing else changes**, and
  `tests/test_the_installed_app_keeps_its_own_window.py` holds both halves, on Linux, with
  stand-ins for Windows' answers. The lookup itself (`_program_of`, `_chromium_windows`) is
  held on Windows by `tests/test_a_window_s_program_on_windows.py`, on windows it makes of
  Chromium's class and another, which the tag build runs on its Windows runner and anywhere
  else is skipped (install review, second round: it had been run only against stand-ins).
- **What changes in earlier decisions.** D124 is `start.bat`'s window alone: the installed app
  has Windows' close and no other. V2b's two places are three.
- **Not done, and the owner's to decide.** One header in the installed app, the top bar as the
  title bar with Windows' buttons drawn over it (`titleBarStyle: "hidden"` with
  `titleBarOverlay`, and drag regions on the journey's header and the top bar), is a design
  choice and not this fix. A restart as Administrator from inside the installed app would be
  the shell's to build; it runs with the rights Windows started it with.

### D238 — A stop is asked for and recorded as one; nothing a stopped server leaves can block a start

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center and asked for a deep review of the way in.
  Three findings were about stopping (install review: startup A2 and A11, installer A7).
  - **An Exit could keep the app from ever starting again.** `serve` refuses to run beside
    another server on the same data folder, and it decided that from `serve.lock`, a file
    holding the pid of the server that wrote it: a pid that was alive meant a server that was
    running. The installed app ended its server outright as it closed (`kill()`, which on
    Windows is `TerminateProcess`), so no `finally` ran and the file stayed behind at every
    Exit. Windows hands pids out again. Once that one belonged to any running program, a
    browser's tab or an updater, every start ran its migrations and exited 1, and the window
    said only *exited unexpectedly (code 1)*, for as long as that program ran.
  - **Windows ending the session wrote no mark.** The window wrote `worker.stop-asked` (D105)
    only in `before-quit`, which Electron does not emit when Windows shuts down, restarts or
    signs out. A job running at an overnight update's restart counted as a crash, and on its
    last try was filed dead.
  - **An installer run over an open copy** said only that the app *is running*, ended it with
    Stop-Process, and wrote no mark either.
- **Decided.**
  - **The lock is the system's** (`cli._single_instance`). `serve.lock` is held open under the
    operating system's own file lock while the server runs: `msvcrt.locking` on a byte past the
    pid on Windows, whose locks are mandatory and would otherwise keep a second start from
    reading the pid, and `flock` elsewhere. The byte is a gigabyte in, where SQLite keeps its
    own (install review, second pass): Windows checks the range a read asks for against the
    locks before it trims it to the file's end, and at 1024 a copy of the data folder asking
    for a megabyte from the start could be refused while the server ran. The tag build reads a
    running server's file whole on Windows. The system drops the lock when the process ends,
    however it ends. The pid is still written, for the message, and nothing else reads it. The
    file is never made exclusively and never removed, so it cannot be removed between another
    start opening it and locking it.
  - **Closing the app stops its server the way Ctrl+C does** (`desktop/stop.cjs`). The window
    writes the mark, hides, asks `POST /api/v1/system/shutdown` (this machine only, with the
    app's CSRF header; named in `callers.py` as the launcher's) and waits up to sixteen seconds:
    the server's own stop is five for requests still open and then ten for the worker
    (`main.WORKER_STOP_SECONDS`), inside which a running task has its eight, and a second more
    is for the process to end. Twelve, as first decided, covered the eight only when no request
    was open (install review, second pass). Only a server that cannot be asked, or is still
    running then, is ended outright, and that is waited for too. Not
    `/system/window/stop`, which is `start.bat`'s: it closes a window, and ends the process two
    and a half seconds after it asks, whatever is still running. A start while the app is still
    closing opens it again once it has gone (`app.relaunch`), rather than the click being lost.
  - **Windows ending the session** closes the app the same way. Every window's `session-end`
    quits, which runs `before-quit` at once, and the mark is written before anything waits:
    once the session ends, Windows may end the process at any moment. Not on
    `query-session-end`, when Windows only asks: the session may still go on, and a mark left by
    a stop that never came would forgive the next real crash.
  - **Installing over an open copy** (`desktop/build/installer.nsh`, which defines
    electron-builder's `customCheckAppRunning`). The box says installing closes the app and that
    background work stops: an import or a clear carries on at the next start, and a selling run
    is not started again by itself (D150). It says that Cancel leaves the app open and installs
    nothing, which is what it does, as electron-builder checks first, before anything is put in
    (install review, second pass). The copy is closed with electron-builder's own loop, and only
    once it is closed is the mark written, into `%LOCALAPPDATA%\TG Sell Automations\data` when
    that folder is there. And only for a server that was still running, as the window's mark is
    (install review, second pass): after the box and before it closes anything, the installer
    looks for `resources\backend\tgsell-backend.exe` under the program, with PowerShell or
    tasklist as electron-builder looks for the app. It used to write the mark whenever it closed
    anything, so a person who met *Saba Center stopped* and ran the installer to put it right
    had that crash forgiven, and on its last try the task that brought the server down was
    handed out again. The uninstaller says the same for an uninstall. The boxes are English, as
    the whole installer is (D241).
  - **What was compiled, and where** (install review, second pass: this said it compiled under
    `-WX` "as electron-builder runs it", which no build here did). Only on Linux, where the
    change was made. First a harness: the include with electron-builder's
    `allowOnlyOneInstallerInstance.nsh` and `getProcessInfo.nsh` and a stand-in for `isUpdated`,
    under the system's makensis 3.09 with `-WX`. Since the second pass, electron-builder
    26.15.3's own NSIS target run up to makensis, against a stand-in app and stand-in plugin
    DLLs: the scripts it generates for both passes, UAC, the install-mode page and the assisted
    pages among them, compile under the system's makensis 3.09 with `-WX` and no warning.
    Neither is electron-builder's own NSIS, and nothing so built can run. The first real compile
    is the Windows build's `npm run package` (`windows-desktop.yml`), which a tag or a run by
    hand starts; a tag publishes nothing unless that build has passed.
- **Held by** `tests/test_a_stale_lock_never_blocks_a_start.py`,
  `tests/test_closing_the_app_stops_its_server.py` and `desktop/stop.test.cjs`, which
  `scripts/build_installer.py` runs with `port.test.cjs`. The suite runs on Linux, where the
  lock is `flock`, so the tag build runs the lock's file on its Windows runner as well, before
  PyInstaller (install review, second pass): until then the Windows branch had been tried only
  against a stand-in that enforces nothing, and the test that ends a server outright sent a
  SIGKILL, which Windows does not have; it ends it with `kill()` now, `TerminateProcess` there.
- **How the quit is wired is run by a test** (install review, second pass). It was in
  `main.cjs`, where tests could only read its text: a handler that left `serverStopped` unset
  (a quit prevented for ever), that wrote the mark after an await, or that started the app
  again outside a quit would have passed them. It is `desktop/quit.cjs` now, with no Electron in
  it: `before-quit`, every window's `session-end`, the last window closing and a second start
  while it closes, with the app, the windows, the server, the mark and the stop handed in.
  `desktop/quit.test.cjs` runs it against stand-ins that quit as Electron does: the mark before
  the stop and before anything is awaited, one stop however often the quit is asked, the quit
  that goes through once the server has stopped or its stop failed, no mark for a server that
  died by itself, and one relaunch while it closes. `desktop/main.test.cjs` loads `main.cjs`
  itself against a stand-in Electron and runs an Exit through it, to the mark and the server's
  own stop.
- **What changes in earlier decisions.** D105: besides the worker's own stop, the mark is
  written by the window on every close it is asked for, the session's end included, and by the
  installer. `docs/TODO.md`'s *`serve.lock` refuses a restart for a few seconds after a hard
  stop* is answered by the same lock: it goes when the process does.
- **Left as it was.**
  - The installer still ends an open copy outright, as electron-builder does, rather than
    through the app's own Exit. A copy from before this change could not be asked to close
    itself, and the first update made with this installer is made over such a copy. The mark
    makes the stop count as asked for.
  - The lock is given up when the server stops serving, as the file was removed then. REVIEW
    2026-11-01 §5.5, lane threads still working after that, is left as recorded there.
  - A server from before this change holds no system lock, so a newer one started beside it by
    hand would not see it. `start.bat` stops the running server before it starts a newer one,
    and the installer closes the app first.
  - If Windows ends the server before the window hears the session end, that stop still counts
    as a crash: there is nothing left to write the mark for it.
  - **An install for all users closes an open copy without the box, and its mark can miss**
    (install review, second pass). Started without administrator rights, as a person starts it,
    the installer hands that install to an elevated copy of itself that UAC starts, and
    electron-builder checks for an open copy only outside such a copy, so the check above never
    runs there. The open copy is closed all the same, by the installed copy's own uninstaller,
    which an update runs silently with `--updated` before it puts the new program in. One built
    with this include closes it without a box and writes the mark, but into the `LOCALAPPDATA`
    of the account that was elevated, which is this Windows user's own only when this user is
    the administrator who said yes; an older one ends it as electron-builder does, with no mark.
    And only if the open copy's server was still running and that account has a data folder.
    Where PowerShell may not run, both looks are `tasklist`'s: by the program's name, for the
    account that asks. So a copy another Windows user runs is not found by the elevated
    uninstaller and is not closed, and a second backend of the same user counts as this one's.
    Since D241 the installer installs for all users only over a copy for all users when the
    person chooses that again, or with `/allusers`. Closing the app from the first, unelevated
    copy of the installer, before it asks for elevation, would change electron-builder's
    install-mode page, and nobody here can try that on Windows.
  - A refusal still exits 1. Its own exit code, and the window saying why its server did not
    start, are startup A3's, which is about exactly that.

### D239 — A start that cannot finish says why and what can be done; the port stays put

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center and asked for a deep review of the way in.
  Six of its findings were about a start: what the window says while it waits, what it says
  when the start fails, and what a start leaves behind (install review: startup A3, A6, A8, A9
  and A10, installer A10).
  - **The remembered port came from Windows' dynamic range** (A10). The window keeps one port
    from start to start (2026-11-19), because a browser files what a person chose under the
    page's address. The first port was Windows' answer to "any free port", from 49152 up, where
    Hyper-V, WSL2 and Docker reserve blocks that can move at each boot. Once that port was
    refused the window took another, and the theme, the folded rail, each table's columns, the
    read notices, the tour and the *Keep me signed in* tick were all forgotten.
  - **A start that failed said a code, and left nothing to read** (A3). The window started its
    server with `stdio: "ignore"`, and uvicorn said its own lines on the console alone, so a
    part missing or blocked, a migration that failed, the port taken or a start that raised
    reached neither a file nor the person. The window said *exited unexpectedly (code 1)*
    under *Saba Center stopped*, about an app that had never started, and closed.
  - **The installed app wrote a second log into its program folder** (A6, installer A10):
    `run.logs`, placed three folders above the module, which in PyInstaller's bundle is
    `_internal`.
  - **The startup window said *Starting…* and nothing else** for up to two minutes, and a second
    click on the shortcut in that time did nothing (A9, the owner's photo 2): the running copy
    brought its main window forward, and there was none yet.
  - **Nothing in the app showed where its data and its log were** (A8). Diagnostics named the
    backup folder alone, though `/health` already sent the data folder, and no route opened the
    log folder: a person asked for a log had to know the path by heart, and a search for *Saba
    Center* found only the program's folder.
- **Decided.**
  - **A port is looked for in a band of the app's own, 18765 to 18864, in order** (`port.cjs`,
    BAND), below the dynamic range. The remembered port is still asked for first, wherever it
    is, so an installed copy keeps its address while that port is free; only when it is not is
    the band tried, and only when the whole band is taken is Windows asked for any free port.
    Whichever is chosen is remembered. 18765 is the port `start.bat`'s 8765 with a 1 before it,
    and two copies side by side, one per Windows user, take two ports of the band.
  - **The server's console is kept** in `data\logs\backend-console.log`, the start before as
    `.1`, for what never reaches `app.jsonl` (`startup.cjs`). PYTHONUNBUFFERED and
    PYTHONFAULTHANDLER would do nothing there: PyInstaller starts the bundle's Python isolated
    from the environment. The bundle's entry point turns both on itself, before the app is
    imported (`desktop_backend.py`). A file that cannot be made is said as that, with the file
    and Windows' reason for it (EACCES and the like), and not as a server that wrote nothing,
    which guessed at an antivirus (second pass).
  - **A start that does not finish says why, and what can be done.** One sentence for each way
    it fails: a part missing (ENOENT) or blocked (EPERM, EACCES, UNKNOWN, which Node throws
    rather than reports), most often by an antivirus on a new install; the service stopping
    while it started, with its code; no answer in two minutes; and a service that answers its
    health with an error for fifteen seconds, with the status, pointed at `app.jsonl`, where a
    request that raised is logged (`launch.askHealth`, second pass: it had been waited on for
    two minutes and said as one that had not answered). With the console's last fifteen
    lines and where the logs are, under *Saba Center could not start*; *Saba Center stopped* is
    kept for a service that stops while the app is open. The buttons are *Open log folder*,
    which opens it and asks again, *Try again* (`app.relaunch`) and *Close*, both through the
    app's own quit, so a service still running is stopped first (D238). A service still running
    after two minutes may be migrating or being scanned, so *Keep waiting* is first there, and
    the wait goes on in the startup window. Esc and closing the box keep waiting there
    too, and the dialog says that *Try again* and *Close* stop it where it is, which may be
    part-way through updating its data (second pass): a key is not the way to stop a migration.
  - **What a start said is written down** in `data\logs\desktop.log`, beside the console's
    file (`startup.writeDown`, second pass): when, how it ended (its kind, with Windows' code
    and the program, the server's code, or the error), and the title, message and detail the
    person was shown, indented under that line. A service blocked before it ran, a start that
    failed before there was a service and one that never answered had left nothing on disk: the
    console's file begins empty at each start, and `app.jsonl` is the service's. Past 256 KB it
    is moved aside as `.1`, as the console keeps the start before.
  - **uvicorn's lines about the server reach `app.jsonl`** (`serving.log_config`): its logger
    keeps its own console handler and hands its lines on as well. A file keeps what it says
    about the server's own life, phone numbers masked as on every line of the log
    (`ServerLinesOnly`); what it says about one request stays out, as a request that raised is
    logged already, scrubbed (`api.unhandled`). A migration that fails is logged too
    (`schema.upgrade_failed`).
  - **In the installed app the console carries no second copy of the log**, and no access
    lines: it is a file nobody watches, and it would have grown for as long as the app ran,
    with the phone numbers some addresses carry unmasked. Started by `start.bat`, the console
    is as it was. What nothing caught, in the main thread or another (an upgrade that failed in
    `cli.main` among it), is masked on its way there by the bundle's entry point, which sets
    `sys.excepthook` and `threading.excepthook` before the app is imported (second pass: only
    uvicorn's lines had been, though the app's log masked the same failure and the dialog shows
    those lines). So are, since 2026-12-26, the two things Python reports there by itself: an
    error while an object is cleaned up (`sys.unraisablehook`), and a log line that could not be
    written (`logging.Handler.handleError`), whose raw arguments are no longer printed at all.
    Two things reach it unmasked, and say so: faulthandler's dump of a crash,
    which the runtime writes itself and which names files, lines and functions, not what they
    held; and a traceback from before the app could be loaded, when there is nothing to mask
    with, which is about the code.
  - **`run.logs` is a copy of the code's alone**: not when PyInstaller has set `sys.frozen`
    (rather than when `TGSELL_DATA_DIR` is unset, which the Docker image sets too), and with one
    banner a start.
  - **The startup window says what it waits for** (`splashLine`): *Starting the local
    service…*; after fifteen seconds that it still is, or on a first start (no `app.db` yet)
    *First start: preparing the database…*; after a minute that an antivirus scanning the new
    files can slow the first start after an install or an update. It runs no script, so a new
    line is a new data: page. The bar its stylesheet still described, with no element, is gone:
    the moving mark is the loader (D121). Opening the app again while it starts brings that
    window forward, and with it a failed start's question: the question is modal to the
    startup window, which stays on screen under it, its mark still, saying the question's first
    sentence (second pass). Hidden for the question, as it was at first, the question stood
    alone, could sit behind other windows, and a second click brought nothing forward.
  - **Diagnostics shows the data folder and the log folder**, each to copy (`/health` sends
    `logs_dir` beside `data_dir`), **and on a PC opens the log folder** with `app.jsonl` chosen:
    `POST /system/logs/open-folder`, a person's (an API key is refused), this machine's, and a
    PC's (`pc_only`, *Showing a folder*). It takes no path from the request; it opens the app's
    own folder, the argument `/imports/{id}/open-folder` makes. A folder it cannot show is a
    sentence the toast shows, `logs.folder_not_shown`, with Windows' reason and the path, and its
    answer is the path alone (second pass: that was an unhandled 500, and an `opened` that could
    only be true). The startup dialogs name the same folder. The data folder keeps its old name,
    *TG Sell Automations* (D116).
- **The start is run by a test, not only read** (install review, second pass). Starting the
  server, the wait, the question and what each answer does, and a second start's bringing a
  window forward were in `main.cjs`, where tests matched its text. They are
  `desktop/launch.cjs` now, with no Electron in it: `spawn`, the dialog, the app and the
  windows are handed in. `desktop/launch.test.cjs` starts real processes where how Node reports
  them is the point (a program that is not there is an `error` with no pid and an exit code
  below 0, which holds up no quit; one that ends early ends the wait with its code), and runs
  the rest against stand-ins: a program Windows will not start (EPERM, UNKNOWN), a timeout,
  *Keep waiting* and then an answer, *Try again* and *Close*, a start that fails before any
  server, a question that cannot be asked (the app closes rather than stay open asking
  nothing), and a second start while it starts, while it asks, and once it is open.
  `desktop/main.test.cjs` loads `main.cjs` against a stand-in Electron, with the packaged app's
  resources in a folder of its own: a server that is not there is said as missing over the
  startup window, which a second start brings forward with the question, and *Close* quits at
  once with no mark; a stand-in server that answers is started with the
  environment the window gives it and opens the window at the port written down (not on
  Windows, which runs no script by its name). The release gate runs the window's tests too
  (`ci.yml`), so a change that breaks them is found at its merge rather than at the next tag;
  and every module the window packs is loaded by one of them, since `node --check main.cjs`
  reads that file alone.
- **Held by** `desktop/port.test.cjs` and `desktop/startup.test.cjs`, which
  `scripts/build_installer.py` runs; `tests/test_a_start_that_fails_says_why.py`, with uvicorn
  run for real; `tests/test_the_installed_app_logs_only_into_its_data_folder.py`;
  `tests/test_the_startup_window_says_what_it_waits_for.py`;
  `tests/test_a_pc_shows_where_its_logs_are.py`, and the server copy's refusal in
  `tests/test_the_windows_parts_on_a_server.py`.
- **What changes in earlier decisions.** D238 left the window saying why its server did not
  start to this: the refusal of a second server on the same data is among the lines a failed
  start shows. In the installed app it is the reason itself since the second pass: the server
  that holds the lock there is the app's own, left running without its window when Saba Center
  was ended in Task Manager or crashed (the window opens once, and start.bat keeps its data
  elsewhere). Its refusal is a refusal line, `serve.already_running`, exit 2, which the window
  shows as the reason: end `tgsell-backend.exe` in Task Manager, on its Details tab, or restart
  Windows, then open Saba Center again. start.bat's words, to close the other window, had no
  window to point to there, and an antivirus was guessed at beside them; started by start.bat
  the refusal is as it was. D121's startup window stays, not closed, under a failed start's question, its
  mark still; at first it was hidden, until the second pass.

### D240 — The installed window is closed off as the clients' program is, and named as its shortcuts name it

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center and asked for a deep review of the way in.
  Four findings were about the installed window itself (install review: startup A7, installer
  A12, A8 and A6). The clients' program had been closed off a day before (D225, H-61); the
  team's, which holds the signed-in session, had not.
  - **Electron's own menu, with its developer tools** (A7, A12). The window set no menu, so
    Electron put in its own, *File, Edit, View, Window*, hidden until Alt was pressed: *Reload*
    on Ctrl+R and Ctrl+Shift+R, *Toggle Developer Tools* on Ctrl+Shift+I, all working in the
    installed app, over the page that holds the signed-in session.
  - **A redirect was followed anywhere** (A7). Only a link was held to the app's own address.
    Help's *API reference* opened the PC's `/api/docs` in a window of the app's, and on a PC
    that sends whoever asks to center.sabamobela.com's (SP-02, D219): an app window at center,
    which refused it, as nobody is signed in to center in that window.
  - **Every permission a page asked for was given** (A12), Electron's default: the camera and
    the microphone, the PC's location, notifications.
  - **The program was packed with Electron's fuses as Electron ships them** (A12, A7):
    `ELECTRON_RUN_AS_NODE` made `Saba Center.exe` a plain Node that ran whatever it was given,
    `NODE_OPTIONS` and `--inspect` loaded code into it or attached to it, and the cookies, the
    kept sign-in's among them (D208), were written to disk unencrypted.
  - **The window was not the program its shortcuts name** (A8). The installer gives the
    Start-menu and desktop shortcuts the Electron `appId`, `com.tgsell.automations`, as their
    AppUserModelID, by which Windows puts a running window under a taskbar pin; the window took
    no ID, so Saba Center opened from a pin showed a second button beside it. Renaming the
    `appId` to match the visible names was no answer: the installer files an install under a
    key made of it (`0c17b599-1635-5fd7-9f14-6663eae769ca`), and the next installer would not
    find the copy it replaces.
  - **The shortcuts called the program its installer** (A6). The package's description,
    *Windows desktop installer for Saba Center*, is what the Start-menu and desktop shortcuts
    show when the pointer rests on them, and the comment on the app's entry in Programs and
    Features.
- **Decided.**
  - **No menu** (`Menu.setApplicationMenu(null)`), before the first window. Copy, cut, paste,
    undo and select-all in a field are Chromium's own on Windows and stay.
  - **The zoom keys are the window's own** (install review, second pass). Electron's were its
    menu's roles, so they went with it, and Ctrl and the wheel do not zoom a page by
    themselves. A `before-input-event` handler on every page takes Ctrl+Plus, Ctrl+Minus (and
    the number pad's) and Ctrl+0, and does what the roles did, half a zoom level a press, within
    Chromium's own 25 % to 500 % (`desktop/zoom.cjs`). Nothing else of the menu comes back, and
    a page never sees a key the window took. A hidden menu with only the zoom roles was the
    other way, and was not taken: on Windows a menu bar hidden with `autoHideMenuBar` comes back
    on Alt.
  - **No developer tools in the installed app**: each window's `devTools` is
    `!app.isPackaged`, which keeps them from being opened on its pages, by a key or by
    `openDevTools`. Run from its source (`npm start`), they are allowed.
  - **No debugger from outside** (install review, second pass). `devTools` does not reach a
    debugger that attaches over Chromium's DevTools protocol, and no fuse covers the switches
    that open it: `Saba Center.exe --remote-debugging-port=9222`, or `--remote-debugging-pipe`,
    let anything on the PC attach to the page that holds the signed-in session and read its
    cookies. The installed app takes both switches off its command line before Electron reads
    them (`guard.closeTheDebuggersDoor`, first in `main.cjs`). Electron starts that handler as
    its message loop starts, after the app's own script has run, which is how a switch the
    script appends takes effect; this is read from Electron's sources and documents, not yet
    seen on a Windows build. Run from its source, the switches are left alone.
  - **A redirect is held to the rule a link is** (`will-redirect`). One that leaves the app's
    address is refused, and its address handed to the person's browser, only as http or https,
    by the one function a window asked for goes through (`handToTheBrowser`). No page may hold
    another in a `<webview>` (`will-attach-webview`).
  - **Help's *API reference* opens center's on a PC, directly**: the session names it
    (`api_reference_url`, made of the sign-in server's address as `account_url` is), and the
    installed app hands it to the browser. The PC's own `/api/docs` still sends a program
    there; the site's Help opens its own. Since the second pass of the review the PC's redirect
    is made by the same function as the session's address, so the two cannot differ, and where
    that address may not be used neither is offered: Help has no *API reference* item, and the
    PC's `/api/docs` answers 404 saying why. Help fell back to the PC's own `/api/docs` there,
    which in the installed app opened a window the app then refused to take to center, left
    empty (`onAServer.apiReferenceHere`).
  - **A browser not signed in to center is sent to sign in, and then on to the reference**
    (install review, second pass). Center's reference is read by somebody signed in there
    (D125), and the browser Help opens it in may never have been: it was answered with a bare
    401 in JSON, *The vault is locked*, so the refusal the app window showed had only moved to
    the browser. A request for `/api/docs` with no session that asks for a page (`Accept`
    names `text/html`) is answered with a 303 to `/?then=api-reference`; a program is still
    told in JSON. The gate keeps the wish for the tab in session storage, as the hand-off
    (D128) leaves the site and comes back to `/` alone, and once the person is in it goes to
    `/api/docs`, from a closed list (`afterSignIn.ts`). Not before (`pageToGoOnTo`, which the
    gate asks): gone to while still signed out, center would send the browser to sign in again
    and the gate would keep the wish again, a loop. A browser that will not keep it signs in
    and stays on the dashboard.
  - **A page may write to the clipboard and is given nothing else** (`whatAPageMayUse`), at the
    app's own address only: every copy button writes there, the recovery key's among them. The
    one rule answers both the check a page makes first and the request it makes when the check
    says no, since a check that says yes is used without asking.
  - **The clients' program's fuses, flipped by its code** (`desktop/scripts/after-pack.cjs`,
    electron-builder's `afterPack`, with `@electron/fuses` pinned as the clients' program pins
    it): no `RunAsNode`, no `NODE_OPTIONS`, no inspector arguments, only its own `app.asar`
    (`asar` is now said in `package.json`, where it was the default), cookie encryption on, no
    extra `file://` privileges. The code under the hook's comment is the clients' program's,
    line for line. A cookie an earlier build wrote is still read and is encrypted when next
    written, so a kept sign-in outlives the update.
  - **The window takes the shortcuts' AppUserModelID**, `app.setAppUserModelId` with the
    `appId`, on Windows, before anything else starts. electron-builder leaves `build` out of the
    `package.json` it packs, so `main.cjs` names the `appId` itself and a test holds the two
    equal. The `appId` stays as D116 kept it; should it change, `nsis.guid` keeps the old key
    (`docs/DESKTOP_BUILD.md`).
  - **The description says what the program is**: *Saba Center, the Saba MoBeLa team's selling
    desk*. The installer's own file description is the same text, and reads as well there.
- **Held by** `tests/test_the_installer_is_built_the_same_way_twice.py` (the window's guards
  wired to every way a page has out, its menu and developer tools, what a page may use; the
  hook, its package and the clients' program's code held together; the window's ID and the
  `appId`, and the key an install is filed under; what the shortcuts say) and
  `tests/test_a_pc_opens_centers_api_reference.py`. The rules themselves, where a page may go,
  what may go to the browser and what a page may use, are `desktop/guard.cjs`, and
  `desktop/guard.test.cjs` runs them on addresses and permissions, those they must refuse among
  them (install review, second pass: a test that held their lines alone passed a rewrite that
  kept the lines). `desktop/after-pack.test.cjs` runs the hook against a fuse wire, and
  `scripts/build_installer.py` runs it after `npm ci`, as it needs `@electron/fuses` (without
  it the test is skipped and says why). Since the second pass of the review both builds also
  read the fuses back from the program that ships, `release/win-unpacked/Saba Center.exe`,
  before they start it (`prove_the_fuses`, the workflow's `--prove-window`), and stop on any of
  the six not as the hook flips it: the hook's test runs it on a stand-in, and nothing had read
  the shipped program's own wire.
- **What changes in earlier decisions.** D225's fuses are the team's program's too, flipped by
  the same code. D116 kept the `appId` as one of the names that point at what exists; what it
  points at is the key the next installer finds an install by, and it is the window's ID now.
  And the other way since the review's second pass: the clients' program (D225) had A8's fault
  too, its shortcuts stamped with `com.sabamobela.desktop` and its window taking no ID, so a
  pinned Saba MoBeLa Desktop showed a second button. It takes its own `appId` now, the same way,
  on Windows and before its one-copy lock, held equal to its `package.json` by
  `client-desktop/test/window.test.cjs`.
- **Cost.** Run from its source, the developer tools are allowed but no key opens them. Cookie
  encryption has no way back: a copy from an earlier installer run over this one, or this one
  with the fuse off again, reads the encrypted cookies as none, and the kept sign-in is asked
  for anew.
- **Left as it was.** The asar's integrity check at start
  (`EnableEmbeddedAsarIntegrityValidation`) waits for code signing (H-60), as the clients'
  program's does: without a signature, whoever can change the asar can change its hash too.

### D241 — The installer and the uninstaller are Saba Center's, and look after the data

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center, photographed the way in and asked for a
  deep review. Some of its findings were about the installer and the uninstaller themselves,
  and what they and an update do with the data (install review, installer A2, A5, A1 and A11).
  - **NSIS's own pictures** (A2, the owner's photo 1). electron-builder found no picture of the
    app's for the installer's pages and showed NSIS's: a blue panel with a laptop and an arrow
    beside *Completing Saba Center Setup*, and on the uninstaller's first and last pages. Only
    the title bar's icon was the app's.
  - **A first question nobody could answer** (A5). With `perMachine` false, the installer still
    opened on *Choose Installation Options*: *Anyone who uses this computer (all users)* or
    *Only for me*. All users brought a UAC prompt naming an unknown publisher and an install in
    Program Files, and gained nothing: each Windows user's data, sign-in and vault are their own
    under `%LOCALAPPDATA%` either way.
  - **An uninstall left the data and said nothing** (A1). The uninstaller removed the program
    and said *Saba Center has been uninstalled from your computer*. The data folder stayed as
    it was: the database, the vault with the Telegram accounts' session files, which sign
    straight into the accounts, the backups, the logs and the kept sign-in. Keeping it was
    deliberate, as the guide said, and is what lets an update or a reinstall open the vault;
    saying nothing was the fault. electron-builder's `deleteAppDataOnUninstall` deletes
    `%APPDATA%\Saba Center` and `%APPDATA%\tg-sell-automations-desktop`, never
    `%LOCALAPPDATA%\TG Sell Automations`.
  - **An update migrated the only copy, and an older build over newer data stopped with a
    code** (A11). The first start after an update runs the new migrations on the database,
    and nothing kept a copy first; a scheduled backup needs the vault unlocked and may be days
    old. The installer puts in whatever version it carries, with no comparison, so a stale
    download over data a newer build had migrated met a revision its migrations do not have:
    alembic raised, and the window said the service stopped while it was starting, with a
    traceback and a guess at an antivirus. It cannot happen yet (0.2.0 and 0.2.1 have the same
    migrations); it can with the first release that adds one while an older installer is
    still about.
- **Decided.**
  - **The mark on the installer's pages**, drawn by the script that draws the icon
    (`scripts/make_desktop_icon.py`), as a bitmap file of NSIS's sizes: 24 bits a pixel,
    uncompressed, no opacity, written by a writer of its own, since the icon's bitmaps are
    parts of an icon file with no file header. The panel, 164 by 314, is the mark as the
    96-pixel icon draws it, on the icon's tile, a third of the way down, with the app's line
    along the edge it shares with the page. The corner of the pages between, 150 by 57, is the
    mark as the 48-pixel icon draws it, on the pages' white. The installer and the uninstaller
    show the same panel, as electron-builder would anyway; `package.json` names it for both.
  - **One language, the app's** (install review, second pass). With neither
    `installerLanguages` nor `multiLanguageInstaller` set, electron-builder built the installer
    in twenty-six languages and let Windows' own choose among them, while the app is English
    only, and so is what `installer.nsh` adds: on a German Windows electron-builder's pages and
    lines were German, and the boxes beside them, about closing the app and about the data,
    English. `multiLanguageInstaller` is false, and the installer is English throughout.
  - **The installer installs for the Windows user who runs it, and does not ask** (A5):
    `desktop/build/installer.nsh` defines electron-builder's `customInstallMode`, which its
    install-mode page calls before it shows itself, and which tells it to install for the
    current user. Not while a copy for all users is there: electron-builder removes that copy
    only when it installs for all users itself, so one user's install over it would leave two,
    and the page is left to ask. Not in the uninstaller, which asks with the same page which
    copy to remove when there are two. `/allusers` on the command line still installs for all.
  - **A real uninstall asks what becomes of the data** (A1), in electron-builder's
    `customUnInstall`, after the app is closed and before the program's files go: *Also delete
    Saba Center's data from this PC?*, with the folder as this PC spells it, what is in it,
    and that it cannot be brought back; No is the answer Enter gives. Yes deletes that folder,
    and says so if some of it could not be deleted; No says where the data stays and that it
    holds the session files. Never on an update, which runs the installed copy's uninstaller
    with `--updated`, and never in a silent uninstall: both keep the data without a word, as
    before. The folder is read from `LOCALAPPDATA`, as the app reads it, never from NSIS's
    `$LOCALAPPDATA`, which is ProgramData in an uninstall for all users.
    `deleteAppDataOnUninstall` stays off.
  - **`--delete-app-data` deletes it without asking** (install review, second round). It is
    electron-builder's own flag for deleting an app's data in a scripted uninstall, and the
    uninstaller passed over every silent run before reading it: `"Uninstall Saba Center.exe" /S
    --delete-app-data` deleted only `%APPDATA%\Saba Center` and
    `%APPDATA%\tg-sell-automations-desktop`, which the app does not use, and kept the database
    and the vault, so a PC being handed on could not be cleared by a script. Given, the folder
    is deleted without asking, silent or not, as the flag says; never on an update, and not
    while another copy stays installed (below), where it is kept as when nothing is asked. An
    installer run with the flag passes it in place of `--updated` to the uninstaller of the copy
    it replaces (electron-builder's `installUtil.nsh`), so that install starts on no data, as
    electron-builder means it to, when that copy is from 0.2.2 on (an older uninstaller, which
    electron-builder runs with `/S`, does not read the flag). Stating that only an uninstall with somebody at it can delete
    the data was the other way, and was not taken: the flag's meaning is electron-builder's, and
    a script has no other.
  - **Not while another copy stays installed** (install review, second pass). A copy for all
    users and one for this Windows user can both be there, since the installer leaves the
    question to the person when the first is, and both open this same folder: `main.cjs` reads
    it from `LOCALAPPDATA` wherever the program is. Uninstalling either still offered to delete
    it, and Yes took the database, the vault and the kept sign-in from under the copy that
    stayed. The uninstaller reads `InstallLocation` under the install key in both HKCU and
    HKLM, which each copy writes and its own uninstall removes only after this has run; when
    both are set it says the data was kept, where, and that the other copy opens it, and asks
    nothing. Its own `$hasPerUserInstallation` and `$hasPerMachineInstallation` cannot tell:
    started from Apps & features with `/currentuser` or `/allusers`, it narrows them to that
    copy.
  - **A PC keeps a copy before an update migrates** (A11; `schema.keep_a_copy`):
    `data\app.pre-<revision>.db`, as SQLite's `VACUUM INTO` writes it, under a `.part` name
    until it is whole. One at a time: an earlier update's copy is removed first, as its data is
    older than what is there and the disk may need the room. A copy already made at the same
    revision is made again (install review, second round): it was kept as it was, as the same
    update tried again after its migrations failed, but the revision is met again too after the
    older build was put back and used for days, or a backup restored at it, and the copy kept
    then named, in `schema.upgrading` and `schema.upgrade_failed`, data without that work. An
    update's migrations run in one transaction (`schema.run_upgrade`), so a try that failed
    left the data as it found it, and a copy made again is never half-migrated. On SQLite
    `run_upgrade` begins that transaction itself, `BEGIN IMMEDIATE` after foreign keys are
    switched off (a transaction would ignore that), with the driver's own handling off for the
    run (install review, second round): the standard library's driver begins one only at the
    first INSERT, UPDATE or DELETE, so a table made, a column added or a batch rebuild's new
    table before it was kept when a later migration failed. The next start's copy, made again
    over the clean one, held it, and that start stopped on *table already exists*. The copy is
    written beside the one before and put in its place once whole, so a copy that cannot be
    made leaves the one before where it was. The one before is moved aside whole and overwritten
    after (2026-12-26): it was overwritten first, and one a database browser held open was then
    destroyed, not deleted and not replaced. Held open it is left as it is, and the start says so
    (`schema.copy_in_use`). A half-written `.part` a stopped start left is swept, by the next
    copy or by a start a day later.
    A copy that cannot be made stops the update, changing nothing (`schema.no_copy`). A new
    database has nothing to copy, and a server none of its own: its release copies the
    database first (`deploy/release.sh`). A failed migration's log line names the copy.
    The copy holds the vault's row as it was, so a new recovery key brings that row under it
    too (D245, `schema.rewrap_the_copies`): otherwise the copy would open with the old key.
  - **The copy is kept two weeks, and overwritten when it goes** (install review, second
    round). It was kept until the next update that migrates, which may be months, and swept
    with a plain delete. It is the database as plain as `app.db`, and it keeps what is deleted
    after it is taken: rows a migration scrubbed on purpose, as `c7d1e93a5b28` dropped the
    stored login codes, and each person's copy of the vault's key as it stood, which a password
    since removed from the vault still opens. A start with nothing to migrate removes it
    fourteen days after it was taken (`schema.COPY_KEPT_FOR`): by then what an update did wrong
    has come to light in use, and going back to the copy would lose the work since. Every copy
    that goes, one put in a new copy's place and a `.part` among them, is overwritten first, all
    of it, as `services/backup.py` removes its plaintext copies of the database. A new
    recovery key's rebuilding of it keeps the time it was taken, so the key does not keep it
    longer. SECURITY.md §9 lists it.
  - **Data a newer build wrote is refused, changing nothing** (A11): a revision this build's
    migrations do not have is read as newer, and `ensure_schema` raises
    `SchemaError("schema.newer")`. A PC is told *This PC's data was written by a newer Saba
    Center* and to install the newest from the App Store at sabamobela.com; a server, which
    build to deploy, with the revision. Looked up only when the revision is not the head: the
    lookup reads every migration file again, while a start that has nothing to do reads them
    once, for the head, as it did before (install review, second round: this said such a start
    read none).
  - **The service's refusal is the window's message** (A11). `cli.main` brings the schema up
    inside its own refusal handling, so a refusal is the one line `error [code]: message` it
    prints for every command, not a traceback, and the start ends with code 2. The window
    (`startup.cjs`, `whatItSaid`) takes the last such line from the console, leads with its
    first sentence and puts the rest under it, with no antivirus guess beside it. A refusal is
    kept to the 240 characters the window shows of a console line, the system's own reason cut
    to fifty.
- **Held by** `tests/test_the_installer_is_built_the_same_way_twice.py`: the files are bitmaps
  of those sizes and that depth, `package.json` names them, they carry the mark, they are what
  the script draws, and the writer puts the rows bottom first, in blue, green and red, padded
  to four bytes. `tests/test_the_installer_and_uninstaller_ask_what_they_should.py` holds the
  install mode, and the uninstaller's question: when it is asked, its default, its words, what
  Yes deletes and what No says. electron-builder's own NSIS target, run up to makensis, gives
  makensis scripts that compile in both passes with nothing new to warn about; and the same
  file compiles the include itself with makensis, in both passes and as electron-builder runs
  it (`-WX`), in a stub of the script around it, wherever makensis is installed, which CI's
  server job installs (install review, second round: until then a mistake in the include was
  first found by a tag's build).
  `tests/test_the_data_survives_an_update_and_an_older_build.py` holds the copy and the
  refusal, the command line's line and its length; `desktop/startup.test.cjs` what the window
  makes of it.
- **Left as it was.**
  - The vault's pepper in Windows' Credential Manager is not removed with the data: without
    the data it protects nothing, and removing it would need the backend run from the
    uninstaller with a command of its own. Backups written to a folder of their own (Site
    Settings) are outside the data folder and stay.
  - The installer does not compare its version with the one installed. The service's refusal
    covers every way older code meets newer data, a copied data folder among them, and a
    downgrade whose migrations are the same still works. Builds before this one have no
    refusal: 0.2.1 installed over data a later build migrated still stops as it did.
  - The copy is the database as plain as `app.db` is, in the same folder, guarded as it is.
    What is deleted after it is taken stays in it until it goes, at the first start once two
    weeks have passed, as it
    does in the backups for as long as they are kept.

### D242 — The tag build proves what it ships, from main; a tag, the app and the installer say one version

- **Date:** 2026-11-25
- **What happened.** The owner installed Saba Center 0.2.1, photographed the way in and asked
  for a deep review. Some of its findings were about how the installer is made and published
  (install review: installer A3, A4, A9 and A14; startup A4 and A12; download A3, A12 and A13).
  - **The build that published 0.2.1 never started what it shipped** (installer A3, startup
    A4). `scripts/build_installer.py` starts the folder PyInstaller made, in a data folder of
    its own, and asks it `/api/v1/health` before anything wraps it, and it runs the window's own
    tests (D180). The workflow did neither, and it is the workflow that built and published
    0.2.1. `docs/DESKTOP_BUILD.md` said the two ran the same steps in the same order, held
    together by a test; the test held PyInstaller's arguments, the rule for a version and the
    installer's name.
  - **Any `v*` tag published, from any commit** (download A3). `v0.2.0` was tagged at 10:31 on
    `0bfea36`, which main took at 11:51 with the review's fixes it did not have, and it became
    a full release that is not to be installed.
  - **Three versions, set in three places** (installer A9, download A12). A tag named the
    installer and was written into `desktop/package.json` on the runner (`npm version`);
    `--version` named a build on a PC for that build alone; and the app reported the
    `__version__` in `app/server/__init__.py` to `/api/v1/health`, Site Settings, the hub and
    the website's list of installations. Nothing compared them, and the bundle's own answer was
    printed and nothing else. They agreed because each release so far set all three by hand.
  - **One job, with a token that could write** (download A13). The whole run had
    `contents: write`, and the checkout kept the token on disk, in a job that runs npm's and
    pip's install code, electron's postinstall among it.
  - **Nothing a person read said what Windows would** (installer A4). SmartScreen stops the
    unsigned installer before its first page, and the only words about it were in the build
    guide, for whoever builds.
  - **The guide said what was not so** (installer A14): desktop shortcuts it called optional,
    which the installer makes without asking; GitHub steps that named 0.1.0; the same steps in
    the same order. The README said no release had shipped. Nothing told whoever supports the
    installer what the person meets on the way in.
  - **D95 promised a new PC Account Lab's tools at its first start** (startup A12). That was
    `start.bat`'s; the installed app has never fetched them.
- **Decided.**
  - **The bundle is started before it is wrapped, on both paths.** `build_installer.py
    --prove-only` is the script's step 3 alone, run on `dist/tgsell-backend`, and the workflow
    runs it right after PyInstaller. A bundle that does not answer stops the build with the last
    it said. It is started with what `desktop/main.cjs` gives its server, which until the second
    round left out `TGSELL_WINDOW_SHELL=electron`: the step proved the server `start.bat` runs,
    and not the installed app's own start (uvicorn's console kept to the server, no access log,
    no console for the app's log), where `ServerLinesOnly` once raised (c5d22d3d). The window's
    tests are one list, `DESKTOP_TESTS`, which the script and the workflow run after `npm ci`; a
    `desktop/*.test.cjs` not on it fails the suite.
  - **And the packed app is started once it is wrapped, on both paths** (install review, second
    pass; startup A4's third part). The bundle's start does not reach what electron-builder
    adds: the program with its fuses flipped (D240, `OnlyLoadAppFromAsar` and
    `EnableCookieEncryption` on), the `main.cjs` it loads from `app.asar` with what that asks
    for, where it finds its server (`extraResources`, copied by the Stage step), and the
    environment and port it starts it with. The next tag publishes the first installer whose
    program has those fuses, and nobody had started one packed. `build_installer.py
    --prove-window` is the script's step 5 alone: it starts `release/win-unpacked/Saba
    Center.exe` with a `%LOCALAPPDATA%` of its own, waits up to three minutes for the
    `desktop-port` the window writes, requires `/api/v1/health` on that port to answer 200 with
    this version and `/` to serve the app's page (`id="root"`; a bundle without the interface
    says in JSON that it is not built), then ends the program and all it started (`taskkill /T
    /F`; a server that still answers is asked to stop as the window's Exit asks) and removes the
    folder. One that ends, does not answer in time, says another version or serves no page
    stops the build with its server's console. The workflow runs it right after electron-builder
    and before anything is uploaded; a PC's build runs it after `wrap`.
  - **The version is the app's.** `app/server/__init__.py` and `desktop/package.json`, with its
    lock, say it, set together before a release (`docs/DESKTOP_BUILD.md`). A build stops when
    the two differ; a tag, or `--version` on a PC, is checked against them and never put in
    their place, and nothing rewrites them on the runner. The bundle that is started must answer
    that version too, so one built from other code is not wrapped.
  - **A tag publishes a commit on main.** The tag build checks out the whole history and stops,
    before anything is built, unless the tag's commit is on main
    (`git merge-base --is-ancestor HEAD origin/main`). A tag pushed before its merge is refused;
    it is deleted, and the merge is tagged.
  - **The tag's checks are the build script's** (install review, second round). They were the
    workflow's PowerShell, which nobody had run, held by a test for two of its words; and the
    version's message took the window's number for the build's, told a run started by hand to
    tag a merge, and told a wrong tag nothing of deleting it, which a run started again cannot
    mend and without which the name cannot be pushed again. The workflow's first step runs
    `build_installer.py --check-only`, with `--tag` and the tag's name for a tag, and writes
    down the version it prints; git is asked from Python, and a git that cannot answer (no
    `origin/main`) is said as such, not taken for a tag off main. A run started by hand is told
    builds_installer --check-only --tag ...`), and a test runs them. A tag they refuse is deleted on
    the PC it was pushed from and on GitHub (`git tag -d`, then `git push --delete origin`), then to
    set both files or merge its commit, and to tag the merge once its deploy run has passed the
    release gate.
  - **And only one whose release gate passed** (install review, second pass). On main was not
    enough: PR #130's merge (`f446520`) was on main and failed its gate, and a tag on it would
    have passed every check above and been published. The publish job's first step reads how
    `deploy.yml`'s run on the tagged commit ended (`gh run list --workflow deploy.yml --commit`,
    with `actions: read`), and publishes only after a run that succeeded: the gate's checks
    (`ci.yml`, called) and the deploy that follows them. It reads the gate's result, in seconds,
    rather than running the gate again. It reads it once the Windows build is done, by when a
    gate the same merge started has mostly finished; one still running, failed or never run
    publishes nothing and says which, and once it has passed the job is re-run, which takes what
    the build uploaded. The guide and the build's messages say to tag the merge once its deploy
    run has passed the release gate. The merge that sets the version changes
    `app/server/__init__.py`, so it always has a deploy run.
  - **The build reads; a job of its own publishes.** The workflow's token can only read, and the
    checkout keeps none (`persist-credentials: false`). `publish` (`needs: build`, tags only,
    `contents: write`, on Linux) runs none of the build's code: it downloads the installer and
    the manifest the build uploaded and makes the release, with `--verify-tag`, so it never
    makes a tag of its own. That limits what a dependency gone bad could keep in the
    repository; it does not stop one from changing the installer of the build it runs in, which
    only a signature would show (H-60). Its one action, `actions/download-artifact`, is pinned
    to v4.3.0's commit, the tag beside it (install review, second round): it was asked for by
    `@v4`, a tag that can be moved, in the one job whose token can write, and an action may
    take that token as an input's default.
  - **The release's notes say what Windows will**, before GitHub's list of changes: *Windows
    may say "Windows protected your PC": choose More info, then Run anyway. Saba Center is not
    signed yet. Then sign in with your Saba MoBeLa account.* The build guide has a section,
    *What the person sees*, from SmartScreen to the data, and its stale lines are put right: the
    desktop shortcut, which is not optional and comes back with every update, and the GitHub
    steps, which named 0.1.0.
  - **The installed app fetches nothing at its first start** (startup A12). Account Lab's tools
    (D95) are `start.bat`'s, and the installed app needs none of them: the portable Chromium is
    the window `start.bat` opens, where the installed app's is Electron's (D237), and the others
    are for Account Lab, the site's page since D236. D95 and the guide say so; nothing was added
    to fetch them. The `Softwares` folder `services/softwares.py` also looks for on the office
    PC's D: drive is kept (install review, second round): `docs/env.md` says that, with
    `TGSELL_SOFTWARES_DIR` unset, the office machine uses it, and on any other PC it is not there
    and is passed over.
  - **npm's allow-list of install scripts names the Electron the lock installs** (installer A9):
    electron@45.4.1, where it said 44.7.0. Kept rather than removed, as `bugs.md` §8 keeps
    esbuild's: npm from 11.19 skips a dependency's install script the list does not name, and
    says so at every install.
- **Held by** `tests/test_the_installer_is_built_the_same_way_twice.py`: the workflow's steps
  and their order (the version and main, the start of the bundle, the window's tests); the tag's
  checks, the script run as the first step runs it in a repository the test makes, for a run
  started by hand and a tag on main that pass, files that differ, a tag that names another
  version or none, a tag off main, and one with no main to ask; its two jobs
  and what each may do, the artifact handed from one to the other, the notes; the publish
  step's own script, run against a stand-in `gh` for a release and a pre-release; the gate's
  check, its own script run against the same stand-in for a pass, a pass after a failed run, a
  failure, a cancelled run, one still running or queued, and none; the publish job's action
  pinned to a commit, with its tag beside it; the packed app's start, run
  against a stand-in program that writes its port and starts a server: one that answers is
  proved and ended with all it started and its folder removed, and one that says another
  version, serves no page, ends saying why, or does not answer in time stops the build; the rule for
  a version, and the three files agreeing; a stand-in bundle that answers, says another version,
  or ends saying why, and that refuses to answer unless it is started with each name `main.cjs`
  gives its server; `--prove-only` building nothing; the allow-list's pins.
- **What changes in earlier decisions.** D180: the workflow is no longer left as it was, and
  `--version` no longer names a build alone. D95: its first start is `start.bat`'s.
- **Not done, and why.**
  - **The workflow has not run.** Only a tag or a run started by hand runs it, and neither was
    made here; the PowerShell left in its first step, which picks the script's command and
    writes down what it prints, was read, not run, and the packed app's start and the lock's
    Windows tests were run here only against stand-ins on Linux. A run started by hand
    (**Actions → Windows desktop installer → Run workflow**, on a branch) builds the installer,
    runs every step but the tag's and publishes nothing (`docs/DESKTOP_BUILD.md`): one should
    be made before the next tag, so that a step that fails there fails without a release
    waiting on it.
  - **The tag build does not run the release gate again** (`ci.yml`, as `deploy.yml` calls it),
    which the review offered. It would spend, at every tag, the minutes this private repository
    has run out of twice, and what was wrong with 0.2.0 was the review's findings, on which no
    test failed. It reads the result of the gate the merge already ran instead (above).
  - **The release is not a draft.** The website publishes a build only when a person does, with
    an authenticator code (its DA-06); a draft would add a second publish, on GitHub.
  - **The build's actions are pinned by tag, not by commit**, as in `ci.yml` and `deploy.yml`.
    Its token only reads; what one of them could do to the installer is what a dependency gone
    bad could do there too, which only a signature would show (H-60). The publish job's one
    action is pinned to a commit (above).
  - **Signing** waits for the owner's certificate (H-60), and the App Store's card is the
    website's to change (installer A4).

### D243 — The guided setup is a first run: either proxy account finishes it, and once finished it stays finished

- **Date:** 2026-11-25
- **Found** by the review of the installed app's first run, which the owner asked for after
  installing the Windows app and photographing the journey (the setup review's S1, S2, S3, S4,
  S5, S6, S7, S8, S9, S10 and S11).
- **Either proxy account finishes the Proxy step.** The journey offers kookeey and NodeMaven,
  and the step counted kookeey's identity alone. A person who connected NodeMaven read
  *NodeMaven connected* and was asked for a proxy account again after every *Done*, with the
  app shut behind the journey (D118). An import dials through whichever account each file
  names, so either one is a proxy account: `proxy_provider.connected_providers()` is what the
  step and the bell count, and the step names which are in.
- **Finished once, finished.** D114 holds the app shut "until both are in", and the screens
  asked that every thirty seconds. So a working app was taken away, mid-run or mid-import,
  whenever the only Telegram account was signed out at Telegram's end or disconnected, or the
  proxy account disconnected, and the journey gave no word on why (D197 met the same on the
  server). The owner's words were about the first run: *"after successfully login our system
  guide and setup whats need before imports or something else"*. So `GET /onboarding` records
  the first moment both are connected (`setup_done_at`, the settings row
  `onboarding.setup_done`), and from then on the screens keep the app open (`setupGate.ts`). A
  connection lost later is still each step's own fact: the Dashboard's checklist comes back
  with it unticked, and the bell says *No Telegram account is connected* or *No proxy account is
  connected*, each pointing at Connects.
- **An installation set up before this** is recorded at its first answer with both in. One
  with a connection missing when it updates is recorded from the audit trail, at the day the
  second of the two was first connected (2026-12-26; until then it met the journey once more).
- **Hide does not hide a lost connection** (2026-12-26). Whoever had put the checklist away was
  told by the bell alone. And a browser that has seen the setup finished opens on a failed read.
- **My account from the journey, and no gate that cannot be reached** (S11). D114 kept *My
  account* open while setting up. Since D118 the journey stands in place of the shell, and its
  top bar offered help and sign out only, so a person held on a step had no way to their PIN or
  sessions. It now has *My account*, in a drawer. The padlocked rail, the *Start here — Set up*
  item and the redirect to `/setup` could not be reached since D118 and are gone; `/setup` is an
  old address that leads to the dashboard.
- **A failed read is not an answer** (S11). When `GET /onboarding` failed before its first
  answer, the shell drew every page, unguarded, until a later poll answered. On a PC the
  journey's frame now says so, with *Try again* (`waitsForSetup`). A temporary password is the
  exception: every read but the account's is refused for it, and the shell takes that person
  to My account as before.
- **A first-sync step says what it did** (S2, S3). The *Telegram* step ends in the first sync,
  and its screen drew *Done* whenever a task ended: a history pass that declined because no
  buyer was reachable, a price pass that could ask no buyer, a check that never reached
  Telegram. Then it toasted *prices current* over an empty Prices page. Each task's own report
  now decides: the route reads it into `ok`, `partial` (with how many problems), `skipped` or
  `failed`, with a note in the task's words, and only a sync whose every step is `ok` is
  *Account connected*. The books pass is a line of its own, the fifth: the screen used to wait
  on it unseen. Its line is the connected account's: the first sync reads the books through
  that account alone (`sync_buyer_books(phone=…)`), because a pass over every account was graded
  by the others — *Failed* with another account's number while a run held it, *Done* when only
  another account read. An account in use is waited for there, and is not an error in the hourly
  pass. The price pass is the same whoever reads it, so it still reads through the first account
  that answers; the accounts it passed over on the way are said apart (`passed_over`), not
  counted as its problems.
- **A step that did not do its work stays on screen** (S7). The screen moved on after 650 ms
  whatever happened, to a green *Signed in; prices are read through this account from now on*,
  and its toast pointed at the card's *Sync now*, which runs the account check alone. Now only
  a sync that went through moves on. One that did not stays, says what to do, and offers *Try
  again* and *Continue*; *Continue* leads to the same bots-and-channels step, under a line that
  does not claim the sync went through. *Try again* runs the steps that did not do their work
  (`POST …/first-sync {kinds}`), and the scan with any step after it, because the history, the
  prices and the books read along the routes the scan finds: on the common first run the
  account has never chatted with a buyer's bot, and once the person has opened the bots in
  Telegram, only a fresh scan finds them. Re-running the whole sync instead would read the chat
  list twice more, the call Telegram is quickest to answer with a flood wait.
- **A closed first sync can be opened again** (S4). The ✕, a click on the dimmed page or Escape
  closed the dialog at any step: on the code step that cancelled the sign-in and lost the typed
  code, and during the sync it hid the progress for good, since its task ids lived only in the
  dialog, while the worker carried on and the number was refused if connected again. Now a
  stray click and Escape do nothing on the code, password and sync steps (`Modal`'s
  `dismissible`); the ✕ and the buttons still close it. During the sync the footer offers
  *Continue in the background*, and closing says the sync goes on. The sync leaves a *First
  sync* line on the journey's next steps, the account's card and its page, while it runs and
  for a day after if it did not go through; *View* opens the same screen.
  `GET …/first-sync/latest` finds it from the audit row each request already writes, so no
  table changes. A day, because the scheduler runs every one of its steps within the hour.
- **A first-sync step says how far it has got, and every read has a deadline** (S5). *Getting
  buyer prices* was one *Working…* for minutes, naming no buyer and no time, with a limit on each
  bot's answer and none on the step. The price, books and history passes now write which buyer
  they are on, of how many, on their task (`Task.result.progress`, as the import does), and the
  screen draws it with how long the step has run, by the server's clock: *Asking TG-Lion · 2 of
  4 · 1m 35s*. After two minutes it says the sync can be left to run, and how to come back to it.
  The operator's own account had no deadline on any call after the connect; every **read** on it
  has one now, as every call on a stock account's connection has had since review T4. **A send
  and a button press have none**: what they leave at the buyer's end is not known when a deadline
  passes, and a sale decides whether a number reached the buyer from what it sent, so a send cut
  off could put a number that landed back on sale. The two passes that send are bounded whole
  instead: an hour each (`CEILING_SECONDS`), an hourly pass that is still asking when the next is
  due having stopped asking, against a few minutes of its own work. One stopped there closes its
  run, and gives the account back. The wait for an account in use was a thread blocked in
  `acquire`, which a stop cannot reach; it now asks without blocking, so a stopped pass leaves
  nobody holding the account. The history pass has no ceiling: a busy account's first read
  pages up to 400 × 100 messages a chat, and none was set without a measured run.
- **A wait Telegram names is waited out, and the steps behind it wait too** (S6). The operator's
  own account turned Telegram's wait into the gateway's `FloodWait` only at the connect. On the
  chat list it came out as Telethon's own error, which the worker read as a failure: tried again
  after two seconds and four, and dead on the third, inside a wait that is routinely minutes
  long. The seller session now carries the wait on, with its seconds, from the chat list, a
  chat's messages, a send and a button press. The scan that meets one is waiting, not failed,
  and the wait is written on the account; the worker puts it back past Telegram's figure. Its
  retry used to put it behind the history, the prices and the books, which then ran first and
  read nothing, so a first sync's three steps after the scan name it (`after_scan`) and wait
  until it has ended, however it ended (`worker.NotYet`, a deferral that is not an attempt).
  A waiting step says why under its line — the worker's own sentence, which the server always
  sent — and a poll that fails says so. A task waiting for an account in use gives up after a
  day, as a locked vault's does, rather than coming back every ninety seconds for ever.
- **No step of the first sync is dropped** (S9). One scan at a time per account, and the hourly
  pass queues one for every account. When the first sync found one there, it left the step out
  under a comment that said it was reused: the stage waited for the whole sync, and the bar
  stopped short of full. The step now follows the scan already queued or running
  (`conversations.seller_scan_to_follow`). A scan row with no task left to finish it, its task
  lost with the app, read *running* for ever and refused every scan after it; the first sync
  closes it as failed and starts a new one.
- **The chat list is walked twice, not three times** (S10). The sign-in walks it for the
  bots-and-channels step, the first sync's account check walked it again for the card's counts,
  and the scan walked it a third time and wrote the same counts over them, all inside a minute:
  the read Telegram is quickest to answer with a flood wait. The first sync's check now takes
  the photo alone (`seller_sync {chats: false}`), and the counts are the scan's. *Sync now* on
  the card still reads both.
- **The owner's to confirm.** This reads D114 as a first-run rule. If he wants the app shut
  whenever a connection is missing, that is `setupGate.ts` asking the two steps alone again;
  the record can stay.
- **What changes in earlier decisions.** D114's "until both are in" now means until both have
  been in once on this installation. D197 is unchanged: on a server nothing is held shut.

### D244 — A recovery key nobody has said is saved is asked about, never lost in silence

- **Date:** 2026-11-25
- **Found** by the review of the installed app's first run, which the owner asked for after
  installing the Windows app and photographing the journey (the vault review's A1, A2, A4, A9 and
  A11, and the sign-in review's SI3). Photo 4 is *Save your recovery key*.
- **What was wrong.** The first sign-in makes the vault and hands its recovery key over in that
  one answer (D112). The gate held it in its own memory until *I saved it somewhere safe* and
  *Continue*, and the vault and the owner's copy of its key were written by then. *Exit* in the
  window's close dialog, a Ctrl+R (Electron's default menu keeps Reload), a page or a backend
  that died: any of them took the key, and the next start went on to the PIN and the app with
  nothing said. The owner then had a vault whose recovery key nobody held, and did not know it.
  D127's new key had the same gap, after the key before it had already stopped working.
- **The server keeps that nobody has said it is saved. It never keeps the key.** The settings
  row `vault.recovery_key_unsaved` holds when the newest key was made, and nothing else. The
  first sign-in (`create_vault`) and a new key (`replace_recovery_key`) write it; an owner's
  `POST /auth/vault/recovery-key/saved` takes it away and is written down
  (`vault.recovery_key_saved`). That is sent by the first run's *Continue*, by *I have saved it*
  under a new key, and by the gate's *I saved that one somewhere safe*. The session tells an
  owner (`recovery_key_unsaved`) and nobody else: only an owner can make a key (D127), or say
  this one is saved. A vault made before this has no row, and nobody is asked about its key.
- **Why not keep the key, sealed, and show it again.** It was considered. Shown again to a
  session with no password asked, it would be the key to everything handed to whoever found the
  screen, which D127 refused for a new key; with the password asked first, it costs exactly what
  making a new one costs. And D112 and D127 say the key is kept nowhere, which the card in My
  account tells the owner; a key the server kept, even sealed, would make that untrue. What a
  kept key would have spared, a printout made before the window closed going dead, is spared
  another way: *I saved that one somewhere safe*.
- **The gate asks as the person comes in.** A face of its own, before the PIN, which is the
  order the first run shows them in: *Recovery key not saved*, naming the minute the key was made
  (the minute its file and its printout carry), with *Make a new recovery key* (the password, and
  D127's route) and *I saved that one somewhere safe*. It is asked once each time somebody comes
  in: a sign-in, a window opened or reloaded. It is never drawn over the app, because a key made
  while the app is open is its dialog's to hold, and taking the app away would take the dialog,
  and the key it is showing, with it. Until it is answered, My account's *Vault key* card says
  so, with *I saved it somewhere safe* beside *Make a new vault key*.
- **Saved is the server's answer.** The first run's screen goes only when the server says the
  key is saved; a session that ended while it waited (left on that screen past the idle
  timeout) goes on to the sign-in, whose next face asks. The answer that carries the first key is `no-store`, as D127's
  is (A9).
- **A new key's dialog does not lose it by accident** (A4). The vault is wrapped under the new
  key before the dialog shows it, so the old one is dead by then; a click on the dimmed page or
  Escape closed the dialog, and the only copy of the new key with it. Now neither does anything
  until *I saved it somewhere safe* is ticked, nothing closes it while the key is being made,
  and the ✕ asks *Close without saving it?* first. Closing it after the tick is saying so.
- **A button that cannot be pressed looks it, and says why** (A2). *Continue* was disabled until
  the box was ticked, and drawn as the accent at 45% opacity: over the dark canvas a filled
  brick-orange bar with its label at about 2:1, which reads as a button to press, and a press
  on it said nothing. Every `Button` that cannot be pressed is now drawn in neutral tokens
  (`buttonLook.ts`): a filled one flat grey, every label `faint`, nothing dimmed with opacity.
  A busy one keeps its look and its spinner. *Continue* is `aria-disabled` rather than
  `disabled`, so it still hears a press: the tooltip and a line above it say *Tick "I saved it
  somewhere safe" first. This key is not shown again.*, and the focus moves to the box, which is
  drawn large, with *Copied, downloaded or printed, and kept offline* under it. *Choose a PIN*
  and the vault step's *Unlock* stay buttons, as the sign-in form's *Continue* does, and a
  press says what is missing. The icon buttons and menu items keep their dim: they carry no bar.
- **Download and Print, in both places, say what they did** (A4, A11). One box shows a key on
  the first run and in the dialog (`RecoveryKeyBox`), so the dialog has *Download* and *Print*
  too, not *Copy* alone. The file says what it is, when it was made, to keep it offline and away
  from the PC it opens, and, if the file itself is on that PC, to move it off and delete it
  there. It used to say only *Keep it away from the PC it opens*, from that very PC's Downloads
  folder. After a download a line names the file and says to move it to a USB stick. *Print*
  says when the browser refused to print (no `beforeprint`), since that looked the same as a
  printout. It cannot say more: `beforeprint` comes without a print window too, so the line asks
  the person to check the paper. Whether the installed window prints from a
  hidden frame is for the manual check in `docs/DESKTOP_BUILD.md`; if it does not, printing from
  the desktop shell itself is the desktop lane's.
- **Saved is said of one key, the one on screen** (the second review of the vault work). The
  question used to be taken away whatever key it stood for: a *Continue* on a first-run screen
  left open in one tab, a second session of the same owner, or the gate's *I saved that one*
  pressed while *Make a new recovery key* was still answering, marked a newer key nobody had seen
  as saved — the state this entry is for, with nothing asking again. The answer that carries a
  key carries the moment it was made (`recovery_key_made_at` on the first sign-in, `made_at` on
  a new key), and `POST …/recovery-key/saved {made_at}` takes the question away only when that is
  still the newest key's moment; otherwise it answers 409 `vault.recovery_key_replaced`, and the
  screen says the key it shows has been replaced, and goes on to the question about the newer
  one. *I saved that one* cannot be pressed while a new key is being made.
- **Which key, to the minute.** The question, the file and the printout name the key by the
  minute the server made it, with the time zone (`25 November 2026 at 15:30 GMT+6`), never by
  the day alone, and never by the moment of the download or the print. Two keys of one day read
  the same by the day: the likeliest next step after a key is seen is a new one that same day,
  and a printout of the dead key carried the same date as the question about the live one.
- **A key on screen is held there.** While a key is on screen (the first run's, a new one in
  its dialog) the page sets `document.body.dataset.unsavedKey`. On the copy on a server a closed
  tab then asks first (`beforeunload`). Not in the installed window, where a `beforeunload` that
  asks is answered by nobody and cancels *Exit* without a word: there the desktop shell reads
  the mark before its close dialog (`desktop/quit.cjs`, `keyOnScreen` and `exitQuestion`, added
  when the two lanes met), and *Exit Saba Center?* becomes *Your recovery key has not been
  saved*: the key is not shown again, and the next sign-in asks for a new one, with the password.
  Cancel is the default. A page that cannot be asked within a second and a half counts as
  showing no key, so the window can always be closed.
- **The window itself** went with D240: no menu, so no Reload, and no developer tools in the
  installed app. What never reaches the question: a quit already under way, Windows ending the
  session, and the installer closing the app; the record kept here asks about the key at the
  next sign-in all the same.
- **What changes in earlier decisions.** D112: still shown once and kept nowhere; whether it was
  saved is now a fact the server keeps. D127: a new key is unsaved until somebody says it is
  saved, as the first one is.

### D245 — The recovery key is one secret by one name, and its steps say what they do

- **Date:** 2026-11-25
- **Found** by the review of the installed app's first run, which the owner asked for after
  installing the Windows app and photographing the journey (the vault review's A3, A5, A6, A7, A8
  and A10). The recovery key on photo 4 is now in a photograph.
- **One name** (A6, A7). The first run hands the secret over as *Save your recovery key* and the
  vault step asks for the *Recovery key or previous password*; My account, Activity, Login
  activity, the backup panels and the lock dialog called it the vault key, and so did the
  server's refusals. Every screen says recovery key now. The vault step answers a wrong answer in
  its own words, which name both things it takes. *Lock the vault?* says the next sign-in with a
  password opens it again, not that somebody enters a key, and on a PC that kept sign-ins and
  signing in through the browser end with it (`auth.lock_vault`).
- **The vault step waits thirty minutes, and says until when** (A8). A sign-in that has passed
  the password and is stopped at the vault step was held five minutes, the time an authenticator
  code takes, though the code has not waited at the server since D207. The step's answer is the
  recovery key, fetched from wherever it is kept, and five minutes on the step fell back to the
  form with nothing said, and the password and a new code were owed again. It waits thirty
  minutes (`auth.PENDING_LOGIN_TTL`, for the record and its cookie), on a PC and on a server
  alike: what waits is a sign-in the sign-in server has already proven, held in this process's
  memory, never the password, and every wrong answer is still counted against the name and
  against the five a process allows. The session says until when (`vault_pending_until`) and the
  step says it at its foot. A step that went unanswered is named on the form it falls back to,
  unless the person chose *Use another account*. A wrong answer stays in the field, selected; it
  used to empty it, and the key is thirty characters read off paper.
- **A password asked for again is counted as a sign-in's is** (A10). *Make a new recovery key*,
  and choosing or giving up the PIN, ask a signed-in person for their password (D80, D127), for
  the session found unattended. At such a session the password could be guessed without limit
  and without a trace, and one right guess made a new key and killed the owner's. A wrong one is
  now a `bad_password` row in the person's sign-in history and an `auth.login_failed` event,
  counted against their name together with the sign-in form's failures: one limit and one
  lockout for the name (`login_max_failures` in `login_lockout_minutes`), during which the
  password is not even tried here, and the form refuses the name too. Each wrong one says how
  many tries are left, as a wrong PIN does. The try that reaches the limit takes the session from
  whoever is at it: on a PC, for a person with a PIN, the screen locks, as when they step away,
  and the PIN brings them back (or five wrong PINs end it); anywhere else the session ends, and on
  a PC this installation's copy of the vault's key goes with it, as after five wrong PINs (D218),
  so that *Sign in with Saba MoBeLa* cannot buy the tries back with one click. Counting at the
  name rather than at the session was the choice: a session ended and begun again would start a
  new count, and the name is what the form counts already.
- **A new recovery key retires the old one on this PC, backups and database too** (A3). D127's
  new key wrapped the vault's key under it in the vault's row and nowhere else, and said its
  limit: a copy of the wrapped key from before still opens with the old key. Every backup is
  such a copy: its key file is the row as it stood, seventy-two sets are kept, and the data key
  inside is never changed, so each one from before the new key opened with the photographed key
  and gave a data key that opens today's database and every later backup. And the row's older
  versions stayed in the database file's free space, where they open the same way. A PC whose
  owner made a new key because the old one was seen was still open to the old one, through its
  own data folder, for three days of backups at the least.
  - *Once the new key is saved* (committed first, so no file is ever under a key nobody was
    shown), every `key-*.json` in the backup folder in use, in `TGSELL_BACKUPS_DIR`'s and in
    `data/backups` is brought under it (`backup.rewrap_key_files`): the two halves the recovery
    key wraps are replaced, each written as a backup writes a file (whole, read back, renamed),
    under a lock the hourly backup takes too, so a backup that read the row a moment before
    cannot write a key file under the old one a moment after.
  - *Every folder the backups have been in* (the second review of the vault work). A folder
    chosen on Site Settings and later replaced (E:\Backups, now F:\Backups) kept its sets on
    this PC, opening with the old key, while the dialog said the old key opened none here. Each
    folder a backup writes to is written down (`backup.folders_written`), and the folders Site
    Settings' audit says were chosen before are read too, for the sets written before that
    record. One whose disk is not there is named; one deleted from a disk that is there is not,
    since nothing is left in it.
  - *Only this installation's key files.* Nothing ensured a folder held only this
    installation's files: a folder on a disk two PCs share, or the old PC's folder a new one was
    pointed at before its restore, holds another installation's, and given this one's halves
    they no longer opened with their own recovery key. Each key file is proved first with the
    live data key: by the mark every key file now carries (`check`, a constant sealed under the
    data key it wraps, which a restore never reads), or, for one written before the mark, by
    opening a file of its set, as the backup proved it when it wrote it. Another's is left byte
    for byte and written down (`not_ours` on the audit row); one nothing proves either way (no
    mark, no set beside it) is left and named, since it may be ours.
  - *Each person's copy in a key file is left as it was.* Writing the whole row over it was
    considered: then an older set would open with today's owners' passwords and not with the
    password an owner had when it was written, a change to D112 that A3 does not need. As it
    is, a set opens with the new recovery key, or with the password of its day, as before.
  - *What it cannot reach is named, and nothing else is claimed.* A folder that is not there (a
    second disk, unplugged) or a file it could not read or write is listed in the answer
    (`backups_left`) and left as it was; the dialog says to make a new key again once a folder
    is back, and of a key file (`key-*.json`) that it could not be read or written, with what to
    check (rev:copy-rewrap-2). A file is never rewritten that is not a key file.
  - *The database file is rebuilt* (`VACUUM`, then a checkpoint that empties the write-ahead
    log). `secure_delete` during the write was the suggestion and was measured against this:
    it clears what the new key's own write frees, not the older versions of the row that every
    copy a sign-in makes leaves behind, and those were still in the file in most runs. `VACUUM`
    writes the whole file anew. It is bounded to two seconds of waiting for the database, and
    a failure is logged and never stands between the person and the key; the database is a few
    megabytes and a new key is a rare act. Since 2026-12-26 the answer says whether it ran
    (`old_row_wiped`), and the dialog says when it did not.
  - *And the copy an update keeps* (D241's `data\app.pre-<revision>.db`; added when the two
    lanes of the review met, 2026-11-25). It is the whole database as it was, the vault's row in
    it under the recovery key of that day: left alone, it kept opening with the old key after a
    new one, and the dialog said the old key opened nothing here. Its row is brought under the
    new key as a key file is, each person's copy kept, its record of whether the key was said
    saved made the live one, so a copy put back asks about the key that opens it, and the file is
    rebuilt (`VACUUM`) (`schema.rewrap_the_copies`). Only a copy proved this vault's is
    written: it holds the halves the retired key opens, or one of the owners' own wraps
    (`people`), which no new recovery key changes, so a copy that missed one new key is brought
    under the next. One nothing proves, another installation's in a data folder whose database
    came from elsewhere among them, is never written over, and is named, as a key file nothing
    proves is. A copy that cannot
    be read or written is named in `backups_left` and said apart in the dialog: it is a file
    here, not a folder that comes back, kept only to undo the update, so the dialog says to
    delete it once the app has run well since. One brought under the new key is not a backup and
    is not counted as one.
  - *What stays possible, said in the dialog.* A copy taken off the PC before now — the backup
    folder on a USB stick, a copied data folder — still opens with the old key, and the data key
    it gives opens today's data as well. If the old key was seen, delete those copies. Stopping
    that is a re-key of everything sealed (D127's own *reconsider if*), not built here: nothing
    says a leaked key travelled with such a copy. Whatever the disk itself keeps of a file's old
    blocks after it is replaced is the disk's, as it is for every file this app replaces.
- **A backup opens on a new PC with the installed app** (A5). The recovery key's note says it
  opens *a backup on a new PC*, and the restore was a command (`tgsell backup --restore`) that
  only a source install had: the one program the installer carries, `tgsell-backend.exe`, ran
  `serve` whatever it was given. It runs the command it is given now, and serves when the window
  starts it with none, as it always does (`desktop_backend.py`). The steps are written for both
  kinds of installation (`OPERATIONS.md` §5, `DESKTOP_BUILD.md`), and for D112: the first
  sign-in on the new PC is an owner's, whose own password opens the restored vault; there is
  no vault key to type. A *Restore from a backup* choice on the sign-in screen of a PC with no
  vault was the larger way and is not built: it is a screen that takes three files and a
  secret before anybody has signed in, and the owner has not asked for one. Not yet run on
  Windows: `DESKTOP_BUILD.md`'s check by hand does that, on each new installer.
- **What changes in earlier decisions.** D127: a copy of the wrapped key from before still opens
  with the old key only where it was taken off the PC before the new key; the backups and the
  database on the PC are brought under the new one. D244: My account's card is *Recovery key*,
  with *Make a new recovery key*. §216: a sign-in waiting at the vault step waits thirty
  minutes, not five. D80: a password asked for again is counted against the name, as a
  sign-in's is.

### D246 — The sign-in says what happened: red is the error's alone, a refusal is not a wrong code, one name for the switch

- **Date:** 2026-11-25
- **Found** by the review of the installed app's first run, which the owner asked for after
  installing the Windows app and photographing the journey (the sign-in review's SI1, SI2, SI5,
  SI6, SI7, SI8, SI9 and SI10). Photo 3 is the sign-in screen.
- **A focused field is ringed in ink; red is the error's alone** (SI1). D117 took the website's
  red focus ring. The accent and the error's red are a few degrees of hue apart in both themes,
  and the window opens with the empty email field focused, so the first thing a new person saw
  was a field ringed in what reads as an error, and a field with an error looked like any other
  focused one. Focus is a token of its own (`--c-focus`, the ink in each theme), held at 3:1
  on every surface by `check-contrast.mjs`, and a test there refuses a red. `inputClass`, the
  code and PIN cells and the few fields that draw their own border use it; `aria-invalid` keeps
  the red. Buttons and links keep the accent outline: nothing there looks like an error.
- **A refusal after the code is said as what it is** (SI2). The website reads a team member's
  switch for Saba Center only once the code is proven, so a member whose switch is off typed the
  email, the password and a right code, and the app passed the refusal on as the generic
  `auth.center_refused`. The code screen drew every refusal as a wrong code: six red cells,
  emptied, under a sentence about something else, inviting a code that met the same answer and
  spent another. It has a code of its own now (`auth.not_switched_on`, 403), and the screen says
  each refusal by what another code would do (`codeRefusal`): only a wrong code is red; one no
  code changes stands above neutral cells with *Use another account*; a busy or unreachable
  sign-in server is said under them.
- **A PC the website revoked is set up as a new computer** (SI5). The Admin Portal can revoke
  one member's installation (the website's HB-14); the website keeps an installation per account
  and key, refuses a revoked key for good, and says to sign in again "to set it up as a new
  computer". This app made a new key only when its file was unreadable, so the member could
  never sign in on that PC again, by the form or the browser, and the only way out was deleting
  `installation.key` by hand. Now such a refusal sets the key aside
  (`installation.key.revoked-<time>`, never deleted), makes a new one, drops this installation's
  copy of the vault's key (sealed with the old key's device secret) and writes
  `installation.key_replaced`. The form's code screen says so above neutral cells, and the next
  code signs the PC in as a new computer; the browser path, where the person had just clicked
  *Allow*, says so on the form, since a new computer signs in with its password (D210). The
  website answers a revoked key as `FORBIDDEN`, as it answers a switched-off account, and only
  its sentence tells them apart, so the app reads the words, and reads `INSTALLATION_REVOKED`
  too for the day the website gives it a code of its own (asked of the website; not changed
  from here). Reading the words wrongly is never a way in, but it costs what a new key costs,
  below.
  - *The cost, which is not one account's* (the second review of the sign-in work). The key is
    the PC's, and a revocation is one account's: the website says nobody can see or revoke
    anybody else's installation. Replacing the key for the member whose installation was revoked
    ends every other linked person's sign-in on this PC too: their sessions and kept sign-ins
    are bound to the old key, and at the app's next check with the sign-in server
    (`center_keepalive`) the website refuses their refresh, proved by another key; they are
    signed out here with that reason (`center_invalid_token`), once, and sign in once more, on
    the form, where a new computer signs in. Browser sign-in is off for everybody until somebody
    has (the copy of the vault's key it opens with went with the old key). So a member whose
    installation was revoked can, by signing in again, sign the owner and everybody else out of
    this PC. A test holds the clean end: no exception, and no check that fails every few
    minutes for ever.
  - *What the website is left with.* Each of those refused refreshes is written there as a
    refused proof (`center.proof_refused`), which is what a copied token looks like; their
    refresh tokens stay unspent and their old-key installations stay *active* in the owner's
    Computers list, orphaned, since nothing here can prove the old key to end them now.
  - *Not done here:* a key per account on a PC, so that one member's revocation stays theirs,
    or the website ending the old key's other installations when it revokes one. Both are a
    change on the website's side as much as this app's, and are asked of it.
- **One name for where access is switched on** (SI8). The sign-in's foot said *the Admin
  Portal*, the gateway's refusal *Team Management*, and the page in the Admin Portal is *Users &
  permissions*, under *Administration*; no page there is called Team Management. One sentence
  now (`ACCESS_SWITCH`): *A team manager switches Saba Center on for you in the Admin Portal,
  under Users & permissions.* It is the foot, the end of the server's refusal for a switch that
  is off (a test holds the two word for word) and of the hand-off's *denied*, and the README
  says it. A browser sign-in that comes back `access_denied` says both things that can mean,
  the person's own *Deny* and a switch that is off. The website's own sentence, its */center*
  page and its sign-in copy still say Team Management: that is the website's to change.
- **The `?` opens on a click, and says what the screen does not** (SI6). It was an icon button
  with a hover tip and no click of its own: a press hid the tip and nothing happened, on the one
  piece of help on the first screen, and the tip repeated the foot under it. `JourneyHelp` is a
  click-toggled panel now (`Dropdown`, as a dialog: Escape, a press elsewhere or the `?` closes
  it), on every step that has one. The form's says which account, that the code comes next and,
  on a PC with no vault yet, that this sign-in makes it and shows its recovery key once
  (`signinHelp`); the browser face's says where it goes, to press *Allow*, and that the form
  keeps it all in the window (`BROWSER_HELP`).
- **Keep me signed in promises no PIN that is not there** (SI7). Its line said *Next time, your
  PIN opens the app* on a new PC, where no PIN exists until after the sign-in, and *Choose a PIN*
  said only that it locks the screen. On a PC with no vault the line speaks of *the PIN you
  choose next*, elsewhere of the PIN opening the app *without signing in again* (`keepNote`), and
  *Choose a PIN* says it also opens the app next time if the sign-in was kept (`PIN_LEAD`).
- **Forgot password? says where it goes, and what follows** (SI9). The link opens the website in
  the system browser, and with no mark on it the window seemed to do nothing while a browser
  opened behind it. It carries the external-link mark and the tip *Opens sabamobela.com in your
  browser* now, and once pressed the form says the website opened and to sign in with the new
  password. On a PC with a vault it adds that the next sign-in *may* ask once for the recovery
  key or the previous password (`resetNote`): the person's own copy of the vault's key is under
  the old password, so the form asks, while a browser sign-in may open the vault with the
  installation's copy instead (D210), so *will* would be untrue.
- **Enter and the email check do what the app's own words say** (SI10). The form had no
  `noValidate`, so Chromium's bubble stopped `rakib` or `rakib@` first, in the system's language,
  and the app's sentence never showed; and Enter in the email field, with the password empty,
  drew *Enter your password.* as a red error with the caret left behind. The form leaves the
  checking to the app now (`signinMissing`): something that is not an address is said in red on
  the email field; something not typed yet is said plainly, and the caret goes to it, so Enter
  after the email moves on to the password, as the website's own sign-in does.
- **Not done here.** The website's side: a code of its own for a revoked installation, and *Users
  & permissions* in its own refusal, its */center* page and its sign-in copy, are the website's
  repository's to change (SI5, SI8). The sign-in review's SI4, that the browser sign-in has run
  only against the fake gateway, is D210's Task 7: a live run with the owner on an installed PC
  (sign out, *Sign in with Saba MoBeLa*, *Allow*, then *Don't allow* and *Cancel*). It stays
  open: the run cannot be made from here. The README gives the order the app follows, and says
  the browser way is not yet verified against the website, and that the form is the way known
  to work until it is (the second review of the sign-in work: it had described the unverified
  way as the normal one, and SI4 was counted fixed).
- **What changes in earlier decisions.** D117: a focused field is ringed in ink, not the red;
  buttons and links keep the accent outline. D207: the code screen says a refusal by what another
  code would do. D210: a key the website revoked is replaced, and a browser sign-in ends with
  the reason `revoked`. D208: *Keep me signed in* promises the PIN chosen next on a new PC.

### D247 — A new Saba Center goes live by itself, and the installed app updates itself

*2026-11-29. The owner: "if user deploy new version then automatically set the new version and
also previous version automatically remove and also who's user are installed the saba center exe
also they get update new versions workflows"; asked how, "go with your recommendations".*

- **Published by itself** (the website's `9e7fde2`, PR #97). The build watcher publishes the
  newest stable build of `saba_center_desktop` it fetches, with no code, audited as
  `release.created` from `build_watcher`; whoever publishes a version, the older ones people could
  still download of its program, system and channel are withdrawn as it arrives. The clients'
  program and every beta still wait for a member and their code. For the team's program this
  replaces what D212 and D242 said vouches for a build -- "the person who publishes on the
  website with their authenticator code": what vouches now is the tag build itself, a tag on main
  whose release gate passed (D242), and the manifest's size and SHA-256, checked on the server.
  `RELEASE_BUILDS_AUTO_PUBLISH=false` on the website goes back to *auto-upload, you publish*.
  0.2.2 was the first: published by itself on 2026-11-29, 0.2.1 and 0.1.0 withdrawn with it.
- **The installed app updates itself** (this repository; the website's `f63c1d7`, PR #98).
  - The `check_for_update` job (every six hours, and after a sign-in: it needs the vault) asks
    `GET /api/v1/center/update` for the stable version offered for Windows. One newer than this
    app and out for an hour is downloaded through the installation's own session
    (`GET /update/installer`: an installation only, the version offered only) into
    `data\updates`, under `.part`, and kept only when its size and SHA-256 are the ones named
    (`services/updates.py`, `infra/center.download_installer`). The bell says it is ready.
  - The window (`desktop/update.cjs`) asks `GET /api/v1/system/update` every half minute, reads
    the file's SHA-256 again itself, and once its server has stopped -- Electron's `quit`, after
    `quit.cjs` held the quit for it -- runs the installer `/S --updated`: with `--force-run` after
    *Restart to update* on App settings (`POST /system/update/install`, refused while a selling run
    is live), without when the app was simply closed, so the next start is the new version. With
    `--updated` the installer asks nothing and keeps the data (D238, D241).
  - Only the installed app: the copy on a server and a start.bat install never ask (`applies`).
- **The hour** is the team's time to withdraw a version that should not have gone out, now that
  nobody approves a build first: a withdrawn version is not offered, so no PC fetches it. A
  version that went out cannot be taken back on a PC whose data it migrated (D241); it is
  answered with a newer one.
- **The steps on Desktop apps are gone** (the owner: "remove this section don't need"); a build
  waiting for a person is offered in a *Ready to publish* row while one waits.
- **Not done.** A PC on 0.2.2 or older installs 0.2.3 once by hand: the updater arrives with it.
  The installer is still unsigned (H-60): signing would let the window check the publisher as
  well as the SHA-256.
- **Tests:** `tests/test_saba_center_updates_itself.py`, `desktop/update.test.cjs`; the website's
  `tests/api/test_release_auto_publish.py` and `tests/api/test_center_update.py`.

---

### D248 — Held 2FA immediate removal & cross-computer hub offer marks (`bbd2c4d5`, 2026-11-29)

- **Held cloud passwords:** Accounts holding a stored 2FA password (`twofa_held`) no longer enter
  a buyer run only to fail mid-dialogue. Under `clear_cloud_passwords_automatically` (and via
  **Remove 2FA**, `POST /api/v1/accounts/{phone}/cloud-password/remove`), `remove_cloud_password`
  (`interactive` lane) removes the password immediately on Telegram, falling back to 7-day reset on
  wrong password and blocking readiness/pre-flight until clear.
- **Cross-computer hub offer marks:** Hub `offer_marks` (`h014`, `POST /hub/v1/offers` &
  `/offers/lookup`) + local `hub_offer_marks` (`a8c4e9f1b2d3`) record offered/sold numbers across
  team computers sharing a hub, indexed by HMAC under `SABA_HUB_OFFER_KEY` (or a domain-separated
  key derived from `SABA_HUB_SIGNING_KEY` so worker-only `SABA_HUB_BLIND_KEY` never leaves `hub-worker`).
  Preview/pre-flight/readiness refuse `offered_elsewhere` / `sold_elsewhere` with an offline-safe
  2.5s lookup timeout.

---

### D249 — Live Runs & Assistant SSE streaming, column-header Inventory filters & hairline rail (`734ade45`, `56f83cf1`, `c8992f8c`, 2026-11-29)

- **Assistant latency & streaming (`734ade45`):** Added `POST /api/v1/ai/ask/stream` (SSE),
  `fast`/`deep` modes, cached SDK clients (`_SDK_CACHE`), Claude prompt caching & `effort="low"`,
  Gemini `thinking_budget=0` fast path, `ThreadPoolExecutor(max_workers=4)` parallel tool calls, and
  inline `live_pulse` context; moved `/assistant` immediately after `/api-keys` in the bottom rail
  group and redesigned `RunsPage.tsx` and `AssistantPage.tsx` with standardized responsive chrome.
- **Inventory header filters & single footer (`56f83cf1`, `c8992f8c`):** Moved multi-select &
  date-range filters directly into `DataTable` column headers (`InventoryColumnTools.tsx`, backed by
  disjunctive `GET /api/v1/accounts/facets`), unified `/inventory`'s footer while suppressing the
  global `StatusStrip` there, and replaced sidebar group labels (`Trade`, `Money`, `Hub`, `System`)
  with single `border-t border-rail-line` hairline dividers.

---

### D250 — Temporary skip of `pytest` and `client-desktop` tests in `ci.yml` (`380aad73`, 2026-11-29)

- **What changed:** Commit `380aad73` temporarily removed Python `pytest` (along with the
  `postgres:18` service, `nsis`, and `ruff` checks on `tests/`) and `client-desktop` unit tests from
  `.github/workflows/ci.yml` and `deploy/ci-on-server.sh` so server deploy checks run `secrets`, `ruff`
  on `app/`, `pip-audit --strict`, `app/web` tests/build/`npm audit`, `desktop/` tests, and
  Docker container smoke checks.
- **Trigger to restore (`todo.md §29`):** Must be restored (or split cleanly into a dedicated CI
  workflow) so Python regressions and PostgreSQL RLS suites cannot reach `main` unchecked. Until
  then, run `python scripts/check.py` and `npm --prefix client-desktop test` locally before merging.
- **Ended the same day (`a648b248`).** The skip was reverted whole: the gate runs `pytest`, the
  hub's PostgreSQL suites, the NSIS compile, `ruff` over `tests/` and the clients' app's tests
  again. In the three hours without them thirteen tests had come to fail (`bugs.md`,
  *2026-11-29 (afternoon)*). A gate that fails is repaired, not narrowed (`lessons.md` §54).

---

### D251 — The data folder is `%LOCALAPPDATA%\Saba Center`, and a folder under the old name is moved there, never left

*2026-11-29. The owner: "%LOCALAPPDATA%\TG Sell Automations - rename this also make
%LOCALAPPDATA%\Saba center - keep this".* D116 renamed the app and kept the folder's name "for
upgrade continuity". This keeps the continuity and changes the name.

- **The name.** `%LOCALAPPDATA%\Saba Center` (`desktop/datafolder.cjs`, `NAME`). It is still
  Electron's `userData` as well, so the browser data with the kept sign-in is in it.
- **The move.** That folder is everything a PC has: the database, the vault with the Telegram
  accounts' session files, the backups kept there, the logs. A new name with nothing in it would
  open as a PC that was never set up. So the first time a copy that knows the new name starts,
  a folder under the old name is renamed, whole, by the file system, before Electron or the
  server opens a file in it. Refused (a file still open, a scanner walking it), the app opens
  the data **where it is** and tries again at its next start: never a second, empty folder
  begun beside the data. With both there, the one that holds the database is the app's; an
  empty folder under the new name gives way; nothing is ever deleted but that empty folder.
  What happened is written in the window's own log (`desktop.log`).
- **The paths follow** (`services/data_folder.follow`, at the start, before the worker takes a
  task). The files move; the absolute paths the database holds do not. Rewritten under the new
  folder: a file held aside (`quarantine_items.stored_path`, which is looked for there when its
  other half arrives), an accepted delivery still waiting its turn (an `import_path` task, a
  live hub lease's folder, `imports.source_path`), a *Backup folder* chosen inside the data
  folder, and the two the app derives and never reads back (`accounts.vault_path`,
  `seller_accounts.session_path`), so that the database names no folder that is not there. Only
  for a copy whose data folder is the renamed one: start.bat's and a server's are left alone,
  and so is a copy still on the old name because its move was refused.
- **The installer** writes its stop mark into whichever of the two is there, since the copy it
  closes may be an older one; the uninstaller asks about the folder the data is in, and a Yes
  deletes the one under the old name as well when both are there.
- **What does not change.** The keyring files the vault's pepper under `tg-sell-automations`
  (`infra/secrets`), the installer's `appId` is `com.tgsell.automations` and the package is
  `tg-sell-automations-desktop`: a pepper under a new name is a vault nobody can open, and a
  new `appId` is a second program beside the first.
- **Tests:** `desktop/datafolder.test.cjs` (real folders: moved, refused, both there, two starts
  at once), `tests/test_stored_paths_follow_the_renamed_data_folder.py`, and the installer's
  own (`tests/test_the_installer_and_uninstaller_ask_what_they_should.py`,
  `tests/test_closing_the_app_stops_its_server.py`).

---

### D252 — A delivery key is made with its client, the API keys page gives it one in a step, and /upload checks the key before any file is chosen

*2026-11-29. The owner, signed in on center.sabamobela.com as an Admin, chose 618 accounts on
`/upload` (Batch-01-618AC, 24 MB), pressed **Deliver accounts**, and was told: "This key is not
tied to a client yet, so there is nobody for its files to belong to. Ask the team to set the
key's client, then send again." He asked for the API keys workflow to be rebuilt on best
practice, and every gap closed.*

- **What was wrong — not the refusal, the path to it.** D234's refusal is right: where center
  hands deliveries to the hub, every file is some client's, and a key that names nobody has no
  one for its files to belong to. The gaps were around it:
  1. *A delivery key could be made without a client.* The client field was optional in the New
     key dialog and on the server, so the Import preset made a key the site would refuse on
     every upload.
  2. *Tying a key meant copying 36 characters from another site.* The only way to set a client
     was to open the client's page on the website's Admin Portal and paste the end of its
     address. Nothing in center offered the clients the hub already knows.
  3. *The key list hinted, the fix was two dialogs away.* "needs a client: Edit" showed on every
     key without a client on any server (connected to a hub or not), and the fix was inside a
     general Edit dialog.
  4. *The sender learned last.* `/upload` asked nothing of the key until *Deliver*, so the
     refusal came with every file already chosen; and its done page and footer said every
     delivery "waits for the team to accept it on their Imports page", which a client's
     delivery (D234) does not — it goes on to the hub.
- **Made with its client** (`routes/api_keys.create_key`). Where a hub is connected, `POST
  /api-keys` with `imports.run` and no `client` is 422 `key.no_client`; nothing is made and the
  hub is not asked. The dialog says so beside *Create* and keeps it off until a client is chosen
  (`keyClients.clientMissing`). With no hub connected nothing changes for anybody.
- **Chosen, not pasted** (`GET /api-keys/clients`, `ClientPicker`). The hub's clients (`kind`
  `client`, never the house — the hub takes no client's files there, D235), named by the newest
  label any key tied to them carries, with their accounts; a suspended one is shown and cannot
  be chosen; a client only a key names is offered too. *Another client: paste their ID* stays
  for one the hub has not met, checked as an ID before it is sent. Needs `settings.manage`, and
  `hub.manage` to offer anything (tying needs it, D234). The hub not answering keeps the keys'
  clients and says why.
- **Set client, one step** (`SetClientDialog`, `ApiKeyOut.needs_client`). The server says which
  keys need a client — a live `imports.run` key, tied to nobody, where a hub is connected — so
  the hint is true. The list leads with a warning naming them (*Set client* when there is one)
  and each such row carries *No client: uploads refused · Set client*. Setting it is D234's
  once-only `PATCH`: the same secret delivers at once, nothing is handed over again.
- **The key is checked first** (`GET /api/v1/imports/key`, a remote route). The upload page asks
  as soon as a key is typed or remembered, and says under the key either *Key ready* (and where
  the delivery goes) or what is wrong: `key.no_client`, `key.no_scope` (a prices key),
  `key.not_live`; a key that does not work is 401 as everywhere. *Deliver* stays off while the
  key cannot deliver, and is checked again on press. A check that cannot be made (network) does
  not block: the doors still ask. It reads the key's own row and changes nothing.
- **Where a delivery goes, said truly.** `finish` answers `to_the_hub` and a message that says
  the delivery goes on to the hub for the key's client; the done page says so, and the footer
  no longer promises Imports.
- **What does not change.** D234's tie: read from the key's row, set once, never changed, carried
  by a rotate; the three doors still refuse a key with no client (`key.no_client`, one sentence,
  now `api_keys.NO_CLIENT`). D213: nothing widens a key. A key already made without a client is
  not touched: it is listed as needing one until a person gives it one.
- **For the owner's key:** open *API keys* on center.sabamobela.com, press *Set client* on the
  key `tgs_9c8615fe796f_…`, choose the client the 618 accounts belong to, and send again from
  `/upload` with the same key.
- **Tests:** `tests/test_an_upload_key_is_tied_to_a_client.py` (the check: no client, a client,
  no hub, a prices key, revoked, no key; the page; a hub delivery's finish),
  `tests/test_center_reads_the_hub.py` (no delivery key without a client; the clients list
  with labels, without the house, suspended shown; the hub not answering; `needs_client` and
  *Set client*), `app/web/src/features/settings/keyClients.test.mjs`.

---

### D253 — The data folder's move is hardened before 0.2.4 goes out: it never stops a start, and only what moved is followed

*2026-11-30. An independent review of D251, before any `v0.2.4` tag. It found no path where the
move itself destroys data, and a lock-out risk and several gaps around it. 0.2.4 reaches every
installed PC by itself (D247), and a copy that has moved its data cannot be taken back, so they
are closed first. The owner: "start 1-5 and complete all 5 with your recommendations and take
best decision".*

- **The follow never stops a start** (`main.lifespan`). `data_folder.follow` ran in the start
  with nothing around it: whatever it raised (a database an older server still holds, a row
  nobody foresaw) ended the start, at every start, on a version that cannot be taken back. It
  is caught now: what it had changed is rolled back with its transaction,
  `data_folder.follow_failed` is logged with the error's type and words, and the app starts.
  The follow changes nothing when asked again, so the next start does what this one could not.
  After a follow that changed anything, the settings kept in memory are forgotten
  (`app_settings.reset_cache`): a *Backup folder* read a moment before is not answered under
  the old name.
- **The whole folder is followed, not only `data`** (`data_folder.roots`). The root was
  `...\TG Sell Automations\data`. A *Backup folder* chosen beside it,
  `...\TG Sell Automations\backups`, moved with the rest and was not followed, so the next
  backup made the old-named folder again. The root is the folder itself now. Matching is as it
  was: without regard to case, and only at a separator, so `...\TG Sell Automations-old` and a
  folder of the same name in another place are left alone.
- **An import that can be asked again is followed.** Only waiting and running `import_path`
  tasks were rewritten; a failed or dead one can be retried (`routes/imports.retry_task`) and
  would then read a folder that is no longer there. Every `import_path` task is followed but
  one that ran to its end, which keeps the path it ran with. A followed task keeps its
  `updated_at`: that is when a task that gave up did so, as the bell and the Lanes tab say it.
- **Only the installed app.** `roots` asked only whether the data folder's parent is named
  `Saba Center`, which a copy of the code in a folder of that name passes: the owner's own is
  `F:\Saba\Saba Center`. It asks `settings.installed_app` as well now: the server's window told
  it so (`TGSELL_WINDOW_SHELL=electron`, D237), and the window is what moves the folder, so
  only a server it started has a folder that was moved.
- **A new recovery key finds the backups where the folder took them**
  (`backup._folders_chosen_before`, `data_folder.now_at`). Not on the review's list: it called
  the record of the folders backups were written to harmless, since the default folder is
  always looked in. Read against the screen that uses it, it was not. That record, and the
  audit of the folders chosen, name the old folder on every PC that ever made a backup; after
  the move it is gone and so is the folder above it, which is how a second disk unplugged
  looks. So every new recovery key would have said *Not reached, so still opening with the old
  key: ...\TG Sell Automations\data\backups. Make a new key again once it is back*, for a
  folder that never comes back, and would have passed by the sets in a folder chosen beside
  `data` and since replaced. Neither record is rewritten (one is the audit); what reads a
  folder out of them asks where it is now. A folder that is there under the old name as well,
  one a person put back, is still looked in, as it was.
- **A refused move is tried again in the same start** (`desktop/datafolder.cjs`). *Restart to
  update* runs the new installer out of the old folder itself
  (`<data>\updates\Saba-Center-Setup-0.2.4.exe`, D247), and the installer opens the new
  version while it is still ending. Windows will not rename a folder a running program was
  started from, so the first start of all, the one that matters most, was likely to be refused
  and to run on the old name. It is looked at again now, five times over about three seconds,
  the whole table each time; still refused, the app opens the data where it is and the next
  start tries again, as before. The wait holds the thread on purpose: `main.cjs` finds the
  folder before it asks for Electron's single-instance lock, which is keyed on the folder, and
  that order stays (Electron may make the folder it is given). Looking afresh settles two
  starts at once as well: a start that was refused finds what the other moved and opens the
  same folder, where it used to fall back to the old name, miss the lock, and begin an empty
  folder beside the data.
- **A move says where the data was.** `moved-from.txt` in the new folder: the old path, the
  time, and the version that moved it. For a person who finds the old name gone; nothing reads
  it.
- **Two databases are said on screen, once** (`bothFoldersNotice`, shown by `main.cjs`). With
  each folder holding a database the new name wins, as before; that was said only in
  `desktop.log`, which nobody opens, and it is the state a PC put back on 0.2.3, or a second
  copy still on it, leaves behind. The answer carries `bothHoldData` now, and once the app's
  window is on screen a box over it names both folders: the one in use, and the one left
  exactly as it is. It is remembered in `both-folders-said.txt` in the folder in use, by the
  left-alone folder's path, so it is said one time. Nothing about the start waits for it.
- **The uninstaller names every folder a Yes deletes** (`desktop/build/installer.nsh`). It
  asked about whichever folder *was there*, the new name first, and a Yes deleted the folder
  under the old name as well with nothing said of it. Were the program itself installed into
  `%LOCALAPPDATA%\Saba Center` (the installer lets the folder be chosen), the question named the
  program's folder as the data, and the data under the old name went unnamed. The data folder
  is now the one that holds `data\app.db`, as the app itself chooses: the new name when it does,
  or when neither does and it is there; else the old name. When both folders are there, both
  are named, the data folder first: in the question, which says that Yes deletes both, in what
  is said when they are kept, and in what could not be deleted whole, which names each folder
  that is left. No is still the answer Enter gives (`MB_DEFBUTTON2`, `/SD IDNO`).
- **Tests:** `tests/test_stored_paths_follow_the_renamed_data_folder.py` (a follow that raises
  half way: the app starts, nothing is left half-changed, the next start follows; the installed
  app's own start, with nothing stood in; a folder beside `data`; a failed and a dead import,
  each still saying when it gave up; a copy of the code in a folder named `Saba Center`; a
  *Backup folder* read before the follow), and
  `tests/test_a_new_recovery_key_retires_the_old_one_here.py` (a real data folder with three
  backup sets, renamed as the window renames it, the app started on it, the owner signed in
  with the same password, a new key made: every set is reached, none is named as left).
  `desktop/datafolder.test.cjs` (real folders, a rename that throws as Windows' does, a wait of
  the test's own: refused five times, refused twice and then moved, moved by another start
  during the wait, the note, the two databases and their notice said once) and
  `desktop/main.test.cjs` (the box over the app's window once it is ready, and not at the next
  start). `tests/test_the_installer_and_uninstaller_ask_what_they_should.py` walks the
  uninstaller's macro line by line over real folders, which nothing did before: until now its
  tests matched the include as text and compiled it. Ten states of the two folders, each asked
  with No and with Yes; an update, a silent run, `--delete-app-data`, another copy installed,
  and a folder that cannot be deleted; and what is named is exactly what is deleted. Each was
  watched to fail with its fix taken back out.

### D254 — A delivery key says whose accounts it sends: the team's own, or a client found on sabamobela.com; the Account ID is shown

*2026-11-30. The owner, on center.sabamobela.com: "Create API for imports accounts or select all
options then can't create API. There need provide the Account ID. But in UI of any pages i can't
see the ID. In User Profile page need show the ID", and "At first we need fix the Imports accounts
via API, API create workflow". Asked whose accounts a key should deliver, he chose **the team's
own and a client's** ("Team + client").*

- **What was wrong, reproduced on the live site.** New key → *Import preset* (or every
  permission ticked) → *Create* stayed off: "Choose whose files this key will send."
  `GET /api-keys/clients` answered `connected, may_tie, items: []` -- the hub had met no client
  -- so D252's picker offered only a box: "Their ID: the last part of their page's address in the
  website's Admin Portal". The website's client page had shown the ID with a Copy button since
  2026-11-25, but nothing here said so, and nothing anywhere showed a person their own. Under it:
  1. *An id pasted was checked for its shape only.* `_make_known` made a hub tenant of any UUID,
     so a typo, or a member of staff's own id, became a "client" nobody was.
  2. *The team's own stock could not be delivered to by key.* D252 offered no house, and the
     hub's center door refused it (`NOT_A_CLIENT`); a team member with files and no desktop app had
     no way in but a client's name.
  3. *The dialog offered every permission on a server,* where a key reaches only delivery, live
     prices and the MCP's reads (D211). Ticking everything ticked `imports.run`, which demanded
     a client; the rest did nothing there.
- **Whose accounts** (`ApiKeyCreate.delivers_for`, `ApiKeyOut.delivers_for`). Where deliveries go
  on to the hub, a delivery key says it once: **`team`** -- the team's own stock -- or
  **`client`** with the client's Account ID. Never both (`key.whose_both`); either needs
  `hub.manage`, as tying did (D234); on a site with no hub neither is said (`key.no_hub`).
- **The team's own key goes to the house** (`api_keys.HOUSE`, `app/hub/staff_intake.HOUSE`).
  Stored as the hub's *word* `house`, never an id: center needs no house id (the hub draws it,
  D235), and an id -- pasted or chosen -- can never reach the house; a UUID that is the house's
  own is still refused as before. The hub resolves the word with `house_of` and the batch is
  center's as any other (`source` `center`, the key named, no computer, nobody signed in), only
  under the house. This amends D252's "the house is never offered": it is still never offered
  *as a client*. The upload page's key check says "goes to the team's own stock at the hub".
- **A client is found, not pasted** (website CG-17). `GET /api-keys/clients?q=` asks
  sabamobela.com -- `GET /api/v1/center/clients`, as the person making the key, with their own
  website session -- for clients by name or email, each with what the hub holds for them;
  without `q`, the hub's and the keys' clients as before. Only a team project's member with
  *Clients: View* (`customer:read`) may ask; the website answers under its client list's rules
  (no staff, never the first System Admin, closed left out).
- **An Account ID is confirmed before anything is tied** (`GET /api-keys/clients/{id}`, and on
  create and update). Asked of the website (`GET /api/v1/center/clients/{id}`): not a client
  (`key.client_unknown`), closed (`key.client_closed`) and blocked (`key.client_suspended`) are
  refused, in words that say what to do. The website out of reach, the person's website session
  ended, or *Clients: View* missing: a client the hub already holds is tied as D252 allowed;
  any other is refused, to try again (`key.client_unconfirmed`, 503). No label given: the
  client's name on the website.
- **Deployment order cannot strand a client.** The website answers an address it does not have
  with the very `NOT_FOUND` it would give a missing record, so its lookup's "not a client" is
  its own code, `CLIENT_NOT_FOUND`, and center reads a plain `NOT_FOUND` from the lookups as *the
  website does not answer this yet* -- the fallback above -- never as *no such client*.
- **The person's own website session, kept whatever the request does.** Asking as the person
  may spend their refresh token for a new pair; it is done in a transaction of its own and
  committed, so a key refused afterwards does not lose the new token and sign them out.
- **On a server, only what works from another machine** (`ScopeOut.remote`). Read off the code,
  not listed by hand: what the routes another device may reach ask for (`deps.REMOTE_ROUTES`:
  `imports.run`, `prices.read`) and what the MCP's read-only tools ask beyond that (`audit.read`,
  `hub.read`). The dialog offers only these there; `POST` refuses the others
  (`key.scope_not_remote`). On a PC nothing changes.
- **The Account ID is shown.** Center's *My account* shows the person's Saba MoBeLa Account ID
  with Copy (`users.website_account_id`, migration `b6d1e8f3a9c2`, from the website's
  `MemberOut.account_id` at every sign-in, hand-off and check). The website shows it on *My
  account* and as *Account ID* on a client's page and list (its CP-16). The key dialog shows a
  chosen client's whole Account ID with Copy and *Open in Admin Portal* (`session.website_url`).
- **Send by API.** *Key created* for a delivery key says whose accounts it sends and gives the
  two requests a partner's program makes: `GET /api/v1/imports/key` and
  `POST /api/v1/imports/upload` with the key as `x-api-key`.
- **Tests.** `tests/test_center_reads_the_hub.py` (team key, both refused, search, confirmation
  and its three refusals, default label, a website without lookups, a member without *Clients:
  View*, remote permissions, My account's id), `tests/test_an_upload_key_is_tied_to_a_client.py`
  (team keys in the service), `tests/test_the_hub_takes_a_clients_files_from_center.py` (the
  house by its word, and a suspended house, on PostgreSQL), `keyClients.test.mjs`.
- **An independent review, the same evening, and what it changed.** (1) *A team key could not be
  rotated*: `rotate` handed the word `house` to `mint` as a client's id, which refused it, so a
  leaked team key could never be given a new secret -- it rotates as the team's now, tested.
  (2) *A client chosen and left could still be sent*: the dialog kept the id while the picker,
  shown again, started empty; leaving *A client* (or unticking delivery) forgets the client now
  (`chooseWhose`). (3) *A name filled in for one client followed the key to the next*: a name
  the dialog filled is replaced by the next choice and cleared by *Change*; one the person typed
  stays. (4) *Only a 401 is a website session that ended*: the website's rate limit and other
  refusals are "try again", not "sign in again"; a search is two characters once its blanks are
  gone (`key.search_short`). (5) *A garbled answer is not "no such client"*: a 200 with no client
  in it is the website not answering. And (6), the risk behind "the new token pair is always
  kept": the keepalive job now commits person by person (`center_keepalive.run`), so one slow
  check never holds the write lock until another person's commit fails and loses the refresh
  token it had just spent. Left as decided (D252): with the website out of reach, a client the
  hub already holds is still tied -- including any phantom tenant made before D254 from a pasted
  id; a one-off clean-up of hub tenants with no batches would close that.

### D255 — The upload page is the key's own address, and nothing for anybody else

*2026-12-01. The owner: "https://center.sabamobela.com/upload ... also update url, we need add
more security, so ... Using direct API keys in the urls, without api key if someone hit the urls
Then nothing to shows".*

- **What it was.** `/upload` drew the delivery page -- the form, the name Saba Center, the API it
  talks to -- for anybody who opened the address; the key was typed in, or carried after `#`
  (`/upload#key=…`), which the server never sees and so could not refuse on. The old
  `/api/v1/imports/upload` (GET) drew the same page.
- **What it is.** A delivery key's page is `/upload/<key>`. The server draws it only for a key
  that is live (not revoked, not expired, its secret right) and may deliver (`imports.run`);
  `upload_portal.opens`, which counts as a use of the key like every keyed request. A key that
  may deliver but is not ready (no client yet, D252) still opens it: the page says what to ask
  the team for. **Everything else under `/upload` -- `/upload` itself, `/upload/`, a wrong,
  revoked, expired or prices-only key, `/upload/<key>/anything`, `/upload?key=` -- and the old
  `GET /api/v1/imports/upload` answer one bare `404 Not Found`** (`upload_portal.nothing_here`):
  no page, no name, the same for every reason, so the address says nothing about what is behind
  it. On a PC nothing reaches it from outside, as before (D219).
- **The key in the address, kept from what reads addresses.** The page's script reads the key
  from the path and sends it to the API in a header (`X-API-Key`), as before; the API still
  takes no key from a query (`deps._presented_key`). uvicorn's access line and the refused-request
  warning write `/upload/[redacted]` (`infra.logging.address_for_the_log`); the page and the 404
  are `no-store`, `no-referrer` and `noindex`. The page keeps nothing in the browser: *Remember*
  is gone, and what it once kept is wiped. Left as the owner chose: a link is a secret now --
  anybody it is forwarded to can deliver with it, and it sits in the browser's history and in a
  chat's link preview; *Rotate* the key to end a link that went too far.
- **Where links come from.** *Key created* gives `…/upload/<key>` (`mintedLink`); the API keys
  panel no longer offers a *Copy upload link* of the bare address, which would show nothing.
  `GET /system/network/info` says `upload_endpoint: <site>/upload/<key>`. Links made before
  (`/upload#key=…`) show nothing now: send the partner the new link from *Rotate*, or make a key.
- **Opening the page is not a use of the key** (`api_keys.live_scopes`, reads only): the page's
  first request to the API is, counted and rate-limited as every keyed request. A database that
  will not answer is a miss like any other (the 404, never the error page), and no log line
  writes the key: `address_for_the_log` takes it out by its shape anywhere in an address, in
  uvicorn's line, the refused-request warning and the API's error lines alike.

### D256 — BOT - STAR is sent the login code it asks for

*2026-12-09. The owner: "in exe we need work on selling automatically for botstart buyer, our
system can't sell automatically to botstart … deeply explores and analysis about the botstart".*

- **What it was.** BOT - STAR's dialogue (`a7f3c81e40d2`, 2026-09-01) sent the number and waited
  for the receipt, with no `read_otp`: the first reading of the record took *"Account +… received!"*
  as the usual answer to a number and *"Enter the code sent to the number"* as a rare other path.
  So a run sent the number, the bot asked for the code, the code never went, the receipt never
  came, and no run ever sold to this buyer. The operator sold to it by hand, `/start` → number →
  code, about 400 times.
- **What the record really says.** The bot edits its code request into the result once the code
  is in, and a stored message keeps only its last words, so every receipt sits before the code
  that produced it. From 3,273 messages of the operator's account (2026-08-27 → 12-09): 143 ×
  *number, receipt, code*, 51 × *number, rejected, code*, never once *number, code request,
  code*; the 45 requests still standing were abandoned with `/cancel` (`BUYERS.md` §4b).
- **What it is.** `/start` → the prompt → the number → wait for the code request → `read_otp` →
  wait for the receipt (heard as an edit) → `sign_out_required`. Settlement signs out and presses
  *You will get …$* as before. An offer whose code request got no receipt — the code never came,
  a stop kept it back, the code was refused — sends the buyer's `commands.close_code_prompt`
  (`/cancel`), because an open prompt outlives `/start` and reads the next number as a wrong code
  (*"Error, the sent code is incorrect"*). The key is buyer data (**D17**): no other buyer has it.
- **The window.** `verification_seconds` 12h → 25h: confirmations come at about 1h, 6–8h or 24h,
  and 14% were past 12h — a day of false *overdue* notices each.
- **Existing installations** get all of it from migration `c9e4a7b2d5f1`, only where the row still
  holds what the seed wrote (dialogue and window checked apart). `live_runs_enabled` is left as it
  is: on a PC where it is off, the operator turns it on on the Buyers page.

### D257 — Every import reaches the hub; earlier imports are caught up

*2026-12-09.* The owner: *"when user import the accounts files, the all accounts files must be
save in server database, don't keep them locally only"*.

- **What was there (D235).** After an import, its new accounts were written down as an upload
  and the hub turn sent them, sealed, as this computer's. It was a Site Settings switch, on by
  default. A desk that turned it off, and every import from before D235, kept its accounts on
  the desk for good; an import whose upload could not be written down when it ended was lost
  the same way (the failure was logged, nothing tried again).
- **No switch.** `hub_upload.enabled()` is *not on a server* and the environment's
  `TGSELL_SEND_IMPORTS_TO_THE_HUB` (a developer's PC, a test) -- nothing a person sets. The
  definition left `app_settings`; a row kept from it is never read. Site Settings shows only
  *Work from the hub*.
- **Caught up.** `hub_upload.catch_up`: every import with no upload (and something imported or
  resolved) is queued through the same `queue`, with `still_here`: only accounts still in the
  inventory -- never sold, never set aside -- and, as always, never one sent, waiting, or held
  under a lease, never an import of the hub's own files. Asked from the scheduler's minute
  (`jobs._has_a_turn`, in a savepoint of its own), at most every 10 minutes, so the hub turn is
  queued as soon as there is something to send.
- **Unchanged:** the sending itself -- sealed on the desk, sent while the vault is open and
  somebody is signed in (a password sign-in is bound as the browser's is), tried again while
  the hub is out of reach, parked with the hub's sentence when it refuses.
- **Limits.** An account whose import row was deleted (`accounts.import_id` set null) has no
  import to catch up by and is not sent. A desk nobody signs in on sends nothing until somebody
  does.

### D258 — Update before the sign-in; one sign-in screen with both ways in

*2026-12-09.* The owner: *"if our exe update with new versions then when user open the exe there
before login page show the app update UI page"*, and *"after install user need login, there need
to show login with and also email and password"*.

- **Update before the sign-in.** A downloaded, checked update (D247) is offered on the gate,
  before the sign-in faces: *Update Saba Center* -- *Update now* or *Not now, sign in*.
  `POST /system/update/install` no longer needs a sign-in (this machine only, as the rest of
  `/system/update`): it installs only the version the website named, by its SHA-256, which
  closing the app installs anyway. The window reads `/system/update` every 5 s (was 30 s) and
  hashes the installer again only when its path, size, time or expected hash changes
  (`desktop/update.cjs` `rememberingVerifier`).
- **Checking still needs a sign-in.** The website's `/center/update` answers a signed session
  only, so a PC nobody has signed in on learns of a new version after the next sign-in (and
  the 6-hourly check). A public *newest version* answer would need a website change.
- **What changed, said once.** Each start notes its version (`update.version_seen`); the first
  start of a newer one keeps `update.just_installed` `{version, from}`, returned by
  `GET /system/update` as `installed`, until `POST /system/update/installed/seen`. The gate
  shows *Saba Center is up to date* with the notes the app carries for its own version
  (`app/web/src/features/account/whatsNew.ts`; a test holds that the version being built has
  notes).
- **One sign-in screen.** Where the browser sign-in can work (a vault exists, D210), *Sign in
  with Saba MoBeLa* is the screen's first button and the email and password form is under it,
  no longer behind a link. The first sign-in on a PC is the password's, and says the browser's
  button comes after it.

### D259 — A member's Telegram and proxy accounts on center come to their PC

*2026-12-09.* The owner: on `center.sabamobela.com/profile` a member has connected their
Telegram accounts and proxy account, and after installing the exe *"currently user need again
telegram and proxy account connectaions, why ??"* -- *"Each member they connected their own
telegram and accounts and proxy, some times proxy accounts can be same"*. Asked how a Telegram
account should come over, the owner chose **center approves the PC's own sign-in** over copying
center's session.

- **Whose.** Read from center's own record (`audit_events`, never pruned): a member's usernames
  (`users.website_account_id`), every `seller.connected` / `proxy_provider.connected` by one of
  them since that account or provider was last disconnected or deleted. A proxy account two
  members connected is both members'. No new table: every connection made before this is
  covered as it stands.
- **Center's door** (`api/desktop_member.py`, the server copy only): the exe's access token is
  bound to its installation key (D210) and issued for `saba-center/tg_sell` as well as the hub,
  so center checks it as the hub does -- the website's Ed25519 keys (its JWKS), issuer,
  audience, expiry, `knd` *team*, and a fresh DPoP proof of the bound key for this method and
  address, used once. The member is the active user with that `website_account_id`; one center
  has never seen is told to sign in there once. No website change.
- **`POST /desktop/connections`**: the member's Telegram accounts, and each proxy account's
  credentials sealed to the PC's delivery key (X25519, the hub's seal, D228): readable on that
  PC alone. **`POST /desktop/sellers/{phone}/approve-login`**: center's session of the member's
  own account approves the PC's QR sign-in (`auth.acceptLoginToken`, as a phone's *Link
  Desktop Device*). Never another member's account (404). Both are written in center's log.
- **Never a copied session.** Two places on one Telegram session is what Telegram ends for both
  (`AUTH_KEY_DUPLICATED`). The PC gets a session of its own; Telegram shows a new login. A
  cloud password is asked once, on the PC (Connects and the setup's Telegram step).
- **The PC** (`bring_connections`, every 10 minutes and at the first tick after the sign-in,
  the seller lane): connects each missing proxy account with the existing connect (which tests
  the gateway), signs each missing Telegram account in through the approval and queues its
  first sync. An account that could not be brought is tried again after an hour: each try is
  a sign-in Telegram sees.
- **Needs center deployed** with this version; until then the PC's call is refused and the
  setup asks to connect by hand, as before.
- **Also found (the owner's "data don't sync properly").** The installed 0.2.3 ended a new
  account's history read at Telegram's first short wait (25 s on this PC: one buyer of four
  read). Fixed on 2026-11-29 after 0.2.3 was tagged (`11f5e43e`, the read waits it out and
  carries on); it ships with the next release.

### D260 — Selling is the exe's; center's Inventory reads (2026-12-09)

The owner: a member "can't selling account or start automatically selling in web ... all the
things we keep in the exe", and the exe takes the updated Inventory "but keep the paginations
in top right of the table".

- **On center.sabamobela.com** Inventory reads the stock, its states and its filters; nothing
  on it sells. No *Sell* on the selection bar, no *Sell by hand* on a row or in the drawer, no
  run console, no queued-run strip, no *Selling #n* button. *Live run* (`/runs`) is a PC's page
  (`PC_ONLY_PAGES`): out of the palette, its address goes to Inventory, the dashboard tile no
  longer opens it. `offeredHere("selling", …)` is the one switch the screens ask.
- **The server refuses it too** (`deps.pc_only("Selling")`, 409 `server.pc_only`): starting,
  previewing and recovering runs, settling an offer, and the four hand-sale routes that preview,
  start, hand over and record. `run_queue.put_on_the_queue` refuses on a server as well, so a
  key or an approval cannot queue a run there either. Stopping a run, cancelling a hand-sale and
  the Sales book (verify, refuse, adjust) still answer: they end or record, they do not sell.
- **In the exe nothing changes** except the page controls: *Rows* and the page stepper sit on
  the table's toolbar, at the top right; center keeps them in the footer.

### D261 — Local mode: a PC checks its own sign-ins while the sign-in server is closed (2026-12-22)

On 2026-12-22 the one server behind `center.sabamobela.com`, `hub.sabamobela.com` and
`sabamobela.com` was switched off over a bill; a server from another provider is planned, with
no date. A PC cloned that day started, and nobody could sign in: D115's seven days are for
somebody who has signed in on that PC before, and on a new one nobody has. The owner: *"we need
to start project and run proejct locally untill we update and the billing issues"*.

- **Local mode** (`services/local_mode.py`). The app answers its own questions to the sign-in
  server, in its own process (`infra.center.answer_here`: a transport in the network's place,
  and no port for another program to ask). Nothing else about a sign-in changes: the lockout,
  the vault, the recovery key, the PIN and the audit trail are what they always are.
- **Only while the server does not answer.** The app asks as it starts: one anonymous
  `GET /api/v1/center/jwks`, a route the website serves to anybody — twice, four seconds and
  then six, on a PC with nobody on it, where the answer decides who becomes its owner. An
  answer from the gateway, a refusal included, and local mode stays off whatever was asked for.
  A 502, or a page that is not the gateway's, is no answer.
- **By itself only where the server has vouched for nobody** (`when-closed`, what a click on
  `start.bat` asks): a PC nobody has signed in on, or one whose people were all made in local
  mode and for none of whom the server has answered since. Where it has vouched for somebody,
  D115's seven days stand — whom a team manager switches off must not come back by pulling a
  cable out — and the window says how to ask for more.
- **`start.bat local`** (`always`) asks for it on any PC started from source: whoever is on its
  list signs in with the password this PC last knew. The in-app *Restart as Administrator*
  carries the word to the new window (`device_permissions.launcher_words`).
- **On a PC with nobody yet, the first person becomes its owner**, with the email and the
  password they choose — the app's own password rule, typed twice on the screen. With the email
  of their Saba MoBeLa account the row is theirs when the server is back: they sign in through
  it, with the code, and keep the role. A different password on the website has the vault ask
  once for the recovery key or the previous password, as after any password change (D115).
- **Nobody else is added.** People come from the website; a stranger's email is refused in the
  words a wrong password gets, and counted towards the lockout the same way.
- **It vouches for nobody.** `users.center_contact_at` stays the server's word alone, so the
  seven days are still counted from its own last answer. A sign-in kept in local mode ends when
  the server is back (`LOCAL_MODE_ENDED`, said as *sign in again*), and its token is never shown
  to the server: with local mode over, the one place tokens leave from refuses one of this PC's
  own making, whichever call carries it (`infra/center._theirs`).
- **Never in the installed app, the packed program, or on a server.** `start.bat` passes the
  word (`serve --local never|when-closed|always`, `never` when it is not given) and `begin`
  refuses it in those three places besides. `TGSELL_LOCAL_MODE=never` in the window switches it
  off for a source checkout.
- **Said where it is seen.** The window says which way the start chose. `GET /auth/session`
  carries `local_mode`: the sign-in screen says why it is not the usual one, asks for no code,
  and offers neither the browser's way in nor *Forgot password?*. The audit trail writes
  `via: local_mode` on the person it made and on each sign-in.

**Rejected.**
- *A stand-in gateway on a port of this PC*, with `TGSELL_CENTER_URL` pointed at it: a second
  program to start and keep running, a door any other program on the PC can knock on, and the
  website's own database to stand up beside it.
- *Lifting the seven days while the server is closed.* It helps only a PC somebody had signed
  in on, and the bound is the team manager's, not a start's to lift.
- *The app's own accounts again* (what D115 removed): a second list of people to keep in step
  with the website's.
- *In the installed app too.* That is the team's copy, on PCs nobody watches; D115's bound is
  the right one there even now.

**Cost.** No authenticator code in local mode: the website holds the secret, so a password is
enough. With `start.bat local`, on a PC that runs from source, whoever is on its list comes in
with a password alone for as long as the server does not answer — somebody a team manager has
switched off since as well, and with the network unplugged as well. That is the off switch D115
rejected, kept to the one place where whoever sits at the PC can already change the code that
checks. The team's installed apps are not helped: each stops signing in seven days after the
server last answered for its person. And every start from source now sends one anonymous
request to the sign-in server.

**Overturned by** nothing that needs doing: when a server answers again, the next start signs
people in through it. If a server that is paid for should end the option itself, remove the
`local` word from `start.bat` and leave `serve --local` at `never`.

### D262 — The shared Claude Code set-up is tracked; a person's own and `.mcp.json` stay out (2026-12-22)

Until this day `.gitignore` kept the whole `.claude/` folder out ("never part of the product"),
and every session began by finding the same things again: which interpreter, which checks,
which lines must not be crossed. The owner asked for a Claude Code set-up made from the project
as it is, with nothing in it the project has no use for.

- **Tracked**: `CLAUDE.md` (what the project is, its commands, layers, rules and hard lines),
  `.claude/settings.json` (permissions and one hook), `.claude/hooks/`, `.claude/skills/`
  (`check`, `records`, `run-app`, `fix-bug`, `release-check`) and `.claude/agents/`
  (`code-reviewer`, `security-auditor`; they report and edit nothing).
- **Not tracked**: `CLAUDE.local.md`, `.claude/settings.local.json` and the rest of `.claude/`
  (a person's own, and session scratch), and `.mcp.json`, for the reason it was already
  ignored: the one this app's MCP server needs holds an API key.
- **Permissions**: the project's own checks run without a prompt. A push, a hard reset, a merge,
  a release, a deploy script and `ssh` ask every time. A forced push, a push to `main`, a commit
  with `--no-verify`, a change of the repository's visibility, any edit under `data/`, and
  reads of what `scripts/scan_secrets.py` forbids in a commit (`.env`, `.session`, `.enc`,
  `.db`, keys, `.har`) are refused.
- **The hook**: after an edit, every tracked `.bat`, `.cmd` and `.ps1` file must still have
  CRLF on every line (`.claude/hooks/windows-scripts-keep-crlf.sh`).
- **Skills, and no `.claude/commands/`**: in current Claude Code a skill is a command too, so
  one folder holds both.

These are guard rails for an assistant, not a sandbox: a permission rule matches the text of a
command, and Claude Code has no sandbox on Windows. The guarantees stay where they were: the
pre-commit hook, CI on `main`, and the owner's word for a push, a merge or a tag.

**Overturned by** a team that stops using Claude Code (delete the files; nothing else reads
them), or by Claude Code changing where it looks for them.

### D263 — A number for sale that a buyer already has is put to a person (2026-12-23)

**D140** holds back a number a buyer has when it is imported, and no door dials one that is not for
sale. One that was in stock and *sellable* before its receipt was read was left: a run dials what is
for sale, and could offer it to somebody else. On the owner's PC, whose books are rebuilt from the
buyers' chats, the receipts are read after the stock. The owner asked for the check, and for a
question before any number is moved.

**Decided.**
- **The app finds them and moves none.** `with_a_buyer.proposal` asks the books
  (`ledger.sold_before`, the import's own question) about every number for sale. Read at each ask,
  so a receipt read a minute ago is in it and a number the buyer refused is not. Nothing is dialled.
- **Two answers, on Inventory** (a banner, and a notice in the bell). *Set aside* files the ticked
  numbers as the import does: no fate, and a dated line naming the buyer. *Keep for sale* is that
  person's word that the buyer does not have them. All are ticked when the list opens. Every number
  is asked about again at the moment the button is pressed.
- **A person's word is about what they could know, not about a time.** *Keep* is filed with what the
  row said (which buyer, which sale, when), and the number is asked about again as soon as the books
  say something else. If they do by the time the button is pressed, nothing is filed. A release by
  hand is the same word, about everything this PC had read by then, so a number released before this
  check existed is not asked about, and one whose receipt is read after the release is, however old
  the receipt. The first form compared the buyer's clock with the click, and hid for good a receipt
  written before the answer and read after it. A release by the app
  (a waiting period that ended, a run that put a number back) is nobody's word. Nor is the drawer
  of a hand sale being closed: that ends the sale, and says nothing about who has the number.
- **A number whose sale stands cannot be kept.** A run does not offer it to anybody else whatever is
  answered here (D140), so *kept for sale* would be untrue and would take its only notice away. The
  answer says to mark that sale refused, which frees it.
- **It is kept on the account's trail** (`released`, for sale to for sale) and in the audit
  (`account.kept_for_sale`), with the name of the person and what the books said. No new column.

**Rejected.**
- *Set them aside by itself.* The owner asked for a question, and the books can be behind: a buyer
  that gave a number back in another chat still has it here.
- *Refuse them in the run instead.* The run would skip a number without a word to anybody, and a
  person's release would have no effect.
- *Ask Telegram who has it.* That is the dial D140 forbids.

**Cost.** Until somebody answers, a run can still offer a number known from a receipt or a chat: the
notice is a warning, not a lock. (One with a sale it skips by itself, D140.) A Telegram account
connected again has its chats read anew, and a number released by hand before that may be asked about
once more. The bell and Inventory read the books each time they are drawn: 0.05 seconds for 2,000
numbers for sale and 40,000 messages, 0.5 for 20,000 and 200,000. An index serves it
(`ix_buyer_messages_event_phone`, migration `d1a6f3c8b047`).
**Reconsider if** the list is always answered *Set aside*: then the app may do it, and say so.

### D264 — A stock is counted, never loaded; a pre-scan is asked for, then asked about; folders are a queue (2026-12-23)

The owner imported more than 40,000 account files and the app stopped answering: Inventory did not
open. They also asked that ten or twelve folders can be handed over at once, and that the pre-scan and
the import be thought through again. The data folder and the log of that start were not at hand, so
the causes were looked for on a scratch database of 40,000 made-up accounts and 40,000 exits, by timing
every request the pages make by themselves (`bugs.md`, 2026-12-23, D264). Thirteen were found, and none
is a slow disk or a slow database. One request raised an error past 32,766 accounts; the others built a
Python object for every account or exit, or asked one question a row. The worst: the count in the
footer of every page, asked every 30 seconds, answered *too many SQL variables*; the list of exits
took 62 seconds and 40,004 statements; the proxy account card 17 seconds; the bell 2 to 9. Each is
asked again on a timer, in the one process that also runs the worker.

**Decided.**
- **Count, never load.** A number on a page is a count the database gives, by groups where there are
  several. Nothing builds an account, an exit or an import's row in order to count it. A statement's
  time is not a request's: the bell spent 134 ms in the database and 4 seconds in Python.
- **No statement names one value for each account.** SQLite takes 32,766 names in a statement. A set
  that grows with the stock is a subquery, or is asked in parts of 900 (`infra/db.in_parts`).
- **A page reads its own page.** The list reads the exits and the readiness of the rows it shows.
  Filters and the order are the database's, so a list that is cut can still be searched whole. A
  table puts rows in an order of its own only when every matching row is on the screen.
- **An answer has a size, and says what it left out.** The list of exits answers 500 rows (1,000 at
  most), an import's review and its report 1,000, the health scan 200 exits, the imports in flight 30.
  Rows that need a person come first, the counts are of everything, and the answer carries how many
  rows it left out (`items_left_out`, `matching`). An import's spreadsheet still has every row.
- **Work that takes long is asked for, then asked about.** A pre-scan is started
  (`POST /imports/prescans`), followed (`GET /imports/prescans/{id}`: its stage, the pairs read, the
  pairs in the folder) and can be given up (`DELETE`). It is kept in memory (`services/prescans.py`):
  it writes nothing and decides nothing, and after a restart the page asks again. One folder is read at
  a time, by eight readers; a sidecar is opened once; at most 48 of a folder's exits are tried, and the
  answer says how many of how many. Fifty may be unfinished at once, one request's worth of folders;
  one more is refused (409), not left to wait. A check of more than 100 exits is queued in parts of 500, the
  failing first (`POST /proxies/check` answers 202), and no longer dials every exit inside the request.
- **Several folders are one request and one queue** (`POST /imports/batch`, 50 at most). Each folder is
  still its own import, with its own run, report and health scan. The import lane takes them one after
  another, in the order typed. A folder that cannot be read is answered in its place and holds nothing
  up; one typed twice is one import. Every folder is looked at before anything is written, so the
  database's one writer is never held while a disk is read. The wizard's box takes a folder a line,
  pre-scans them into one table, and a *Queue* card shows what runs and what waits, and stops any of it.
- **Inside one import, several pairs are in hand at once** (`TGSELL_IMPORT_PAIRS_AT_ONCE`, 4). Most of a
  pair's time is the disk confirming three files, which threads wait for side by side. A pair is still
  its own lock, transaction and commit, and the rows are written one pair at a time.
- **Queue work is asked of an index and written in one statement.** `enqueue_many` queues the health
  scan of an import at once: 0.5 s and 14 statements for 3,334 accounts, from 3.7 to 5.7 s and 6,669.
  Migration `e7b2c4a9d615` adds four indexes: for the claim, for the scan's poll and for the list's
  order. One claim with 36,670 tasks waiting: 12 to 16 ms, from 66 to 93.
- **A backup waits for the folder being copied, and holds only the next folder and the next run.**
  A drain no longer begins under an import, as it never began under a run (2026-11-01): the checks,
  the prices and the chats go on. The import lane and the sell lane take nothing new
  (`worker.HELD_WHILE_A_FOLDER_ENDS`), and the drain begins when that folder ends. The next run is
  held with the next folder because a run begun in that wait is hours the backup then waits for, and
  a folder that ends under a run lets the next folder in. Under a run that is already going nothing
  is held, the folders included: a backup falls due every hour and a run lasts several, so a hold
  begun under one would keep every folder out for the rest of it.

**Rejected.**
- *Twelve imports at the same time.* SQLite has one writer and the vault one disk: they would wait
  for each other, and a number in two folders would be taken by whichever came first. The lane's
  width is still a setting (Site Settings, 4 at most) for whoever wants it.
- *A table that draws only the rows on the screen.* The 62 seconds were the server's, and so were
  the bytes. The page must not be sent 40,000 rows in the first place.
- *Keep the counts for a minute.* A person acts on these numbers, and a count that is wrong for a
  minute after *Set aside* is a new defect. Asked each time, the stock's count is 0.6 s.
- *A pre-scan as a task in the queue, kept in the database.* A lane's slot, a row and a retry are
  for work that must not be lost. A pre-scan is a question about a folder.
- *Another database.* Nothing measured was SQLite's. With the plans right, a page of a stock of
  40,000 is read in milliseconds.

**Cost.** A list that is cut needs a filter, or the spreadsheet, to reach the rest. A restart forgets
a pre-scan. *Check exits* on a large pool answers "queued", and what it found arrives as the list is
asked again. A backup can wait as long as one folder takes to copy, and as long as a run that is
going, as it always could; a run asked for in that wait starts after the backup. Four pairs in hand
are four threads and more of the disk at once. Dialling 40,000 accounts or exits is still hours: that time is
the network's. Measured and left as they are: the stock's count, 0.6 s every 30 s on every page at
40,000 accounts, and the filter panel, 0.5 to 0.6 s (`todo.md` §50).
**Reconsider if** the stock passes a few hundred thousand (the counts would then be kept as they
change), or if folders must be copied side by side.

**Changed by the review of the same day** (`bugs.md`, 2026-12-23, *found in review*): the batch
request looked at each later folder with the database's writer held; a backup waiting for a folder
lost its turn to a run begun meanwhile; nothing counted the pre-scans asked for at once; the exits
table still sorted and filtered five hundred rows in the browser; the report's *Refused* was the
size of a page of 200. The bullets above say what is true since.

### D265 — The books are given out as a workbook a script writes, with no phone number in it (2026-12-25)

An export of the records for an accountant was offered, and the owner said to go ahead. The app's own
`GET /sales/export.csv` is a row for each sale, for a program, and it could not be added up: a refused
sale read as income, and a correction (**B19**) was not in it (`bugs.md`, 2026-12-25; mended that day).

**Decided.**
- **A script, not a page.** `scripts/export_books.py` writes one Excel workbook: a summary by buyer,
  the same by month, every sale, every correction, and the newest balance each buyer showed. It reads
  four tables through a read-only connection, needs no vault, and leaves the data folder as it was.
- **The money is counted as the Sales page counts it.** A test asks `/sales/summary` and compares.
- **The column is *Credited*, not *Received*.** A verified sale is a buyer saying that it added the
  money to a balance it keeps. The app records no withdrawal, so nothing in it says what reached a
  bank or a wallet, and the workbook says that under its first table.
- **No phone number.** A sale is named by its number in the books, and a number inside a buyer's
  words, in the reason of a correction, is taken out.
- **Outside the repository** unless told otherwise, so that it is never committed; and a file that is
  already there is not written over.
- **`paid_cents` in the sales CSV is what the page calls *Paid*,** corrections included and nothing for a
  refused sale. Its meaning changed rather than a right column being put beside a wrong one: whoever
  adds up the column named *paid* must get the page's total. The first figure is `booked_cents`.

**Costs.** The script names the columns itself, so a migration that renames one has to change it; its
test runs on a database at head and fails then. A program that wanted the booked figure from the CSV
reads `booked_cents` now.
**Reconsider if** the app comes to record withdrawals, or the export is wanted on a page.

### D266 — Live runs is one switch: a run that may sell may settle (2026-12-26)

*At the owner's ask. Amends **D53** and **D93**, which gave a live run two switches.*

Every buyer's card had *Live runs* and *Auto-settle* side by side. A run needs both, so the second could
only ever be the reason why the first did nothing, and the sell dialog listed two things to go and turn on.

**Decided.**
- **One switch, *Live runs*.** Turned on, it sets `live_runs_enabled` and
  `supports_automated_settlement`; the server does it (`buyers.set_live_runs`), so no caller can do half.
- **The question names both.** Before it goes on, the page says that a run sends real accounts, and that it
  signs them out by itself, which deletes the session.
- **Off stops new runs and nothing else.** A number a run has handed over is paid only once it is signed
  out, so the leave to settle stays. Clearing it would strand accounts at a buyer.
- **Anything less than both is off** (`buyers.sells_live`, and the same in the page). A buyer that the two old
  switches left half on is off until somebody presses the one.
- **The two columns stay.** They are asked at different moments, and a marker edit still turns off live runs
  alone (**C1**). The API still takes `supports_automated_settlement` by itself.

**Costs.** *Let runs sell, and let me settle by hand* can no longer be chosen on the page. Nobody had it:
all four of the owner's buyers had both on.
**Reconsider if** a buyer comes that a run should hand numbers to and a person should settle.

### D267 — *Ready* means that a run would take it, and that includes the age of its last check (2026-12-26)

*The owner's word: "start the Ready accounts that every run skips". Amends nothing; completes **D175** and the
readiness checks.*

A run passes over a number whose last check is older than *Re-check accounts older than* (seven days). The page
called it *ready*, counted it in *Ready to sell now*, and nothing checks it by itself (**D175**), so it stood there,
green, until somebody guessed.

**Decided.**
- **The age is a check of its own** (`stale`, after `alive`), with its own words: *check too old*, *verify it again*.
  It is asked only of a number that signed in, so a dead one is told that and not its age.
- **One figure.** The page and the run read the same setting, and a test holds the two answers against each other.
- **Nothing is checked by itself.** The words say what to press. Dialling the stock to keep it green is what
  **D175** stopped.
- **A number that is not for sale is told that first** in the side panel (`for_sale`), with no best price beside it.

**Costs.** The *ready* count falls when a week has passed with no check. It was not true before.
**Reconsider if** the week proves too short for stock that does not move.

### D268 — The Inventory list is counted, sorted and added up whole, by the server (2026-12-26)

The page did half of it: *Worth*, *Account*, *Buyer*, *Verified* and *Window* were filtered and sorted among the
fifty rows in hand, and *ready* and *Worth* at the bottom were of those fifty. Past one page the answers were wrong,
and *No row matches* stood over a list with nine matches on page 3.

**Decided.**
- **What the table says of the list is asked of the list.** Filters, orders, menu counts and the two sums at the
  bottom come from the server (`services/inventory_facts.py`); each menu counts under every filter but its own.
- **An order of asking, said once.** A sale is *verified*, then *refused*, then *blocked*, then *waiting*, for the
  row, the filter and the count (`status_of`).
- **What the page still does alone says so.** *Buyer said* is free text; its heading reads *(this page)* when there
  is more than one.
- **A link opens where its rows are.** With any filter in it a link opens on *All*, and so does Ctrl+K; only a plain
  link opens on *Active*. A tab keeps the filters that mean something on it and drops the rest.
- **An old address still works**: `col.<key>` is read as the filter it became.

**Costs.** Each new column needs its filter, order and count on the server. `GET /accounts/facets` does more.
**Reconsider if** the facets answer becomes slow on the real stock (§50 has its timings).

### D269 — An import takes a pair under one number, gives it an exit, and does what its pre-scan said (2026-12-26)

*From the first import on the owner's PC (`todo.md` §52). Completes **D99** and **B1**; changes neither.*

A file's name was the account's number, and nobody asked the `.json`. An account without a proxy was taken in and
then never dialled (**D99**), so it waited for ever. The pre-scan and the import each had their own rules, and
three folders in seven were counted differently.

**Decided.**
- **The name and the `.json` must agree.** When they name two numbers the pair is held aside under the one in the
  `.json` (`collision`), and the pre-scan says so before anything is copied (`two_numbers`). Windows' own marks of a
  copy, ` (1)` and ` - Copy`, are not digits of a number. A name with no number takes the one in the `.json`.
- **A session is held once.** Where a file's name is all that says whose a session is (one with no `.json`, or a pair
  whose two files name two numbers), its key is held against every session in the folder, and against the stock under
  each number the name holds. A copy is not taken in, and its row says of which session it is one. A whole pair is
  taken before a lone file, so what is left out is the copy, whichever comes first by name.
- **An account that arrives without an exit is given one** from a connected proxy account, the default first, in the
  number's own country, before its first dial. With none connected it waits, and the page says what to connect.
- **The pre-scan asks the import's own functions**, so that what it promises is what happens.
- **What was not read is said**: too deep, or could not be opened. Unrelated files are one line.
- **An unpacked archive goes after half an hour** if no import took it (`tidy_unpacked`): it holds sessions anybody at
  the PC can read. The archive itself stays.

**Costs.** A pair whose name was mistyped is no longer taken in by itself: a person has to look. The exit an account is
given uses the owner's traffic, as any other exit does. An account keeps no mark of its key, so two copies are not
seen: one that comes on another day under a name with nothing of the number in it, and two whole pairs with one key
that each name a number of their own (`todo.md` §56.3).
**Reconsider if** a registrator is found whose file names are a serial number that looks like a phone number.

### D270 — A batch has a Batch ID of five digits, and the Imports page says each thing once (2026-12-26)

*The owner's words, over a picture of the page: "in first column rename keep Batch ID and the batch id always unique
and 5 digit of numeric value", and "lots of columns, merge, keep the important ones".*

Imports were `#1` and `#2`, in eight places. The history had nine columns, and four of them said the same thing twice.
Over a batch of 50 the page read *41 admitted · 30 sellable now · 5 cloud password · 9 refused*: two of the four are
inside the first, and six accounts were in none. The owner held the 30 against Inventory's 34, which is every batch.

**Decided.**
- **The Batch ID is `10000` + the import's row number** (`domain/batches.py`, and `components/batchId.ts` for the page;
  a test holds the two together). No import is ever deleted, so no number is given twice and nothing has to keep it so.
  There is no column and no migration, and every import taken before has its ID. Links keep the row number
  (`?import=2`).
- **It is the one name**, on every screen, in the inventory CSV (`batch_id`, where `import_id` was), in the report's
  file name (`batch-10002-report.csv`) and in the note a batch goes to the hub with.
- **Figures that stand side by side are parts of one total** (`batchWords.ts`): *for sale · in 2FA Waiting · not proved
  yet · held · sold · set aside · dead*. What the others leave over is *set aside*, so they are always the whole.
- **One card says what a batch came to**, over the folder box, at the end of an import and at the head of its report. It was a
  banner, four tiles and a second banner, and each counted something a little different.
- **Columns:** the history 9 → 5, one folder's pre-scan 6 → 3, several folders' 9 → 5, the report 4 → 3, the deliveries
  6 → 4. What left the history is in its column menu.
- **Four steps.** The review is the pre-scan's answer, and its button is at the top, over the list.
- **An empty folder is no batch.** Of several folders, those with no account file in them are said and left out.

**Costs.** Whoever reads the inventory CSV by the name `import_id` has to change it. From the 90,000th import an ID has
six digits.
**Reconsider if** imports are ever deleted, or two installations' batches are put in one list: each counts from 10001.

### D271 — A check of the exits has a lane of its own (2026-12-26)

*Completes **D74** and **D264**.*

*Check exits* on 40,000 exits is eighty tasks of 500. They were in *Housekeeping*, one wide, so every hourly pass (2FA
dates, retries, clean-up) stood behind the last of them.

**Decided.** The lane `exits`, one wide (`lane_exits_width`), for `check_proxies` alone. It dials the exits themselves and
writes each one's own row, so nothing in another lane waits for it or is written over by it. A backup still waits for it, as for
every lane.
**Costs.** One more connection to the database at the same time.
**Reconsider if** the check is ever made to change which exit an account has.
