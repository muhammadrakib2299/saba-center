# Saba Center

*Formerly TG Sell Automations — renamed 2026-11-13 (**D116**).*

An operator tool that turns a folder of registered Telegram accounts into **recorded,
reconciled sales at the best available price** — with the smallest possible chance of
destroying an account or losing track of money.

It succeeds the selling half of **SABA MoBeLa V0.1** (Windows desktop: Python + Telethon +
`eel/bottle/gevent` on `127.0.0.1:7777`), audited 2026-08-23. That audit is preserved in
[`docs/audit/2026-08-23/`](docs/audit/2026-08-23/).

> **2026-11-13: TG Sell Automations is Saba Center.** The name a person reads (**D116**) and the
> website's look, app-wide — red, square corners, Archivo titles, the four-square mark (**D117**,
> **D122**); one first-run journey with no step strip (**D118**); no banners — the status strip says
> it (**D119**); device access in two boxes (**D120**); the app's own motion for loading and welcome
> (**D121**); *TG Lab* is **Account Lab** and *Settings* is **App settings** (**D123**); one close
> button (**D124**). The repository is `muhammadrakib2299/saba-center`. The sign-in gateway,
> `center.sabamobela.com`, went live in November 2026 and is **closed since 2026-12-22**.
>
> **Status (2026-12-22): the server is closed, and the project runs from source on a PC.** The one
> server behind `center.sabamobela.com`, `hub.sabamobela.com` and `sabamobela.com` was switched
> off over a bill that day; a server from another provider is planned, with no date. Until one
> answers, `start.bat` on a PC is how the project runs. Where nobody has signed in on that PC yet
> it checks the sign-in itself — **local mode** (**D261**) — and `start.bat local` asks for that
> on any other PC. The installed apps sign in for seven days after the server last answered for
> their person, and no longer; center's copy, the hub, deliveries, updates, releases and deploys
> wait for the new server. `docs/OPERATIONS.md` §13 has what works meanwhile, what was on the old
> server and is not in git, and where the pieces of a new one are. `origin/main` is `c807c6c0`
> (PR #162, the last deploy, 2026-12-09) and `dev` is ahead of it; version `0.2.4` is on both
> and not tagged; desktop `v0.2.3` is the newest release.
>
> **As it ran until that day (state of 2026-12-09):** The
> platform runs across `center.sabamobela.com` (Docker, FastAPI, server-only Hub, AI Assistant,
> Remote MCP, API keys, Account Lab), `hub.sabamobela.com` (`app/hub/` PostgreSQL 18 multi-tenant
> fleet & sealed intake with RLS), team Windows desktops (`desktop/`, `v0.2.3` with **D247**
> self-update; `0.2.4` on `dev` moves the data folder to `%LOCALAPPDATA%\Saba Center`, **D251**), and `client-desktop/` (*Saba MoBeLa Desktop* v0.1.0). Sign-in uses `sabamobela.com`
> two-step auth (**D207**), optional *Keep me signed in* PIN resume (**D208**), and browser PKCE +
> DPoP (**D210**); reverse tunnels (`tunnel.bat`) were removed in **D219**. Recent 2026-11-29 updates
> shipped buyer-history FloodWait/busy deferral + Imports copy-completion guard + hub job lanes
> (`11f5e43e`), held-2FA immediate removal + cross-computer hub offer marks + multi-select Inventory
> column-header filtering (`bbd2c4d5`, `56f83cf1`), redesigned Live Runs & fast SSE streaming AI
> Assistant (`/assistant` moved after `/api-keys`, `734ade45`), unified Inventory footer (`56f83cf1`),
> and hairline sidebar dividers without group labels (`c8992f8c`). The release gate runs `pytest`
> and the `client-desktop` tests again (`a648b248`, ending the `380aad73` skip).
>
> **The workflows close their own loops** (§220–§228, 2026-09-15). Work that used to stop and
> wait for a person now finishes on its own, and the things that cannot be automated safely are
> the only things that ask:
>
> * **The cloud-password path runs end to end.** An account Telegram wants a two-step password
>   for is picked up by an hourly sweep, parked in **2FA Waiting** with Telegram's own date,
>   asked again on the day, and comes back to **Active Stock** re-verified — with nobody
>   clicking anything (**D59**, §222).
> * **A bad number no longer stops a batch.** A run's circuit breaker now asks *whose* failure
>   it was: a dead session is skipped, a broken machine still stops the run (**D82**, §223).
> * **Work that dies gets an answer.** Telegram's verdict is filed as a fate, a transient
>   failure is retried once, and anything unfamiliar is left for a person (§224).
> * **A nightly pass asks whether the database still agrees with itself** — sales without their
>   offer, stock set aside as dead that still signs in, waiting rows with no date (§225).
> * **A run signs out our device and nobody else's** (**D83**, §227).
> * **`GET /state`** answers *how is this installation doing* in one machine-readable document
>   (§228).
>
> **Safe mode is a switch, not a file edit** (§106, **D48**). It lives on a Site Settings page
> with the other runtime settings, kept in the database: there is no `.env` (**D101**). The one
> destructive step — signing an account out, which deletes the credential — opens only for a
> sale the operator confirmed, only for those accounts, one at a time, and shuts after each.
>
> **A whole-project assessment** of security, networking, reliability, scalability, performance,
> caching, observability, data and AI readiness lives in
> [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) (written 2026-09-15 for the single-operator app).
> SQLite (WAL) remains right for Saba Center's per-installation database, while multi-tenant fleet
> coordination, sealed intake, leases, offer marks, and hash-chained events later introduced
> `app/hub/` on **PostgreSQL 18 with Row-Level Security** (**D199**).

---

## Purpose & goal

**Purpose.** Sell an inventory of ready-made Telegram accounts to a handful of untrusted
buyer bots and channels, and keep an honest ledger of every offer, price and payout — without
ever signing an account out except for a sale that a buyer has confirmed.

**Goal.** Beat the inherited tool on the only two axes that move money and risk:

1. **Route each account to the buyer that pays most for its country.** Buyers pay **$0.40–$1.40**
   per account by country; the historical average sale was **$0.63**. Best-price routing is
   worth more than every other optimisation combined.
2. **Make the destructive step impossible to trigger by accident**, and record every fact as a
   typed database row in integer cents rather than a regex over a chat message.

**Non-goal.** Registration — numbers, SMS activation, captcha, device fingerprints — stays in
the existing registrator. This app starts at a finished `.session` + `.json` pair.

---

## The three things this app does that the old one could not

1. **It knows what buyers pay.** Every buyer publishes a country price list — in chat
   (`/list`, `/cap`), in a 210K-subscriber channel, or in a mini app. The app reads all of
   them, in six formats, and routes each account to the best payer for its country.
2. **It cannot destroy an account by accident.** The sign-out that deletes a credential runs
   only for a confirmed sale, only for accounts named in a server-issued confirmation token,
   only after a hash-verified archive, and only when the reply came from a pinned buyer
   identity. An unrecognised reply changes nothing.
3. **It keeps the books.** Every offer, transcript, verdict, price and buyer balance is a
   database row in integer cents — not a regex over a chat message, which is how 20 of 62
   historical sales currently store their price.

---

## Features checklist

**Imports**
- [x] Preview gate — numbers already held, half-pairs and unreadable files flagged *before* anything is copied
- [x] Forced full pipeline — every imported account is dialled to prove it still signs in, and its proxy exit is checked
- [x] Verify bounded by a timeout, so one hung exit/proxy can't stall the whole import
- [x] **The import finishes the job** — an account left *unreachable* is dialled again, automatically and exactly once (**D43**): through the exit it is on when that exit still answers, and through a new IP in its **own** country when it does not. Whatever Telegram answers that time becomes its status: alive → sellable, dead → refused, still unreachable → an unresolved *network* case, never a dead account. Also one click from Inventory (*Fresh exit*) for anything left over
- [x] **Subfolders are read** — a delivery sorted into country folders used to return *nothing*: zero candidates, zero warnings, and an import that reported success having done nothing while 459 pairs sat one level down. Pairs group by directory *and* stem, so two folders holding the same number cannot be spliced into one account
- [x] **Remote Delivery to `center.sabamobela.com` & Hub Forwarding** — mint client-bound `imports.run` API keys on **API keys** (`/api-keys`, **D234**), upload `.session` + `.json` archives over HTTPS directly to `center.sabamobela.com`, and forward them sealed to `app/hub/` (`hub_handoff` / `hub_sync`). Local PC reverse tunnels (`tunnel.bat`) were removed in **D219**.
- [x] **The stubs a Mac leaves behind are not accounts** — `._<name>.json` strips to the same phone as the real pair and holds 4 KB of binary. One of them used to return a 500 from the preview and take 456 good pairs with it; they are dropped from the scan (never from the disk) and counted in one line
- [x] **Verification runs `verify_concurrency` at a time** (default 4) — measured, not guessed: 459 pairs copied, encrypted and inserted in **17.5 s**, so the four-to-five hours a thousand accounts took were never the files but the thousand proofs of sign-in queued afterwards, run one at a time. `scripts/bench_import.py` is the benchmark
- [x] **Several folders at once, as a queue** (**D264**) — a folder a line in the box (fifty at most), one table of pre-scans read one after another, one request (`POST /imports/batch`), and a queue under the panel with *Watch*, *Cancel* and *Cancel the N waiting*. One folder is copied at a time, four pairs of it in hand; a backup that falls due waits for the folder being copied and goes before the next one
- [x] **A stock of tens of thousands** (**D264**) — after 40,000 accounts were imported the app stopped answering: figures were counted by building every account and exit. Counts are asked of the database, a page reads its own page, a pre-scan is asked for and then asked about (how far it is, *Stop*), and a review, a report or the list of exits answers with the rows that fit and says what it left out. Measured at 40,000 accounts and 40,000 exits on a scratch database: the stock's counts from an error to 0.6 s, a page of Inventory from 1.9 s to 0.13 s, the list of exits from 62 s to 0.24 s, the proxy account card from 17 s to 0.26 s, the bell from 2 to 9 s to 0.28 s

**Inventory & Selling**
- [x] Working table with **column-header multi-select & date-range filtering** (`InventoryColumnTools.tsx`, disjunctive `GET /api/v1/accounts/facets`), Smart Presets & Saved Views (`InventoryViewsMenu`), country (flag · name · dial code), state, health, worth, notes, pinned actions, and a **single unified footer** bar (suppressing the global `StatusStrip` on `/inventory`)
- [x] **Held 2FA immediate removal & cross-computer hub offer marks (`2026-11-29`)** — accounts holding a stored cloud password (`twofa_held`) clear 2FA automatically via `remove_cloud_password` (or the drawer's *Remove 2FA* action) before offering, and hub `offer_marks` (`h014` / `hub_offer_marks`) prevent two computers from offering the same number twice (`offered_elsewhere` / `sold_elsewhere`)
- [x] Tabs: All · Ready · Sellable · Sold, plus **Unverified · 2FA · Held · Offered · Banned · Frozen · Dead · Deleted · Waiting · Duplicate · Set aside** shown only when non-empty — synchronized with the **Status & Readiness** column header multi-select filter
- [x] **It opens on the answer** — the rows the server calls *ready* are already ticked when the
      page loads, the footer states the split (*5 ready to sell · 4 blocked — 3 no buyer wants
      it · 1 someone else is still signed in*, each account against its **first** blocker), and
      when no Telegram account is connected it ticks nothing and says why. Every blocker has one
      set of words for the whole app, and a test fails if a check loses them
- [x] **Fresh exit acts on every unreachable account**, not the page in view — the count on the
      button and the accounts it re-proxies are the same query
- [x] **The app keeps asking, and asks you once** (**D88**) — an account whose dial never reached Telegram is verified again an hour after the miss, then 3, 6 and 12 hours, then daily, for fourteen days, on its own — through its own exit while that answers, and through a fresh one when it does not (a working exit is never changed). After a week and three real attempts the ones still unanswered are put to you in one banner, with the evidence per number. *Unreachable* is the network's answer, so the app retries it; *dead* is a verdict, so a person gives it
- [x] **No dial without an exit** — an account with no exit is never dialled from this machine's own IP: a verify answers *no exit* without dialling, every other dial is refused in words, the hourly sweeps leave it out, and *Fresh exit*, *Change proxy* and a proxy account stay open as the way to give it one (**D99**)
- [x] **A backup opens without the database it is a copy of** — each backup is three files: the two encrypted ones and a key file that opens them with the vault key, on this PC or a new one, with no `app.db`. Every file is written under a temporary name, opened again, and only then given its name, so a power cut or a full disk leaves nothing that looks like a backup and is not. The folder can be a second disk (`TGSELL_BACKUPS_DIR`). A restore reads the key from the file and neither opens nor makes a database. The bell says when the newest backup is old, when there is none, when the folder is not there, and when its disk is nearly full (**D100**; the restore steps are OPERATIONS §5)
- [x] **Nothing is offered that Telegram must refuse** — an account filed *frozen*, or one with no API credentials to dial it with, is not offered a password reset, a sign-out, a clear, a verify or a fresh exit: the control is greyed with the reason, and the server refuses it in words
- [x] **Clearing new stock is a switch** (**D89**) — *Clear an account as it joins Active Stock*, off by default; on, a ten-minute sweep clears each new account and nothing goes out before its clear has run
- [x] Sell one account by hand from a row (copy number → get login code → record sale)
- [x] Record a **fate** for a number that did not sell — *Frozen or banned · Dead or deleted* (a verdict), and *Waiting · Duplicate · Set aside* (not yet, or not its fault) — reversibly, from the drawer or a row action, with a tab per fate. **Waiting** is the one that is expected to end: a 2FA timer or an SMS recovery still running, which used to have nowhere to go but *dead*
- [x] **A blocked account says what is in the way and whose problem it is** — *Can't sell → someone else is still signed in → wait for it to drop, or sell to a buyer that does not check*, instead of eleven words that were identical for every blocker
- [x] **The files themselves** — every key in the account's sidecar (37–46 of them; the app reads about half) and what the `.session` database holds: datacentre, Telethon schema, whether the auth key is still 256 bytes. Read from the vault on demand, and **no secret crosses the wire**
- [x] **A note per row** — two or three words, typed in the table where the account is, saved on blur. On every inventory view
- [x] **The Sold tab is about the sale** — buyer, price, *paid*, how (run / by hand / buyer's chat) and when, instead of three columns of "—" where *Ready*, *Health* and *Worth* said nothing about a number that has already gone
- [x] **The buyer asking is not something you tell us** — copying the number starts a watch on that buyer's own chat, and the drawer moves to *the buyer asked for the code* by itself. Matched on buyer **and** number **and** a moment after the number went out, so one operator selling three numbers advances the right one; the manual button stays as the fallback for a sale made from an account the app does not hold
- [x] **Several runs at once, one per connected account** — twenty German numbers through one Telegram account while thirty Venezuelan go through another. Bounded by the thing that actually collides: two runs sharing an account would interleave in the same buyer chat, so a second run on a busy account is refused by name, and the picker says which account is taken
- [x] **Watch every run at once** — *Live runs* in the Inventory header, with the count, opens a board of one card per workflow: the buyer, the connected account speaking for it (the only thing telling two same-buyer runs apart), a bar that fills on what has **come back** rather than what was sent, and a *Now* line naming the account in flight, the buyer's own step and **how long it has been there** — a run held nine minutes at *waiting for the buyer to ask* is the one worth looking at. One request draws the whole board; finished runs stay on it, so you can still read what a run did after it ended
- [x] **A run and an import go on at the same time** — and so does every other kind of work (**D74**). The queue used to have one door: an import ran alone, and a run held the whole batch window for the length of a buyer conversation, so *"import numbers while a run sells"* was impossible in **either** order. Each kind of work now has its own lane with its own width, and a full lane stops asking for work — so four hundred queued verifications cannot hide an import behind them either. A slot refills the moment its own task ends, instead of when the slowest of its four neighbours does
- [x] **Watch a run happen** — starting one opens the console: each account's live stage in the buyer's *own* order (sending number → **the buyer asks for the code** → code sent → account received → buyer processing), the account it is on with its four separate states and elapsed time, the timeline from the transcript, and *Stop after this account*. The login code never appears (**D44**)

- [x] **The queue balances itself** — a lane's width is a ceiling, not a plan. A run is only claimed while a connected account is free to take it (claiming four with two free used to mean two failures and a backoff); dials are spread over exits; and a Telegram flood wait **halves the lane it was met in** and widens it back a slot at a time, instead of the whole lane walking into the same 517-second wall four abreast. *Settings → Lanes* shows what each lane is doing, what is waiting, and — in words — what is in its way

**Sales & money**
- [x] **Received and owed are two figures** — a single *Net* answered *what was agreed* and was read as *what came in*; they differ by every sale still inside its verification window. $430.14 agreed against **$414.94 received** on the operator's own books, and *Earned today* $17.00 against **$1.80**
- [x] **"Not stated" is a state, not a zero** — a buyer that confirms on an inline button names no price, and 144 real sales here carry none. They count as sales and move no money total
- [x] **The whole ledger by default** — the page opened on three days (79 of 734 sales) and the API on thirty; both mean all of it now, with the narrow windows one click away
- [x] **A run's count follows the buyer's later word** (**D87**) — buyers credit hours after a run ends; each time reconciliation writes a buyer's verdict onto one of a finished run's offers, the run's *sold* and *earned* are counted again

**Prices & routing**
- [x] Best-price routing per country, in integer cents
- [x] **`GET /prices/best`** — who pays most for each country right now, best payer first, with every other buyer and the reason it did not win, **independent of what is in stock**. The matrix answers the same question about accounts you hold, so a country with none is absent from it; this is the one another project can ask (**D75**)
- [x] Six price formats parsed, incl. TG-Lion's channel "no-plus" line `62 | 🇮🇩 | Indonesia | 0.20$`, BOT - STAR's `-Croatia: 🇭🇷 - $0.80 - +385`, which names the country in words and is read off its **flag** (§131), and BOT - STAR's `/cap` since 2026-11, `🇫🇰+500 FK → $8` — TG GET's arrow with the codes swapped, which read as nothing until 2026-11-09 while it out-paid the other buyers in sixteen countries (`bugs.md`)
- [x] **Near-real-time channel prices** — buyer price channels re-read every **60 s** (incremental)
- [x] Bots asked hourly; account status refreshed every 5 min
- [x] **The buyers' chats every five minutes** — the record that verifies a sale or hands an account back is topped up on a Site Setting (was six hours), and a top-up asks Telegram only for what came after the newest stored message (**D63**)
- [x] **The screens follow the connected account** — the live stream carries the record, the sales that settle, the accounts, the buyers' books and finished syncs, so the profile's Buyer history, the Sales tiles, the Buyers cards and Inventory refetch the moment the fact lands; the chat list is re-read hourly (**D63**)
- [x] **A buyer's refusal after the hand-over is read** — TG GET edits its receipt into *rejected due to spam!* seconds after our sign-out; a run reads its chat back, the sale is void, the console reads *Refused*, the account is set aside as *frozen* with the buyer's words on it, and notices name their numbers (**D62**)
- [x] **A price drop closes itself** — when the price is back where it fell from, a *short list* alert when a whole list arrives, and marking the bell's notice read acknowledges the alerts behind it

**Buyers**
- [x] Buyers are **data, not code** — two transports, six price formats, four rulebooks
- [x] **Per-account buyer books** — each buyer's own `account id · balance · counts · rank`, read via `/account` (TG GET) and `/settings` (TG-Lion), **per connected account**
- [x] "By account" selector on the Buyers screen switches each card to that account's books

**The first sign-in** (2026-11-12, **D111**–**D114**)
- [x] **No wizard before sign-in** — `start.bat`'s Administrator prompt is the consent; device access lives under *My account*, two boxes (**D120**)
- [x] **The password opens the vault** — no vault key to type; the app makes a recovery key and shows it once
- [x] **A PIN before the app** — a person with none chooses one, with their password
- [x] **A guided setup** — until a Telegram account and the proxy account are connected, the journey stands in place of the app: *Sign in → Secure → Telegram → Proxy → Ready*, one frame, one step at a time (**D118**)

**Another project can read this one** (**D75**; the rest of it on 2026-11-12, **D106**–**D110**)
- [x] **API keys** — a credential for a *program* on this machine, sent as `X-API-Key` or `Authorization: Bearer`. Everything else here signs in with a browser cookie, which another program has no way to hold
- [x] **Read-only by default, and read-only is not a flag** (**D106**) — a key with no scopes is refused by every route that names a permission, because scopes *are* the permission matrix people are held to, and a key changes nothing through a route that names none. It reads prices, inventory, sales and the live feed; it starts no run and signs nothing out
- [x] **A confirmation is a person's** (**D108**) — whatever a key holds, it is given no live run's confirmation and no hand sale's sign-out: it previews and rehearses, and the live step answers `approval.required`. `vault.reveal` is never a key's, so no key reads a stored password back
- [x] **A program asks, a person answers** (**D109**) — a key holding `sell.run` asks for a live run, which starts nothing. The request waits on the bell and in Settings → API keys until someone signed in approves it, typing the buyer's name, or refuses it with a reason the program can read. Approved, it runs only against the stock it was asked for; unanswered, it lapses after thirty minutes
- [x] **Nothing else is relaxed** — the loopback guard still refuses any request not addressed to this machine, keys included; a key cannot mint or revoke a key; and the audit log names it as `key:<name>`, so a program's change and a person's are tellable apart
- [x] **Real-time without polling** — the existing server-sent stream (`GET /events`) now opens with a key, so a consumer subscribes to `price.updated`, `sale.recorded` and `account.updated`. A stream that drops picks up where it left off (`Last-Event-ID`, up to a day back); past that, it reads a REST snapshot
- [x] **The whole installation in one answer** — `GET /state`, with a schema version: what the app will and will not do now, the stock, the money, the work, and what is asking for a person. **The API document** (`/api/openapi.json`) names every operation, what it needs, and what a refusal looks like
- [x] **A request sent twice is carried out once** (**D107**) — a change sent with an `Idempotency-Key` is done once; sent again, it gets the first answer back
- [x] **An AI agent can read it** (**D110**) — `python -m app.mcp`, an MCP server for Claude Desktop, Claude Code or any MCP client: the API's reads as tools, thirty first, its key sent to this machine and nowhere else ([`docs/MCP.md`](docs/MCP.md))

**Profile / the accounts you sell *from***
- [x] Connect an operator account by login (code, and cloud-password branch)
- [x] **Auto-recognise** the operator's own buyers/channels among reachable chats and pre-select them ("Add all recognised")
- [x] **One account is the default** — prices, buyer books and any run started without picking one go through it. It had always been the *oldest* connected account, decided by the order you signed in and stated nowhere; now it is a choice, marked on the card and in the sell dialog. Ordering, not permission: a paused or signed-out default is skipped and the others still answer
- [x] Conversation drawer — reads live from Telegram, nothing stored; **download the last 90 days (or a year) of a chat** as text or JSON, built on the server and kept nowhere; jump-to-newest, richer per-chat info
- [x] **Export every conversation** of an account — an Excel workbook (a sheet per kind), CSV or JSON; names, ids, usernames, standing flags, size, presence, mute/pin/archive state. Metadata only, every row, not a page
- [x] **Delete** a connected account from its card — its scans, conversations, buyer record and books go with it; Telegram is never signed out (the session file is quarantined, not destroyed)

**Proxy accounts** (Connects → Proxy)
- [x] **Two providers, connected in the app like a Telegram account** — kookeey and NodeMaven,
      each card showing what the account has left (traffic, funds, plan), read from the
      provider itself
- [x] **No protocol to pick** (2026-11-09) — NodeMaven's two gateway doors, SOCKS5 1080 and HTTP
      8080, are both dialled; the one that answers is used, and the app moves to the other when
      it stops answering
- [x] **One proxy account is the default** (**D97**) — offered first wherever one is picked
      (*Change proxy → From a proxy account*). It never moves an account: every imported
      account dials through the provider and port its own file names
- [x] **A proxy account with no balance is said** — a *critical* notice in the bell (a
      *warning* under 200 MB) and a line in an import's Review, from a balance read every thirty
      minutes rather than only while its card is open

**Inventory holds only what can be sold**
- [x] **Custody and admission are separate** (**D41**) — every readable pair is copied into the vault, then Telegram decides: a session it accepts becomes inventory, a session it refuses is set aside under *Dead* with Telegram's words on the row and its pair still in the vault (**D69**), and a network failure changes nothing at all
- [x] **A Ready tab that means it** — sellable *and* unblocked today; a sellable account with a dead exit is drawn neutral, and the table names the blocker instead of repeating "blocked"
- [x] First-sync on connect queues the five tasks that make an account useful, and draws a line for each

**Security**
- [x] Vault-key-sealed vault for every stored secret (no recovery — write it down). *The
      screens call it the **vault key**; the wire, the database and the CLI still say
      `passphrase`* (**§216**)
- [x] **Sign in with the Saba MoBeLa account** (**D115**) — email, password and the code from
      the account's authenticator, checked by the Saba Center gateway (`center.sabamobela.com`) with the
      project switch for this app a team manager turns on. No sign-up here: the first person signed
      in on a new PC owns it, later ones arrive as members. Seven days offline for somebody who
      signed in here before. While the sign-in server is closed, a PC started with `start.bat`
      checks the sign-in itself — **local mode**, never the installed app's (**D261**). Three roles (owner · admin · member) and named grants on top,
      enforced on the server for every consequential route; an account page with the picture,
      the screen PIN and *where you are signed in*
- [x] **The password opens the vault** (**D112**) — the first sign-in on a PC makes the vault
      and shows its recovery key once; after a password change on Saba MoBeLa the recovery key
      or the previous password opens it one more time, on a screen of its own
- [x] **Screen lock** (**D80**) — the rail's padlock or `Ctrl+Shift+L` covers this session
      instantly, and a five-digit PIN brings it back. Not the vault lock: the process keeps its
      key, the worker keeps running and nobody else is signed out. Server-side on the session,
      so a reload does not step round it, and the shell is not built behind the curtain. Every
      sign-in ends there for anyone holding a PIN; five wrong tries end the session, not the
      account, and the account password is the way back from a PIN nobody remembers
- [x] **Every sign-in attempt is written down** — success, failure and lockout, with the
      address, the browser and the reason; per person on their own page, everyone's for an
      owner, and a lockout after five wrong passwords that survives a restart
- [x] `safe_mode` stays on: no code path can sign an account out except a sale the operator confirmed — a hand-sale, or a live run whose buyer name was typed — and only for those accounts, one at a time, while each sells (**D48**). Nothing to switch, no `.env` edit, no restart
- [x] **A run looks after itself** — one account's failure is recorded on that account and the next is offered; a failure after the number went over parks the account *held* with the reason; a full country is skipped, not fatal; the run row is always finished, and the worker never retries a run. The console re-opens from the URL (`/inventory?run=<id>` survives a reload) and from the Dashboard's *last run* line; *Mark as read* clears a reply nobody had looked at
- [x] **A number can be offered twice, on purpose** — **B6** gives each number one offer per
      buyer and reserves the re-offer to the operator, who now has the control: a checkbox under
      the numbers the dialog is skipping, shown when any of them was *already offered*. It is
      what recovers a number whose one offer achieved nothing
- [x] **Starting a run is one dialog** — the buyer, what is going, what will be skipped and why, the consequence in one sentence, and **one tick that names the buyer and the count** (**D90** — it was the buyer's name, typed, until 2026-09-18). No stacked second confirmation, and no rehearsal step: what gates a live run is the buyer's live-runs switch, the server-issued token over the exact set, and that typed name
- [x] **The login code is read where it actually is** — the account's own Telegram service chat first, then a live listener, then the chat again after every miss. A push that lands while the exit is resetting is never delivered, and a run that only listened reported *"no login code arrived"* about a code sitting in the chat. A genuine miss now says which of three things happened: a code too old to use, traffic but no codes (what SMS delivery looks like from in here), or an empty chat
- [x] **One reset per conversation** — a buyer's opening command can be marked `once_per_run`, so TG GET's `/start` puts the bot back at the top of its flow for the first number and is not repeated for the rest. TG-Lion's `/sell` starts one sale and still runs for every number: it is the buyer's own dialogue that decides (**D17**)
- [x] The code is held **at least half a second** before it reaches the buyer — the last moment at which stopping is still free, and long enough that a bot is not handed six digits in the same instant it asked
- [x] **The buyer's own credit finishes the sale** — `reconcile_all` reads the buyer record (six-hourly, and after every history sync) and verifies a pending sale at the moment the buyer said so; a sale nobody recorded is booked on the day the buyer paid (**D24**)
- [x] The login code is **held** a beat (1 s, configurable) before it goes to the buyer, is never written down (the transcript records `«login code»`), and is never submitted twice — a code not yet submitted is an account not yet handed over, so a stop inside that window still stops it (**D44**)
- [x] Full audit trail; **no message content is ever stored**
- [x] **Safe mode is a switch** (Settings → Site Settings), stored in the database, with six other settings that used to need a restart to change
- [x] **There is no `.env`** — nothing reads a file of settings: not the server, not `start.bat`. What an operator changes is a row in the database, changed in the app (thirty settings on Site Settings, the proxy account on Connects → Proxy). The backup folder and *Start with Administrator rights* — the last two things that lived in the file — are rows on that page; `start.bat` asks the app's database, not a file, before it asks Windows. A `.env` still in the folder is said at every start and on the bell, by the names of what is in it, and nothing is taken from it (**D101**)
- [x] **An exit no account dials through leaves service** — a number Telegram refuses leaves its exit row behind, and 157 such leftovers made the hourly sweep dial 254 exits for 97 accounts. Retired, not deleted: the row holds a sealed credential and is named by history, and attaching an account puts it straight back
- [x] **Every notice can be acted on** — the quarantine can be marked seen (nothing is deleted) and a dead background task can be dismissed (its state, error and attempts all stay readable)

---

## Technology

**Backend**

| Layer | Choice | Why |
|-------|--------|-----|
| Language | **Python 3.12 / 3.14** | Telethon is the mature Telegram MTProto client; the registrator is already Python. `ci.yml` lints, audits and tests on 3.12 & 3.14. |
| API | **FastAPI** | Typed request/response, loopback on desktop / reverse-proxied on `center.sabamobela.com`, SSE streams (`/events`, `/prices/realtime/stream`, `/ai/ask/stream`). |
| ORM / schema | **SQLAlchemy 2.1** + **Alembic 1.20** | Typed models; migrations run at startup (`app/server` SQLite, 94 revisions; `app/hub` PostgreSQL 18 w/ RLS, `h001`–`h014`). |
| Database | **SQLite (WAL)** + **PostgreSQL 18 (Hub RLS)** | File-local SQLite per installation (**48** tables); PostgreSQL 18 for `app/hub/` fleet/intake/leases/offer marks (**16** tables). |
| Telegram | **Telethon 1.46.0** + **cryptg** | MTProto sign-in, chat reads, sends; fast crypto. Pinned, not vendored (`docs/TECHNOLOGY.md` §1). |
| Proxies | **python-socks** | Each account dials through its own SOCKS exit. |
| Secrets | **argon2** (KDF) + Fernet / Ed25519 / X25519 vault | Every secret sealed by the operator's vault key. The screen PIN is argon2 too, and seals nothing — it gates the screen, never the vault (**D80**). |
| Sign-in | **The Saba Center gateway** (`center.sabamobela.com`), over **httpx** | Email, password, authenticator code, Keep me signed in, and browser PKCE + DPoP (**D115**, **D207**, **D208**, **D210**). While that server does not answer, `start.bat` may have the PC check the sign-in itself (**D261**). |
| Background work | In-process **durable task queue**, run in **lanes** + timestamp scheduler | Survives restart; 51 `@handler` task kinds, 32 scheduled jobs (with `ONLY_WHERE` & `SWITCHES`). |
| Tests | **pytest** — **315** `test_*.py` files | In-memory Telegram + fake gateway + PostgreSQL hub fixtures; run locally via `scripts/check.py` and in `ci.yml`'s release gate. |

**Frontend**

| Layer | Choice | Why |
|-------|--------|-----|
| UI | **React 19** (`19.3.1`) | Component model across desktop & server screens. |
| Build | **Vite 8** (`8.3.8`) | Fast build to `app/web/dist/` (gitignored; served by the app). Needs Node 20.19+ or 22.12+. |
| Language | **TypeScript 7** (`7.0.2`) | Strict API types in `api/client.ts`. |
| Server state | **TanStack Query v5** (`5.108.0`) | Caching, refetch-on-focus, live tickers & SSE streams. |
| Styling | **Tailwind 4** on neutral tokens + **Archivo** / **IBM Plex** | Opaque fills, red accent (**D117**), IBM Plex Mono figures, states as stamps; contrast & style gates (`npm run gate`, `npm run contrast`, allow-list empty, **D96**, [`docs/UI-UX.md §10`](docs/UI-UX.md)). |
| Tests and gates | **node --test** — **484** tests (63 files) · `check-contrast.mjs` · `style-gate.mjs` | Pure helpers beside components, 52 text pairs + 4 focus pairs per theme, and zero raw hex/palette escapes. |
| Desktop | **Electron 45** (`desktop/` v0.2.3 shipped / 0.2.4 on `dev` & `client-desktop/` v0.1.0) + `start.bat` Chromium | Self-updating team installer (`v0.2.0`–`v0.2.3`, **D247**; `0.2.4` moves data folder to `%LOCALAPPDATA%\Saba Center`, **D251**) + clients' sealed-delivery Electron app (**D225**). |

Full justification per choice: [`docs/TECHNOLOGY.md`](docs/TECHNOLOGY.md).

---

## The buyers

| Buyer | Handle | How you sell | How prices arrive | Own books |
|-------|--------|--------------|-------------------|-----------|
| **TG-LioN \| API** | `@TGLionAPI_bot` | Bot chat (`/sell`) | `/list` in chat · channel [@TGLion_API](https://t.me/TGLion_API) (210K subs), read every minute | `/settings` |
| **TG GET** | `@tg_get2_bot` | Bot chat | `/cap` in chat | `/account` |
| **NewOne Receiver** | `@Virtual_Nuumberr_bot` | **Telegram mini app** | mini app + its channel (read every minute) | — |
| **BOT - STAR** | `@STTAR1_BOT` | Bot chat (the number; the price is on a button) | `/cap` in chat · its channel (one country per post) | `/coin` |

Two transports, six price formats, four rulebooks — so buyers are **data, not code**. Full
specification: [`docs/BUYERS.md`](docs/BUYERS.md).

---

## Workflows

### Backend workflows

Everything side-effectful runs through the durable worker; the scheduler only enqueues.

* **Connect an account** — login (code → optional cloud password) → **first sync** queues five
  tasks in order: `seller_sync` → `seller_conversation_scan` (which also attaches the price
  channels the account already follows, by pinned id) → `seller_history_sync` (90 days of the
  buyers' bot conversations and channel posts, on record) → `sync_prices_all` →
  `sync_buyer_books` (books last, so the scan's routes to the buyers already exist).
* **Import** — preview gate → copy pairs → per-account verify (bounded by a timeout) + proxy
  dial → the report fills in live.
* **Price refresh (two cadences)** — buyer **bots asked hourly** (`sync_prices_all`); buyer
  price **channels read every 60 s** (`sync_price_channels`), **incrementally** — only posts
  newer than the last one parsed, so a per-minute poll costs one small request, not a
  7-day/500-message replay. A parsed price never overwrites a good one with a failed read.
* **Buyer books** — `sync_buyer_books` reads each buyer's own account page (`/account`,
  `/settings`) **through each connected account** it has an observed route to, and mirrors
  `account id · balance · counts · rank`, tagged with the account it came through. Hourly, and
  once on connect. Never cold-messages a buyer from an account that hasn't seen it.
* **A sale** — pre-flight → buyer dialogue → classify the reply against the buyer's markers →
  archive (hash-verified) → the single `log_out` call site → settle in cents → reconcile.
* **Account status** — a cheap `whoami` every 5 min, on the operator's own durable accounts
  only. Fragile stock is never polled in real time (Telegram would revoke it); its status is
  event-driven.

### Frontend workflows

Every screen is a thin, typed view over the API; nothing side-effectful happens in the
browser.

* **Data flow** — UI (TanStack Query) → API (FastAPI) → worker/services → Telegram / database
  → back to the UI, which refetches on focus and on a live ticker. Screens render server state;
  they never hold the truth.
* **Inventory** — the working table; select rows to verify or sell; the Dead tab collects
  quarantined and banned accounts.
* **Prices** — the country × buyer matrix, best price highlighted, age shown; routing refuses a
  price older than its window.
* **Buyers** — one card per buyer with its markers, prices, sources and **own books**; the
  "by account" selector switches the books to the connected account you pick.
* **Profile** — connect an account; browse its reachable chats with recognised buyers/channels
  pre-selected; open the read-only conversation drawer (live, nothing stored) and download the
  last 90 days of a chat as text or JSON; export every conversation as a workbook, CSV or
  JSON; delete an account with its record.

Every flow, end to end: [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md).

---

## On screen

Screens share one neutral sidebar rail (grouped by hairline dividers with no text headings since `c8992f8c`, collapsible via `Ctrl+B`; `onAServer.ts` hides server-only routes on desktop PCs) on one design system in both themes (`docs/UI-UX.md` §10): **Dashboard** (`/`), **Inventory** (`/inventory`, column-header multi-select & date-range filtering, Smart Presets/Saved Views, Remove 2FA drawer action, single unified footer suppressing `StatusStrip`), **Live runs** (`/runs`, redesigned 5-KPI strip + filterable card/table view), **Prices** (`/prices`), **Sales** (`/sales`), **Buyers** (`/buyers`), **Imports** (`/imports`, with Deliveries & hub status), **Hub** (`/hub/*`, server-only), **API keys** (`/api-keys`, server-only), **Assistant** (`/assistant`, server-only, placed in the bottom group right after API keys with SSE streaming & Fast/Deep modes), **Account Lab** (`/tglab`, server-only **D236**), **Connects** (`/connects`), **App settings** (`/settings`, incl. *Updates*, *AI*, and desktop *Hub* switches), and **Audits & Logs** (`/audits`), plus **My account** (`/me`, read-only on desktop **D236**) opened from the profile card at the foot of the rail. Topbar trail holds theme toggle, Safe Mode indicator, search (`Ctrl+K`), Help, Notification bell, and (in frameless `start.bat` Chromium only) close control (`×`). `Users` (`/users`) remains routed on server setups without occupying a main rail slot.

**The first launch opens on setting the app up** — no wizard in front of it (**D111**, 2026-11-12). The Administrator prompt `start.bat` shows before it installs anything is the consent; the app withholds none of its capabilities until somebody changes them under **My account → Device access**, which also shows **This PC**: the interface build, the window and Account Lab's tools, present or still to fetch. In Chromium desktop application mode (`--app=http://127.0.0.1:8765`), native browser chrome is stripped via Win32 ctypes, and full window controls (Minimize, Maximize/Restore, Close) are embedded directly within the project UI with exit confirmation protection.

The rail badges Inventory with the number of accounts that are **ready to sell** — live
stock, not a count of things wanting attention; what wants attention is in the bell, which is
built to hold it. **App settings → Site Settings** is where safe mode, the login-code hold, the
verification window, the session timeout, the retention window and the backup settings live:
changed there, they take effect without a restart. So do the backup folder and whether a
start asks Windows for Administrator rights. There is no `.env` (**D101**).

Three ways to sell, and one of them is a batch:

* **Start an automated run** — tick rows on Inventory, press **Sell**, and one dialog says who
  is buying, what is going, what will be skipped and why, and what signing out costs. Tick the
  line that names the buyer and the count, and it starts. Each number is offered in turn, the
  login code is read from the account's own service chat and passed on when the buyer asks, and
  the account is signed out on the buyer's receipt. Watch it happen in the console: each
  account's live stage in the buyer's own order, a bounded timeline you can scroll, and *Stop
  after this account*.

Two things you can do by hand, without a run:

* **Preview an import** — the folder is scanned for numbers already held, half-pairs and
  unreadable files *before* anything is copied. After an import every new account is dialled to
  prove it still signs in, and its proxy exit is checked; the report fills in live.
* **Receive an account delivery** — on Imports, drag and drop a ZIP or choose a folder of
  `.session` + `.json` files, then add an optional note. The delivery is staged for review; it is
  not extracted or imported until the operator clicks **Accept & Import**. The same workflow is
  available to partners through the browser portal or `POST /api/v1/imports/upload` using an
  API key with the `imports.run` scope.
* **Sell one account yourself** — from a row's actions: copy the number, paste it to the
  buyer's bot or app, then *Read the code* — the app reads the code Telegram sends to the
  account being sold and shows it once — and record the sale. If the buyer needs the account
  signed out to pay (TG GET does), the sign-out runs through the same confirmation, archive and
  single `log_out` call site as an automated run. And when it *doesn't* sell — the buyer answers
  "frozen by the company", the session is dead — record the **fate** (*Frozen · Banned · Dead ·
  Deleted*) so the number leaves *Sellable* for its own bucket instead of being offered again.

## What it does not do

Registration. Numbers, SMS activation, captcha solving and device fingerprints stay in the
existing registrator; this app starts at a finished `.session` + `.json` pair. See
[`docs/ROADMAP.md`](docs/ROADMAP.md#what-should-not-be-built).

## Documentation map

| # | Document | What it answers |
|---|----------|-----------------|
| 1 | [`docs/PRODUCT.md`](docs/PRODUCT.md) | The product, the users, the vocabulary, the business rules, the invariants. |
| 2 | [`docs/BUYERS.md`](docs/BUYERS.md) | The buyers in detail, the transports, the price engine, per-account books, best-price routing. |
| 3 | [`docs/ANALYSIS.md`](docs/ANALYSIS.md) | What the inherited docs got right and wrong, what is verified, what is still open. |
| 4 | [`docs/DECISIONS.md`](docs/DECISIONS.md) | Every locked decision with its reason and what would overturn it. |
| 5 | [`docs/TECHNOLOGY.md`](docs/TECHNOLOGY.md) | The stack, justified per choice, with the alternative that would win elsewhere. |
| 6 | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Layers, ports, the worker, the vault, the folder structure. |
| 7 | [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md) | Every flow end to end: UI → API → worker → Telegram → database → UI. |
| 8 | [`docs/DATABASE.md`](docs/DATABASE.md) | Entities, fields, indexes, state machines, migrations. |
| 9 | [`docs/API.md`](docs/API.md) | Endpoints, conventions, errors — and what is specified but not built. |
| 10 | [`docs/UI-UX.md`](docs/UI-UX.md) | Navigation, screens, tables, forms, and every state. |
| 11 | [`docs/SECURITY.md`](docs/SECURITY.md) | Threat model, the vault, secrets, audit trail. |
| 12 | [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | The runbook: rituals, incidents, jobs, backups, a new PC, deploying, and what to do while the server is closed (§13). |
| 13 | [`docs/MIGRATION.md`](docs/MIGRATION.md) | Legacy folders and ledgers → this database, with acceptance numbers. |
| 14 | [`docs/ROADMAP.md`](docs/ROADMAP.md) | Eight phases (P0–P7, shipped), what came after them, and what must not be built. |
| 15 | [`docs/TODO.md`](docs/TODO.md) | The long backlog up to 2026-11-29, kept for reference. The live worklist is [`todo.md`](todo.md) at the root. |
| 16 | [`docs/env.md`](docs/env.md) | Every setting the app has, its default, where it is changed, and the two that are secret. There is no `.env` and no template for one (**D101**). |
| 17 | [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md) | The 2026-09-15 whole-project assessment, every recommendation classified. |
| 18 | [`docs/REVIEW-2026-11-01.md`](docs/REVIEW-2026-11-01.md) · [`docs/REVIEW-2026-11-11.md`](docs/REVIEW-2026-11-11.md) | The 2026-11-01 repository review: git and CI, security, worker, frontend, hygiene, a better workflow, and what it fixed. The 2026-11-11 backend review: gaps in selling, the Telegram and proxy layer, import, prices and the platform, with improvements, AI-friendly ideas and features; nothing in it is fixed yet. |
| 19 | [`docs/MANUAL-WORK.md`](docs/MANUAL-WORK.md) | Where the manual work is, measured (2026-09-18 snapshot). |
| 20 | [`docs/DESKTOP_BUILD.md`](docs/DESKTOP_BUILD.md) | The Windows installer: what it bundles, where it keeps data, how to build it. |
| 21 | [`docs/ARCHIVE_CLEANUP_SYSTEM.md`](docs/ARCHIVE_CLEANUP_SYSTEM.md) | The permanent account archive and the 7-day cleanup — the design record, implemented 2026-10-11. |
| 22 | [`docs/MCP.md`](docs/MCP.md) | The MCP server (local stdio + server `/api/v1/mcp`): read-only tools for an AI agent. |
| 23 | [`docs/kookeey/`](docs/kookeey/README.md) · [`docs/nodemaven/`](docs/nodemaven/README.md) | The two proxy providers: credential grammar, API, account state, troubleshooting, security. |
| 24 | [`docs/capture/newone-miniapp.md`](docs/capture/newone-miniapp.md) | The NewOne mini app, observed — the API its sell path is written against (**D20**). |
| 25 | [`docs/design/`](docs/design/) · [`docs/superpowers/`](docs/superpowers/) | Dated design notes, workflow roadmap/research brief, UI redesign, hub/platform & browser sign-in specs. |
| 26 | [`docs/audit/2026-08-23/`](docs/audit/README.md) | The frozen audit of the predecessor. Evidence, not design. |

At the root: [`SESSION.md`](SESSION.md) (the build log, every session, newest last — read its
*Where this stands* block first), [`bugs.md`](bugs.md) (every defect, with how it was reproduced
and fixed), [`todo.md`](todo.md) (the live checkpoint, then the per-task checklists),
[`lessons.md`](lessons.md) (what each fix taught), [`SECURITY.md`](SECURITY.md)
(how to report a vulnerability), [`CLAUDE.md`](CLAUDE.md) (how Claude Code works in this
repository; its shared settings, skills and review agents are in `.claude/`, **D262**).

## Running it

```bat
start.bat
```

That creates the virtual environment if needed, starts the app on `http://127.0.0.1:8765` and
opens it **once the port answers** — a cold start migrates, recovers and seeds before it binds,
and the browser used to arrive seconds early and show *connection refused*. You sign in
with your **Saba MoBeLa account** (a team manager switches Saba Center on for you in the Admin
Portal, under *Users & permissions*). The first sign-in on a PC is the form — the email, the
password and the code from its authenticator: it makes the PC's vault and shows the **recovery
key** once — save it — and then you pick a five-digit **screen PIN**. From then on the sign-in
opens on *Sign in with Saba MoBeLa*: you sign in at sabamobela.com in your own browser, allow it,
and come back to the PIN at the lock screen; *Sign in with a password instead* is the form, as
the first time. **The browser way has not yet been run against sabamobela.com itself** — only
against a stand-in for its gateway in the tests; the live run with the owner (*Allow*, *Don't
allow*, *Cancel*) is D210's open task. Until it is made, the form is the way known to work. With
*Keep me signed in* ticked, the next start asks for the PIN alone. Without
internet, for seven days after the last time the gateway answered, the form's password alone
signs you in. Restarting applies any pending database migrations at startup.

**While the sign-in server is closed** (since 2026-12-22) there is no Saba MoBeLa account to
check a sign-in against. The app asks the server once as it starts, and the window says what it
found. On a PC nobody has signed in on, the PC then checks the sign-in itself — **local mode**
(**D261**) — and the screen says so: you choose an email and a password, type the password
twice, save the recovery key, pick the PIN, and are that PC's owner. No code is asked. Use the
email of your Saba MoBeLa account, and the same person signs in through the server once it
answers again. On a PC people have signed in on through the server, the seven days above apply;
`start.bat local` asks for local mode beyond them. `docs/OPERATIONS.md` §13 says what works
meanwhile and what does not.

### Windows desktop installer & self-update

> While the server is closed (since 2026-12-22): a release cannot be published, because the
> publish step needs a deploy run that passed on the tagged commit, and installed copies have no
> website to ask for an update. The rest of this section is how it works with a server.

The installer is built by one command on a Windows PC (`python scripts/build_installer.py`) or
by GitHub Actions: a run of the
[Windows desktop installer workflow](.github/workflows/windows-desktop.yml) builds and verifies it
(`v0.2.0`–`v0.2.3` shipped), and a `v*` tag on a commit whose deploy gate passed publishes it as a
GitHub Release (and `sabamobela.com` auto-publishes stable builds while withdrawing older ones).
From **v0.2.3** (`D247`), installed copies check automatically every 6h (1h grace window), verify
SHA-256 independently in `desktop/update.cjs`, and install silently via *Restart to update* in
**App settings → Updates** (refused while a live selling run is active) or on quit. Its private
working data stays under `%LOCALAPPDATA%\Saba Center\data\` (`TG Sell Automations` until 0.2.4,
which moves a folder under the old name there, whole, at its first start — **D251**), separate
from the installed program. The clients' app,
*Saba MoBeLa Desktop* (`client-desktop/` v0.1.0), packages under `client-desktop/`. See
[`docs/DESKTOP_BUILD.md`](docs/DESKTOP_BUILD.md) and [`client-desktop/README.md`](client-desktop/README.md).

Lost the vault key? `python scripts/check_vault_key.py` tries a candidate against the stored
key in a process of its own — it spends none of the five attempts the sign-in screen allows and
writes nothing down.

The books, for an accountant: `python scripts/export_books.py` writes one Excel workbook to your
user folder — what each buyer credited and still owes, by month, with every sale and every
correction — and changes nothing in the app (**D265**). No phone number is in it.

### Checking it

```bash
python scripts/check.py            # full local gate (secret scan, ruff, pytest, web)
python scripts/check.py --no-web   # the Python half only (no Node on this machine)
```

Secret scan, `ruff check`, `ruff format --check`, `pytest` (**315** `test_*.py` files), then
`npm test` (**536** tests across 67 files), `npm run typecheck`, `npm run gate`, and `npm run build`
in `app/web` (plus `npm run contrast`, and `npm test` in `client-desktop` for 36 tests). The
pre-commit hook in `.githooks/` runs the secret scan and `ruff` on staged files (`start.bat`
configures `core.hooksPath` on every start). In CI (`.github/workflows/ci.yml`), `deploy.yml` triggers
checks on merge to `main` (D209): `ci.yml` runs the secret scan, `ruff` on `app/` and `tests/`,
`pip-audit --strict`, `pytest` (with `postgres:18` for the hub and the `nsis` compile check), `web`
(`npm test`, `build`, `npm audit --omit=dev --audit-level=high`), `desktop` and `client-desktop`
tests, and `container` smoke. (`380aad73` skipped the tests for three hours on 2026-11-29;
`a648b248` reverted it whole.) Run `python scripts/check.py` locally before merging too.

### On a machine that has never run it

```bat
start.bat
```

Until 2026-11-09 there was a second launcher, `run.cmd`, which assumed Python and Node were
already installed; `start.bat` only checked for them and then handed off to it. A missing Python
meant `python -m venv` met Windows' App Execution Alias and nothing created the virtualenv, and
`run.cmd` charged on through that — the pip install, both preflight checks and finally `serve`,
each at a path that did not exist — so the last failure in the cascade was the one the person
read: *another instance is already running*, the one explanation that is certainly wrong. There
is one file now. `start.bat` proves Python and Node (fetching them when they are missing),
builds the environment with the interpreter it proved, and then runs the engine `run.cmd` used
to be — preflight, the interface build, Account Lab's tools, serve — as its own `:engine`.

It requires **Python 3.12 or newer** (3.12 and 3.14 are what CI verifies) and **Node.js**, and it
finds them wherever they are. PATH is the first place it looks and not the only one: after it come
the `py` launcher at its own locations, the `PythonCore` registry keys every installer writes, and
the folders they install into. That matters more than it sounds. python.org's installer leaves
*Add python.exe to PATH* unticked by default, and on a machine where nobody ticked it `python`,
`py` and `python3` all still resolve — to the zero-byte App Execution Aliases in `WindowsApps`
that advertise the Microsoft Store and exit. The first version of this file asked PATH alone, read
that silence as *Python is not installed*, and so told a machine with a working Python 3.12 in
`%LOCALAPPDATA%\Programs\Python\Python312` to go and install Python. An environment an
earlier start made is asked first: when the Python in `.venv` runs, nothing else is searched for
(since 2026-12-22 — the search cost about twenty seconds on every start).

When one of them is genuinely absent it fetches it — without asking, since 2026-11-03
(`TGSELL_AUTO_INSTALL=false` restores the question). Python 3.12 comes from python.org, is run
only with the Python Software Foundation's Authenticode signature on it, and installs for the
current user only — no administrator rights, nothing outside your own account changes — with
*Add python.exe to PATH* ticked this time. Node 22.20.0 is unpacked into `.tools\node` inside
the project rather than installed, only when it matches the `SHASUMS256.txt` nodejs.org publishes,
so deleting the project removes every trace, and puts that folder on PATH as well. A
download that fails its check is deleted, never run.

Everything after that is automatic: the virtualenv, the pinned packages, the UI build (including
the Imports drag-and-drop workflow and the upload link on Settings → API keys), the `data/`
directory and the schema. There is no `.env` and nothing to fill in: the code has a default for
every setting, and what you change later you change in the app. Each long step says what it is
doing and counts the time; a first start took three minutes on one PC and half an hour on
another, by the line and the machine (`docs/OPERATIONS.md` §11). A start that was cut short
half-way is mended by the next one.

**A clone brings the code, not the data.** The stock, the sessions, the prices and the sales are
in `data/`, which git never holds, so a new PC opens at the first-run screens with nothing in it.
To have an installation you already run on a second PC, restore one of its backup sets there —
three files and the recovery key or an owner's password, nothing else of the old PC — **before
signing in on the new one**: a first start makes an empty database of its own, the first sign-in
makes a new vault in it, and the restore will not lay one over it until that `data` folder is
renamed out of the way. The steps, for a source install and for the installed app (whose
`tgsell-backend.exe` runs the same command), are `docs/OPERATIONS.md` §5, *Restore on a
replacement PC*.

Use `start.bat` day to day: since 2026-10-21 it starts the app as Administrator (Windows asks
once; `TGSELL_RUN_AS_ADMIN=false` never asks).

From a fresh clone, the short way is to double-click `start.bat`: on a machine with nothing on
it, it downloads and installs Python and Node, the packages, the interface and Account Lab's tools,
and starts the app (`docs/OPERATIONS.md` §11). The steps below are the same thing by hand:

```bash
# 1. Python virtual environment
python -m venv .venv
source .venv/Scripts/activate

# 2. Python dependencies
pip install -r requirements.txt

# 3. Build the UI (dist/ is gitignored, so a fresh clone has none)
cd app/web
npm ci          # or: npm install
npm run build
cd ../..

# 4. Run the app
python -m app.server.cli serve
```

Or by hand:

```bash
.venv/Scripts/python.exe -m app.server.cli serve      # the app (add --open for a browser)
.venv/Scripts/python.exe -m app.server.cli import "D:\SB Pro\TG AC - Session & Json"
.venv/Scripts/python.exe -m app.server.cli stats      # inventory summary
.venv/Scripts/python.exe -m app.server.cli doctor     # vault + schema + data check
.venv/Scripts/python.exe -m pytest                    # full suite (~315 test files)
.venv/Scripts/python.exe -m pytest -n logical --dist loadfile  # ...parallel across CPUs
python scripts/run_suite_chunked.py                   # ...or chunked across processes
cd app/web && npm run build                           # rebuild the UI
```

`run_suite_chunked.py` runs `pytest` in batches across processes for smaller-RAM machines.
The database and vault live in `data/` (gitignored — never commit a `.session` or `.db` file).

### Merging to `main`

Since **D209** (2026-11-23), CI no longer runs on `dev` pushes or pull requests; `.github/workflows/deploy.yml`
calls `ci.yml` as the release gate when changes merge to `main` (`push` to `main` touching
`app/**`, `requirements*.txt`, `alembic.ini`, `Dockerfile`, `.dockerignore`, `deploy/**`, or workflows),
or when dispatched manually. While the server is closed (2026-12-22 →) the deploy that follows the gate has no server to reach (`docs/OPERATIONS.md` §12, §13). Therefore run `python scripts/check.py`, `npm run gate`, and
`npm run contrast` locally before opening or merging a PR. `scripts/merge_when_green.py` remains for
polling PR checks when workflows are triggered on a ref. Making the repository public would enable
branch protection and **must not be done**: `3de426f` is an ancestor of both branches and carries
a historical kookeey security pass.

## Repository layout

```
.
├── app/
│   ├── server/               # FastAPI + worker: api · services · domain · infra (docs/ARCHITECTURE.md §11)
│   │   ├── api/routes/       # 23 route modules under /api/v1 (incl. ai, hub, mcp, accounts, window)
│   │   ├── domain/           # PURE: phones, sidecars, price parsers, buyer messages, states, proxy kinds
│   │   ├── infra/            # db (48 SQLite models), vault, secrets, Telethon/mini-app/hub clients, logging
│   │   ├── services/         # 93 modules (incl. 5 under services/ai/): imports, inventory, selling, hub, AI, …
│   │   └── migrations/       # alembic — 94 revisions (head: e7b2c4a9d615), run at startup
│   ├── hub/                  # PostgreSQL 18 multi-tenant hub (16 RLS tables, migrations h001–h014, worker & staff)
│   ├── mcp/                  # `python -m app.mcp`: local stdio read-only MCP bridge (docs/MCP.md)
│   └── web/                  # React 19 + TypeScript 7 + Vite 8 + Tailwind 4 (builds to dist/, gitignored)
│       └── scripts/          # check-contrast.mjs and style-gate.mjs
├── client-desktop/           # Saba MoBeLa Desktop (Electron 45, 6 unit test files / 36 tests)
├── desktop/  desktop_backend.py  requirements-build.txt   # Saba Center Electron wrapper & self-updater (docs/DESKTOP_BUILD.md)
├── deploy/                   # Docker Compose, release.sh, ci-on-server.sh, hub.Dockerfile, server deploy configs
├── tests/                    # 315 test_*.py files + fixtures/ (captured buyer messages + client_app vectors)
├── docs/                     # architecture, API, DB, workflows, UI-UX, desktop build, buyers, decisions
├── scripts/                  # check.py · scan_secrets · build_installer · release_manifest · make_desktop_icon
│                             # merge_when_green · run_suite_chunked · bench_import · check_vault_key · rekey_vault
├── .github/                  # workflows (ci.yml · deploy.yml · windows-desktop.yml) · dependabot.yml · PR template
├── .githooks/pre-commit      # staged secret scan + ruff format & lint check
├── data/                     # runtime: app.db, vault, quarantine, logs, backups (gitignored, never travels)
├── start.bat  desktop.bat    # Windows launchers (reverse tunnels removed in D219)
├── Dockerfile  requirements.txt  requirements-server.txt  alembic.ini  ruff.toml  pytest.ini  .python-version  .nvmrc
├── SESSION.md  bugs.md  todo.md  lessons.md  SECURITY.md
└── README.md
```

### Running the application

* **`start.bat`**: Needs nothing installed — not Python, not Node, not even a working Windows PowerShell: since 2026-11-09 it uses PowerShell 7 when Windows PowerShell cannot load, checks the Node archive with `certutil`, and takes only a Node the interface build can use (20.19+ or 22.12+). Asks Windows for Administrator rights first — its own UAC prompt, one *Yes* — so the app runs in full access mode from the first click (since 2026-10-21; *No* starts it with standard rights, and *Start with Administrator rights* on Site Settings, switched off, never asks — `start.bat` reads that choice from the app's database). Then — on a machine with no Python or no Node, after downloading, checking and installing them by itself (since 2026-11-03: Python 3.12 from python.org, installed for this user with *Add python.exe to PATH* ticked and run only with the Python Software Foundation's signature on it; a portable Node from nodejs.org unpacked into `.tools\node` only when it matches the published checksum; nothing asked, `TGSELL_AUTO_INSTALL=false` asks before each download) — starts the Python backend server, checks virtual environment and Node dependencies, builds the frontend if source moved, sets up Account Lab's tools the first time — Chromium, Telegram Portable and its APK, ADB and scrcpy, each downloaded from its maker and checked before use (`docs/OPERATIONS.md` §11) — and opens the app in its own frameless **Chromium window** (`--app=http://127.0.0.1:8765`) — the portable Chromium in `browser\` first — and **no browser tab** (since 2026-10-20; `TGSELL_OPEN_BROWSER=true` in the process environment adds one, and a machine with no Chromium gets a tab instead). If the project is **already running**, `start.bat` asks it whether it is the code in this folder (`GET /system/code`): the same version just gets its window opened; a folder with newer code — after a pull, or files changed in place — has the running app stopped and started again, so a click always gives the project as it is on disk (since 2026-11-09; before, the click reopened the old version). A live sell run would end in that restart, so then it asks first, and No keeps the run. While the sign-in server does not answer it may start the app in **local mode** (**D261**): by itself on a PC nobody has signed in on, and on any PC as `start.bat local`. Since 2026-12-22 its long steps show what they are doing and for how long, a click in the window no longer holds them, a `.venv` that a start cut short left half-made is made again, another program on the app's port is said to be one, and nothing of the file is read after the app has ended.
* **`desktop.bat`**: Opens the Chromium Desktop Application window of a running server, or starts the server first — it is `start.bat` under another name since 2026-10-20, so the browser lookup and the port live in one file.
* **The words every launcher takes** (`start.bat help`): `open` (the window of a running server), `status` (running or not, where, and whether this folder holds a newer version), `stop` (stops the server and its workers, and says *stopped* only once the port has closed), `restart` (stop it and start it again), and `local` (start it, or start it again, with the sign-in checked on this PC, for while the sign-in server is closed — **D261**). `desktop.bat` hands each one to `start.bat`. (`tunnel.bat` and `start.bat tunnel` were removed in **D219**.)
* **The port** every launcher checks is the app's own: `8765`, or `TGSELL_PORT` when the window sets it. No launcher reads a file: until 2026-11-12 they read the port from a `.env` the server had stopped reading, and would have called a running app *not running* and started a second one. A program on that port that is not Saba Center is said to be one, by name, and no window is opened onto it (since 2026-12-22).
* **Frameless Chromium Desktop Mode & Win32 Chrome Stripping**: The application window automatically strips native browser caption chrome (`WS_CAPTION`) via Windows Win32 API calls (`ctypes.windll.user32`), removing external browser buttons and URL bars while retaining resizing borders (`WS_THICKFRAME`). This is the window `start.bat` opens: the installed app's window keeps Windows' own title bar and buttons (**D237**).
* **One close button, behind a question**: Where that frame came off, the top bar draws one × of its own, *Stop Saba Center*, and nothing else (**D124**): it asks *Stop Saba Center?* first, since it ends the worker, the Telegram sessions and the server, and is drawn only where the window has no other close. The installed app draws none: Windows' own close is the way out there, and asks *Exit Saba Center?* (**D237**).


## The one rule

Telethon's `log_out()` **deletes the `.session` file**, and the auth key inside it *is* the
account. Every decision in these documents exists so that step happens exactly when a buyer has
confirmed a sale, exactly once, and never because a program misread a sentence.

---

## Compliance note

Trading Telegram accounts is against Telegram's Terms of Service, and buyer platforms can
disappear, ban, or refuse payment with no recourse — one of the buyers is publicly threatening
to shut down a rival. This is not a legal opinion; it is an engineering constraint, and the
architecture treats it as one: inventory is perishable, counterparties are untrusted, and the
record-keeping is built to outlive both.


## Import performance and recovery

The file-copy phase is intentionally atomic per account pair and normally completes quickly; the longer phase is Telegram verification and proxy health checking. Imports therefore keep `lane_import_width=1` to prevent overlapping deliveries from racing on phone uniqueness. Verification is independently bounded by `verify_concurrency` (4 by default) so it can be tuned gradually without weakening duplicate or Telegram-rate safeguards.

ZIP previews and accepted imports reuse the same validated extraction tree when the archive path, size, and modification time are unchanged. A changed archive is extracted again, and archives with the same filename from different folders receive separate staging directories. If a copied virtual environment points to a Python installation that no longer exists, `start.bat` removes and rebuilds it instead of reporting a misleading missing-path error. One that a first start, cut short, left without its pip is made again as well (2026-12-22).
