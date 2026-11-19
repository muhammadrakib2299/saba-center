# Architecture

One process, four layers, two ports, one durable queue, one vault. The shape follows from
three facts:

1. The most important operation is **irreversible, slow, and conducted with an untrusted
   counterparty** over an unreliable network.
2. The money is in **routing to the best-paying buyer**, which means a live price feed is a
   first-class subsystem, not a report.
3. The three buyers are **three different machines** — chat bot, chat bot with a different
   menu, and a mini app with balances and orders — and more are coming.

---

## 1. System view

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  Browser (React SPA, http://127.0.0.1:8765)                                  │
│  Dashboard · Inventory · Sell · Prices · Sales · Buyers · Imports · Settings │
└───────────────┬──────────────────────────────────────────┬───────────────────┘
                │ REST (JSON)                              │ (polling — see §9)
┌───────────────▼──────────────────────────────────────────▼───────────────────┐
│  FastAPI process                                                             │
│                                                                              │
│  api/       routers · schemas · auth · redaction                             │
│  ──────────────────────────────────────────────────────────────────────      │
│  services/  inventory · imports · selling · buyers · pricing · sales ·       │
│             proxies · sellers · reconciliation · reporting ·                 │
│             task_triage · consistency   (the two that watch the others)      │
│  ──────────────────────────────────────────────────────────────────────      │
│  domain/    PURE: classifier · offer machine · price parsers · routing ·     │
│             states · phones · money · credential · sidecar                   │
│  ──────────────────────────────────────────────────────────────────────      │
│  infra/     telegram gateway │ buyer adapters │ vault │ db │ secrets │       │
│             proxy dialer │ queue │ logging                                   │
│                                                                              │
│  worker/    one asyncio consumer of the tasks table, per-account leases      │
│  listener/  live channel subscriber (price posts arrive as Telegram updates) │
│  jobs/      verify sweep · price sync · reconcile · backup · purge           │
└──────┬────────────────────────┬─────────────────────────┬────────────────────┘
       │ SQLite (WAL)           │ filesystem              │ network
┌──────▼─────────────┐ ┌────────▼────────────┐ ┌──────────▼────────────────────┐
│ app.db             │ │ vault/              │ │ Telegram (MTProto/SOCKS5)     │
│ accounts offers    │ │  accounts/<phone>/  │ │  ├─ buyer bots (pinned peers) │
│ sales prices tasks │ │  quarantine/        │ │  ├─ price channels (updates)  │
│ audit_events …     │ │  backups/           │ │  ├─ inventory accounts (OTP)  │
└────────────────────┘ └─────────────────────┘ │  └─ mini app (requestWebView) │
                                               │ Buyer HTTP APIs (TLS)         │
                                               └───────────────────────────────┘
```

There is no second process in the MVP. There is a **seam** where the second process goes —
the tasks table — and that is the point.

## 2. Layers, and the two rules that carry the weight

| Layer | May import | May not | Contains |
|-------|-----------|---------|----------|
| `api/` | `services/`, schemas | `infra/`, `telethon`, SQL | Routers, Pydantic models, auth, response redaction |
| `services/` | `domain/`, `infra/` ports | `telethon`, FastAPI objects | Use-case orchestration, transactions, task enqueue, audit writes |
| `domain/` | **stdlib only** | db, network, filesystem, clock, config | Classifier, buyer messages, price parsers, routing, states, phones, money |
| `infra/` | third-party libraries | `services/`, `api/` | Adapters behind ports |

**Rule 1 — `domain/` is pure.** The classifier, the offer machine, the price parsers and the
routing rule decide whether a credential is destroyed and where an account is sent. Pure
functions over plain data can be tested exhaustively against the 103 real historical
transcripts and against fixture price lines, with no network and no database.

**Rule 2 — only `infra/telegram/` imports `telethon`.** Every buyer is reached through that
one port too; there is no separate buyer package (§6.1). Enforced by a lint rule. Telethon is in maintenance mode and has already moved hosts
once; buyers change their wording, their menus and their transports without warning. Both are
quarantined behind ports so neither can leak into the rest of the system.

## 3. Module boundaries

```
selling (service) ── the only module that may call sign_out
    ├── domain.classifier      (pure)  → verdict + rules_version + matched marker
    ├── domain.routing         (pure)  → best buyer for this account, and why
    ├── infra.telegram         (port)  → seller client, account client, OTP reader
    ├── infra.vault            (port)  → archive copy, hash, purge
    ├── inventory  (service)           → leases and state transitions
    ├── sales      (service)           → immutable sale rows
    └── audit                          → every destructive step
```

`inventory` owns account state; `selling` may only *request* transitions through it. `sales`
is append-only with no update path. `pricing` writes prices and never reads accounts.

## 4. The worker

One asyncio consumer, running in **lanes** (**D74**). Every task kind belongs to exactly one
lane (`app/server/lanes.py`), each lane has its own width, and the loop refills a slot the
moment its own task ends — `asyncio.wait(..., FIRST_COMPLETED)`, not `gather`.

| Lane | Width | Setting | Kinds |
|---|---|---|---|
| `interactive` | 2 | `lane_interactive_width` | `read_login_code`, `settle_offer`, `end_other_sessions`, `scrub_account`, the two cloud-password ones |
| `sell` | 4 | `lane_sell_width` | `sell_run`, `watch_hand_sale` |
| `import` | 1 | `lane_import_width` | `import_path` — wider than one, a number in two folders is one import's at a time (`importing.one_import_at_a_time`, review I8) |
| `verify` | 4 | `verify_concurrency` | `verify_account`, `reproxy_and_verify`, `conversation_scan` |
| `sync` | 1 | `lane_sync_width` | the price passes, the buyer books, the record top-ups |
| `maintenance` | 1 | `lane_maintenance_width` | the sweeps, `check_proxies`, the reconcilers |
| `exclusive` | 1 | — | `backup` — **drains every other lane first**; while they empty, only a login-code read and a sale's sign-out are still admitted (review W4), and nothing is admitted once it has started |

**A full lane contributes no kinds to the claim.** That single property is what lets an import
run beside a selling run, and what stops four hundred queued verifications hiding either behind
them: it is not a priority that happens to work out, it is head-of-line blocking being
structurally absent. Claiming itself is unchanged and still strictly serial — one short write,
with `claim_one`'s per-account guard (**B23**) and its leases exactly as they were.

The width in the table is a **ceiling**. What a lane may use at any moment is
`services/balancer.py`: the sell lane is capped at the number of connected accounts free to take
a run, the verify lane spreads over exits (`verify_per_exit`), and a Telegram flood wait halves
the lane it was met in and widens it back a slot at a time (AIMD). `GET /lanes` reports both
numbers and the reason they differ, in words.

Two things the lanes depend on, both fixed with them: opening a connected account takes a
**process-wide** lock (it used to hang off the running event loop, and every task gets its own
loop — so it protected nobody), and the thread pool is sized from the lanes at startup rather
than left at `min(32, cpu + 4)`, which the default widths already exceed on a small machine.

**And the database's connection pool has room for them** (review W7). It was the library's
default — five kept open, ten more on demand — so the sixteenth task, heartbeat, request or
live stream to ask waited thirty seconds and failed. Five are still kept open (each has its
own page cache); up to 195 more are opened on demand and closed when given back, which covers
every lane at its widest twice over and the request threads. `GET /state` → `work.db_pool`
says how full it is and the fullest it has been, and `db.pool_most_in_use` is logged at each
new record from twelve up.

The other 4–8-wide thing in the system is the SOCKS5 dialler *inside* one task
(`proxies.probe_many`, eight threads).

```
tasks(id, kind, payload, state, attempts, max_attempts, next_run_at,
      lease_owner, lease_until, idempotency_key, account_id, last_error, result,
      created_at, updated_at, acknowledged_at)
```

`account_id` is the per-account exclusivity key `claim_one` reads (**B23**). `result` is the
handler's return value, which is why it is scrubbed of login codes (`c7d1e93a5b28`).
`acknowledged_at` is the operator accepting that a `dead` task will not succeed: the state,
the error and the attempt count all stay exactly as they are, and the notice stops counting
it. `dead` is terminal, so before that column the only exit the app offered was *retry* —
which is no exit at all for work that fails the same way every time.

- **Leases, not locks.** A crashed process's leases expire and the work is reclaimed — how a
  run survives a restart (**I9**). **Up to its attempts, and not past them** (**D105**): a
  lease lost on a task's last attempt is a dead task — at the claim, and at startup, which
  gives every lease back and used to give that one back too, so a task that took the app
  down was handed out again at every start. A stop the app was asked for leaves a mark in
  the data folder (`worker.STOP_ASKED_FILE`) and costs the interrupted task nothing; a crash
  leaves none.
- **Per-account exclusivity** (**B23**, **I6**): the worker refuses two tasks for one account,
  and `accounts.lease_until` is the guard underneath it — taken by everything that dials an
  account, read by `claim_one` as well as by the diallers themselves. It had to become both:
  until **D76** the scheduler read only `tasks.account_id`, which cannot see a `sell_run`
  (one task, many numbers, no `account_id`), so a run and a login-code read met on one
  `.session` file. Startup gives every account lease back, because nothing can be dialling
  before the app has started.
- **Idempotency keys** on everything that touches money or credentials.
- **Retry policy is per step.** Steps are `retryable` or `must_not_repeat`; `send_offer` and
  `sign_out` are the latter — on ambiguity they stop and ask, because a double-send burns an
  account and a double-logout hides a failure.

Task kinds (23): `import_path`, `verify_account`, `conversation_scan`, `reproxy_and_verify`,
`read_login_code`, `sell_run`, `settle_offer`, `sync_prices`, `sync_prices_all`,
`sync_price_channels`, `sync_buyer_books`, `sync_buyer_history`, `seller_sync`,
`seller_conversation_scan`, `seller_history_sync`, `seller_health`, `reconcile_buyer`,
`reconcile_all`, `release_abandoned_sales`, `purge_sessions`, `check_proxies`, `verify_sweep`,
`backup`.

**`INTERACTIVE_KINDS` are claimed before scheduled work** — `read_login_code`, `settle_offer`,
`sell_run`, `end_other_sessions`, `scrub_account`. A run the operator is standing over must not
queue behind an import's thirty proxy dials; it did, for fifteen silent minutes, before
`sell_run` was added to that tuple. Since **D74** this is an ordering *within* a claim rather
than the only thing standing between an operator and that silence — the interactive lane has
slots of its own, so a click is not competing with a sweep for the same one.

**A sold account is nobody's to dial.** Every handler that opens an `account_session` refuses one
— `verify_account`, `read_login_code`, a run's pre-flight, and, since 2026-09-01,
`conversation_scan`, which was the one that did not. A scan queued before a sale and leased after
it would have signed us back in to an account the buyer was taking sole possession of, which is
the exact condition that makes a buyer refuse to pay (**B7b**, **D46**).

## 5. The Telegram gateway

Two client kinds and one hard boundary — this is where the audit's conflation of seller and
account (**C5**) is resolved structurally.

```python
class TelegramGateway(Protocol):
    async def seller_client(self, seller_id: int) -> SellerSession: ...
    async def account_client(self, cred: Credential) -> AccountSession: ...

class SellerSession(Protocol):
    async def whoami(self) -> VerifyResult                # the 5-min health check
    async def snapshot(self) -> AccountSnapshot           # its face and chat counts
    async def dialogs(self, limit: int) -> list[DialogMeta]  # the conversation scan's input
    async def send(self, peer: PinnedPeer, text: str) -> MessageRef: ...
    async def history(self, peer, limit, since=None) -> list[Message]: ...  # time-bounded read
    async def await_reply(self, peer, after, timeout_s, *, quiet_s=None) -> list[Message]: ...
    # quiet_s unset: the first message ends the wait (the sale path — that message is the answer).
    # quiet_s set: keep collecting until the bot is quiet that long (a price list can span two
    # messages past Telegram's 4,096-unit cap; the first alone is half a list — review P1).

class LoginSession(Protocol):                             # a sign-in held across two requests
    async def request_code(self) -> LoginStep             # the code, the cloud password, and
    async def submit_code(self, code: str) -> LoginStep   # whoami/dialogs — all mapped to
    async def submit_password(self, pw: str) -> LoginStep  # domain outcomes at the edge, so the
    async def whoami(self) -> VerifyResult                # seller service never sees a Telethon
    async def dialogs(self, limit: int) -> list[DialogMeta]  # error type (the port's whole point)

class AccountSession(Protocol):
    async def whoami(self) -> Identity | None            # the proof-of-login check (B3)
    async def snapshot(self) -> AccountSnapshot          # the photo and the chat counts
    async def dialogs(self, limit: int) -> list[DialogMeta]   # metadata only, no content
    async def wait_for_login_code(self, timeout_s: int) -> str | None
    async def authorizations(self) -> list[Authorization]
    async def log_out(self) -> None                      # DESTRUCTIVE — one call site
```

- **`PinnedPeer` carries a resolved id, not a handle** (**B13**, **N1**). Resolved once when a
  buyer or channel is configured. If the handle later resolves to a different id, the gateway
  raises and the run stops — deleted bots' handles can be re-registered, and this system hands
  out login codes.
- **…but an id is not enough to *reach* a peer, and that is a separate problem.** Telethon needs
  an `access_hash`, which an id does not carry; it maps a bare integer to `PeerUser`, so a price
  *channel* asked for by its unmarked id becomes a request for a user who does not exist. The
  peer therefore also carries its **kind** and, optionally, its public **`@name`**, and one
  helper (`_fetch`) serves every read with two recoveries in cost order: prime the session's
  entity cache with one `get_dialogs()` — which recovers a chat the account **has** and never
  cached — then resolve the public name, which is the only thing that recovers a public channel
  the account has **never joined**. Identity is untouched: the name *finds* the peer, and a
  resolved id that is not the pinned one is refused as a hijack.
- **`authorizations()` is the number a buyer refuses to pay for.** It lists the sessions that are
  not ours, it is read on the same dial as `snapshot()`, and it can never change a verdict
  (**D46**). It existed unused from P1 to 2026-09-01 — which is why two sales stalled on *"you
  have an active session you haven't logged out from"* while our own session was provably gone.
- **`wait_for_login_code` is event-driven** — an update handler awaited with a timeout, not a
  polling loop. The legacy ledgers contain *"no login code arrived"* and *"gave up after
  420s"* (**R3**); 40-second polling is part of why.
- **`snapshot()` is total and never raises.** It returns the profile photo and the account's
  chat counts, and it is taken only from an account that has already answered `whoami`. Every
  step inside it is guarded: verification decides whether a credential is sellable, and a
  profile photo that will not download must never be able to turn that answer into
  *unreachable*. See §7 for where the image lands.
- **A URL button is not a callback button, and Telethon will not press one.** Half of
  TG-Lion's keyboard is `t.me/<bot>?start=<payload>` deep links — which is why every press
  shows in the chat as a bare `/start` with the payload hidden, and why typing `/start`
  yourself gets a different reply. Telethon hands the URL back rather than following it, so
  `SellerSession.click` reads the `start` parameter out and sends the `/start <payload>` the
  button stands for. Without that, a press silently did nothing and the caller read the menu
  as the answer.
- **`dialogs()` returns `DialogMeta`, which is adapter-neutral and content-free.** It carries
  `peer_id`, the five shape flags, `title`, `username`, `is_archived`, `is_pinned` and
  `last_activity_at` — and nothing that could hold a message. Mapping a Telethon `Dialog` to
  it is a pure function, so classification is testable without importing Telethon. The
  ordering matters: a megagroup answers yes to both `is_group` and `is_channel`, so supergroup
  is decided before broadcast channel — the same order `snapshot()` already counted in.
- **`recent_login_code(max_age_s)` reads the account's own service chat**, and
  **`service_chat_state()`** says what that chat holds when no code could be read. The
  dialogue asks the chat *first* and after every missed wait, because an update handler only
  hears a push, and a push that lands while the exit is resetting is never delivered.
- **`log_out()` has exactly one call site**, inside settlement, behind the confirmation token.
  A test asserts it.
- **Safe mode is a setting, not a flag, and not unconditional.** There is no `--safe-mode`
  switch on any entrypoint. `services/app_settings.safe_mode()` answers from the `settings`
  table first, `TGSELL_SAFE_MODE` second, `True` last — so the Site Settings page moves it
  without a restart. And `services/safety.py` opens a **per-account defuse window** around a
  sign-out the operator confirmed, so a hand-sale *or a live run* settles one account at a
  time with the baseline still on (**D48**). Off removes the guard altogether and is never
  needed to sell.

## 6. The buyer port, and the price engine

### 6.1 There is no adapter class, and that is the design

An earlier version of this file described a `BuyerAdapter` protocol with `BotChatAdapter` and
`MiniAppAdapter` implementations, in an `infra/buyers/` package. **None of it was ever built,
and none of it should be.** A buyer is a *row*, not a subclass (**D17**): transport, pinned
peer, commands, a declarative dialogue, markers and prices are all columns, and adding a buyer
is an insert. A class per buyer would have put the differences in code, where only a developer
can reach them.

What executes a buyer's dialogue is `services/selling.py::DialogueInterpreter`, over the one
Telegram port in `infra/telegram/`. Prices, capacity and balances are read by
`services/price_sync.py` and `services/buyers.py` through the same port.

**There is a second port, and it is a transport rather than a buyer.** `infra/miniapp/` reaches
a buyer that publishes over HTTP instead of chat, and `price_sync` picks it by the `transport`
column — `bot_chat` or `mini_app` — which is what that column has been for since the first
migration. It is still not a class per buyer (**D17**): a second mini-app buyer costs a row.
The credential is minted per pass by `SellerSession.mini_app_init_data` (Telethon's
`requestWebView`) and dropped at the end of it; nothing is cached, because the blob and the
token it buys both expire in minutes.

NewOne's *prices* have come from its own `GET /orders` since 2026-09-09, and **[Q13]** is
closed for reading.

It was **read-and-assist for selling** until 2026-10-04 — `supports_automated_settlement =
false` on the row, and a live run refused for it (**D20**), which is a value rather than a
raised `NotAutomatedYet`. That the gate is a *value* is what made it worth having: §272 built
the selling half as a second transport and turned the refusal into a switch rather than a
branch. The switch is on now (§275, **D93**), and selling dispatches on `transport` exactly as
pricing already did — `selling._offer_one` hands a `MINI_APP` buyer to `_offer_one_miniapp`,
and pre-flight, the offer row, possession and settlement are shared with the chat path.

The **dialogue interpreter** understands `send`, `submit_account`, `press`, `await`,
`await_final`, `capture`, `read_otp`, `send_secret`, `sign_out_required`, `classify` — and
**no verb that signs an account out**. A mistaken or malicious dialogue cannot destroy
anything; settlement lives outside it.

**A dry run stops before the hand-over.** The interpreter is told whether the run is dry,
and `submit_account` and `read_otp` then record what they *would* have sent rather than
sending it. It did not always: the interpreter had no idea, only settlement did, so a dry
run sent the number and the login code and the rehearsal every document prescribes was
itself a way to lose an account.

### 6.2 The channel listener

Prices arrive on **two cadences**, both read through the operator's durable connected account
(never the fragile stock). The buyers' price **channels** are read near-real-time — the
`sync_price_channels` job runs every **60 seconds** and calls `sync_all(channels_only=True)`, so
a channel change reaches the matrix in about a minute — while the buyer **bots** are asked once
an **hour** (`sync_prices_all`): a channel post is live the moment it lands, but pinging a bot
every minute is a rate-limit risk for a price that barely moves within the hour.

**Channel reads are incremental.** The first read of a channel, and the hourly full pass, take
the whole window (`CHANNEL_LOOKBACK_DAYS=7`, up to `CHANNEL_LOOKBACK_LIMIT=500` messages); every
near-real-time pass after that reads only what is newer than the channel's last parsed post — a
180-second overlap (`CHANNEL_INCREMENTAL_OVERLAP_S`) and a small 120-message page
(`CHANNEL_INCREMENTAL_LIMIT`) — so a per-minute cadence never replays the 7-day history.

**Every channel pass leaves a record.** The posts a pass reads — full window or incremental — are
kept in `buyer_channel_posts` with the prices each carried, and those prices run back into
`buyer_price_history` under their *posted* date (`source = channel_post`). The table stays one
price per country stamped when read; the record is the line behind it. The same
`services/buyer_history.py` reads ninety days of it, and of the buyers' bot conversations, when
an account connects, and tops both up every six hours (**D39**).

```
channel post ──► parser (pure, per format) ──► normalised quotes
                      │ parse failure                    │
                      ▼                                  ▼
             raw text → review queue          upsert buyer_country_prices
             old price kept, flagged stale    append buyer_price_history
                                                        │
                                              alerts: drop > threshold,
                                              country vanished, spread anomaly
```

**B29 is enforced here:** a failed parse never overwrites a good price.

Two rules that only became obvious once both real channels were read:

- **A channel is read as one list, not post by post.** Both observed channels publish a single
  country per message, so a reader that stopped at the newest post that parsed recorded one
  country and called the channel read. Joining the window and parsing it once keeps the last
  post per country — and stops months of historical price moves being replayed as today's
  news, one *"fell 38%"* alert per step.
- **Listen first, ask second.** A channel is a stream of announcements going back months; a
  price *command* is what the buyer pays now. TG-Lion posted Kazakhstan at 1$ in August and
  pays 0.70 today, so a channel replayed after the command answered quietly restored a price
  the buyer had changed. The buyer's own complete list has the final word, and the channel
  fills in only what that list does not carry (**D26**).

### 6.3 Routing

`domain/routing.py` is pure and answers one question with a reason attached:

```
best_buyer(account) = argmax price_cents over buyers where
      active ∧ price fresh ∧ capacity ∧ not already offered (B6) ∧ policy satisfied
      tie-break: higher historical sold-rate
```

It recommends; the operator decides; the confirmation token records the decision (**B30**).
Every recommendation carries its reason, so the UI can say *"TG-Lion $0.70 — TG GET has no
capacity for ES, NewOne price is 3 days stale"*.

## 7. The vault

**Files never move; state moves in the database** (**B20**) — the deliberate reversal of the
predecessor's design, where `active/`, `2fa/`, `keep/` and `Sold/` *were* the state, which is
the root cause of **F1**, **F3**, **F7** and **F8**.

```
data/
├── app.db  app.db-wal  app.db-shm
├── vault/accounts/<phone>/
│     ├── account.session       # live credential (deleted by Telegram on logout)
│     ├── sidecar.json          # the original, verbatim, never rewritten
│     ├── credential.enc        # canonical {dc_id, auth_key, api_id, api_hash}, encrypted
│     └── sold/                 # created only at settlement
│           ├── account.session # hash-verified copy taken BEFORE logout (B21)
│           └── manifest.json   # sha256 per file, offer id, taken_at
├── quarantine/<reason>/<name>  # orphans, unparsable sidecars, collisions
├── inbox/                      # optional watched drop folder
├── exports/  logs/
├── backups/                    # or TGSELL_BACKUPS_DIR — another disk (D100). One set per backup:
│     ├── key-<stamp>.json      #   the wrapped vault key; opens the two below without app.db
│     ├── app-<stamp>.db.enc    #   VACUUM INTO, encrypted
│     └── vault-<stamp>.zip.enc #   everything under vault/, encrypted
└── backup-scratch/             # the plain copies while a backup is being made; empty otherwise
```

- Every write is temp + `fsync` + atomic rename.
- `sidecar.json` is never modified; corrections live in the database, so provenance survives
  and re-import is always possible.
- The path derives from the phone, so no operation ever needs to move a directory.
- **Retention** (**B22**): after the window, `sold/account.session` is shredded; manifest and
  sidecar remain. A revoked auth key is a liability with no value.

## 8. Proxies and the circuit breaker

Every sidecar carries its own SOCKS5 tuple, and **all 31 sampled accounts share one provider
and one port** (**V4**) — so an outage is total, and its signature is silent: every offer
becomes `unknown` while accounts and OTPs are spent (**R5**).

- Proxies are extracted at import into a registry, deduplicated, secrets encrypted, and stuck
  to their account so the exit does not change between verification and sale.
- **The row is the exit.** `proxies.current_exit()` resolves an account's exit from
  `account.proxy_id` — the one function the dialer (`verification.build_credential`) and Account Lab's
  bridge both ask. The sidecar is the import's record: *Change proxy*, *Fresh exit* and a move to
  a proxy account change the row and leave the file alone. *Fresh exit* rotates the exit the
  account is on — composed from the sidecar's template only while the account is still on the
  provider it was imported with (2026-10-20; reading the file had moved NodeMaven accounts back
  to kookeey).
- **One door opens a stock account's connection** (**D103**): `verification.open_account`.
  Every dial — a verify, a run, the login-code reader, a sale's sign-out, the sign-out of other
  devices, a clear, the cloud-password reset, a chat scan — asks it, and nothing else in
  `services/` asks the gateway. It exists so that a wait Telegram names is written on the
  account (`accounts.flood_until`) by one place, the way `sellers.open_seller` writes the
  operator's own. Refusals are not its job: no exit is `build_credential`'s (**D99**), and
  what must not dial inside a wait is stopped earlier and by name.
- **Every call on that connection has a deadline, and every task a ceiling** (**D104**). The
  adapter (`TelethonAccountSession`) never awaits its client directly: an exit that stops
  carrying a connection after it opened answers nothing and raises nothing, so an unbounded
  call held its task's slot and the account until a restart. A call that is not answered in
  `verify_timeout_s` raises `CallTimedOut`; putting the connection down has ten seconds. Around
  that, `worker.CEILING_SECONDS` names the longest each async task kind may run — the backstop,
  which can only act because the deadlines let a cancelled handler's `finally` finish.
- **Account Lab's bridge** (`services/exit_bridge.py`) is a loopback SOCKS5 front over that exit for a
  GUI Telegram: one per account and client, on a port kept for good in `data/tglab/bridges.json`
  (a port an account moves off is retired, never handed to another), counting what it carries,
  closing itself after 15 idle minutes, and refusing to exist without an exit.
- **Deduplication is on `(kind, host, port, username, credential_fingerprint)`** — the
  fingerprint being SHA-256 of `username\0password`. Excluding the password, as this design
  originally did, collapsed 22 per-account credentials into 2 rows and pointed 20 accounts at
  an exit that was not theirs. A rotated credential is a **new row**, never an overwrite.
- Some registrators write a *template* rather than a password (`KOOKEEY_AUTHPWD-…`,
  `NODEMAVEN_PROXYPWD`). `proxies.resolve_password` fills it in from the proxy account connected
  on *Connects → Proxy* (for Kookeey, after that, `TGSELL_KOOKEEY_MASTER_PASSWORD` in the
  environment) — never logged, never in an export. With nothing to fill it in, it **refuses**
  (`ProxyAccountMissing`), so no dial or probe sends a placeholder; it used to hand the template
  back, and every dial was a failed login at the provider (`bugs.md`, 2026-11-18).
- A health check dials the exit before a run starts. It is a **real SOCKS5 handshake**, not a
  TCP connect: port 1000 accepts a socket even while rejecting every credential, which is how
  a total exit outage read as healthy for a week (**R5**).
- **The transport must exist.** `_require_proxy_support()` raises when a proxy is configured
  and `python-socks` is not installed, because Telethon's response to that condition is to
  warn and dial direct — see [`TECHNOLOGY.md §2`](TECHNOLOGY.md#2-backend).
- **Breaker:** *N* consecutive connection failures or *M* consecutive `unknown` verdicts
  (defaults 3 and 3) **pause the run** and raise an alert.
- Each offer records the proxy used, so "everything failed after 14:20" is a query.

## 9. Events, logging, monitoring

- **There is no event bus and no WebSocket; there is a server-sent stream** (**D58**,
  2026-09-05). `GET /events` (`services/live`) re-reads the tables the worker writes every
  two seconds from a cursor opened at connect and forwards what is new — `price.updated`,
  `price.alert`, `sale.recorded`, `run.finished` — as SSE frames. It is a poll of the
  database, not a bus, because the writer and the reader are separate processes when the
  worker runs apart from the server, and the tables already carry every fact. The frontend
  (`api/live.ts`) treats every event as **cache invalidation**, never as truth: a
  `price.updated` refetches the price queries, it does not patch a cell. The connection's
  own loop is `api/liveStream.ts`: a stream that fails has the session read again — a locked
  app then draws its gate, and the stream stops with the shell — and is tried again on a
  wait that doubles from five seconds to a minute (review L1).

  *Still polling, and correct without the stream:* every query that needs to be live keeps
  its `refetchInterval` — prices every 30 s, runs every 5 s, notifications every 60 s, a task
  while it is pending. If the stream drops the screen loses latency, not correctness. The
  run console's per-offer stages, import progress and proxy health are not on the stream;
  each polls its own endpoint inside the latency the stream would buy.
- **Logs** are JSON lines carrying `run_id`, `offer_id`, `buyer`, `step`, and a masked phone.
  A scrubber processor drops secret keys (**I7**). One `grep` reconstructs a run.
- **Health** is one endpoint and one panel: worker heartbeat, seller authorisation, channel
  listener connected, queue depth, price staleness per buyer, proxy health, last backup, last
  reconciliation, unreviewed unknowns.

## 10. Error handling

```python
class AppError(Exception):
    code: str            # "account.locked_2fa", "buyer.peer_mismatch", "price.parse_failed"
    message: str         # operator-facing, no jargon, no stack
    http_status: int
    retryable: bool
    details: dict
```

- **API** returns RFC 9457 `application/problem+json`; the frontend switches on `code`.
- **Telegram errors are mapped at the gateway edge**, so no service handles a Telethon
  exception: `FloodWaitError → telegram.flood_wait` (+ `retry_after`, rescheduled);
  `AuthKeyUnregisteredError → account.dead`; `SessionPasswordNeededError → account.needs_2fa`;
  `PhoneNumberBannedError → account.banned`; connection failures → `proxy.unreachable`.
- **Buyer errors** map to `buyer.*`: `peer_mismatch`, `price_parse_failed`,
  `mini_app_unavailable`, `api_rejected`. A buyer misbehaving pauses that buyer, not the app.
- **A run that cannot be completed safely stops. It never guesses.**

## 11. Folder structure

### Backend — `app/server/`

*Regenerated from the tree on 2026-11-09 (`git ls-files app/server`); the counts brought up to
2026-11-12: 19 route modules, 73 services, 40 worker handlers, 22 scheduled jobs, 79
migrations. Added since: `api/openapi.py` (what the API document promises), `api/idempotent.py`
(`Idempotency-Key`), `routes/approvals`, and the services `work_report`, `idempotency`,
`approvals` and `run_queue`. Beside `app/server/` there is now **`app/mcp/`** — a program of
its own, standard library only, that gives an agent the API to read (`docs/MCP.md`, **D110**).*

```
app/server/
├── main.py                  # FastAPI app + lifespan (db, vault, worker, scheduler), ActorContext,
│                            # the loopback/remote guard, 18 routers mounted under /api/v1
├── serving.py  banner.py    # uvicorn with the proxy-header options pinned; the start banner
├── preflight.py             # what start.bat checks before serve (python-socks, cryptg, the venv)
├── config.py                # pydantic-settings — 56 settings, every one in docs/env.md; no .env is read (D101)
├── worker.py                # the durable consumer + one @handler per task kind (39)
├── lanes.py  jobs.py        # the lane widths and balancer (D74); 22 scheduled jobs, each one's
│                            # last run a row in `settings`
├── schema.py                # ensure_schema() — upgrade to head at startup, FK enforcement off for the run
├── cli.py                   # doctor · import · accounts · stats · verify · proxy-refresh · buyers ·
│                            # reconcile · sales · backup · users · serve
├── tools_setup.py           # Account Lab's tools fetched from their makers and checked (D95)
├── api/
│   ├── deps.py  errors.py  schemas.py  reference.py  downloads.py  delivery_guard.py
│   └── routes/  accounts  api_keys  auth  buyers  cleanup  device_permissions  health  imports
│                me  network  ops  sales  sellers  selling  site_settings  tglab  users  window
├── services/                # 72 modules; the ones a reader meets first:
│   ├── inventory  importing  incoming_deliveries  upload_portal  verification  readiness  possession
│   ├── selling  settlement  manual_sales  hand_sale_watch  outcomes  refusals  ledger  balancer
│   ├── buyers  buyer_links  buyer_history  pricing  price_sync  price_history  miniapp_selling
│   ├── sellers  seller_health  sync_runs  conversations  conversation_export  chat_export  live
│   ├── proxies  proxy_provider  provider_exits  proxy_refresh  reproxy  unreachable  exit_bridge
│   ├── twofa  twofa_recovery  cloud_password  passwords  login_codes  login_history  auth  users
│   ├── permissions  device_permissions  api_keys  app_settings  safety  audit  notifications
│   ├── archive  cleanup  retention  backup  consistency  task_triage  reconciliation  reporting
│   ├── tglab_prepare  softwares  window  onboarding  account_files  account_recovery  scrubbing
│   └── …                    # the rest are one job each; read the module docstring
├── domain/                  # PURE — no I/O, no session, no Telethon
│   ├── classifier.py        # markers → verdict, fixed kind order (B10)
│   ├── states.py            # every StrEnum: availability, liveness, verdicts, scan states
│   ├── price_parsers.py     # the five observed formats → cents (B26, B29)
│   ├── routing.py           # best buyer + reason (B30)
│   ├── sidecar.py           # the 37–46-key sidecar → Proxy/credential (C4, V3)
│   ├── proxy_kind.py        # a declared protocol is never guessed: 8080 HTTP, 1080 SOCKS5
│   └── credential.py  buyer_messages.py  phones.py  money.py  errors.py  user_agents.py
├── infra/
│   ├── db.py  models.py     # engine, session, ORM — 36 tables, one module each
│   ├── telegram/            # gateway.py (port) · telethon_gateway.py · fake.py
│   │                        #   ← the ONLY place Telethon is imported
│   ├── miniapp/             # gateway.py (port) · http_gateway.py · fake.py — NewOne's API (D20)
│   └── vault.py  secrets.py  logging.py  shell.py   # shell.py: the PowerShell that runs, chosen once
└── migrations/              # alembic — 72 revisions, head e1f6a9c3b7d2
```

### Two contracts that live below every layer

**One formatter for every timestamp.** `infra/db.py::iso_millis` turns a moment into
`2026-08-28T15:31:21.002Z` and is the only thing that does. `UtcDateTime` writes the database
with it and `api/schemas.py::Utc` emits the wire with it, so the string on disk and the string
on the wire are the same string by construction rather than by two implementations agreeing.
`main.FixedWidthJSONResponse` is the **second** guard, not the only one: FastAPI serialises
through a route's `response_model` before any response class is reached, so for nearly every
endpoint that class never fired and Pydantic's spelling went out — including `…T15:31:21Z`
with the fraction dropped, which is the pair that sorts backwards as text in `/audit`.

**Ten settings the operator can change without a restart.**
`services/app_settings.py` holds an allow-list of definitions and resolves each key
*database override → environment → code default*, cached for two seconds and written through
on change. A key with no definition has no route at all, which is what keeps the kookeey
secrets unaddressable — a 404, not a redaction. `safe_mode` is one of the ten, which is why
there is no `--safe-mode` flag anywhere.

**Who is acting is resolved once, before anything else runs.** `main.ActorContext` is a pure
ASGI middleware that reads the session cookie, looks the token up in memory and sets
`services/audit.current_actor` in the request's own context — the only place it *can* be
set, because FastAPI runs sync dependencies and sync handlers in worker threads with a copy of
that context, and a value set in a dependency never reaches the handler. `audit.record` then
fills in the name for every route that still passes the literal `operator`, so a hundred
call sites learned who was calling without being touched. `api/deps.py` builds on the same
lookup: `require_operator` (anyone signed in; returns the name every old route took as
`actor: str`), `require_principal` (the person with their resolved permissions) and
`require_permission(...)` (refused with a 403 without the key).

**There is no `listener/` and no `events/`.** The channel listener is part of `price_sync`,
and there is no event bus — see §9. **There is no `offer_machine.py`**: legal transitions are
enforced in `services/selling.py` against `domain/states.py`. This tree is the real one; an
earlier version of this file described a structure that was never built.

### Frontend — `app/web/`

*Regenerated on 2026-11-09. Vite 8, TypeScript 7, React 19; 94 node tests run by `npm test`,
and two gates of the redesign (D96): `scripts/check-contrast.mjs` inside the tests and
`scripts/style-gate.mjs` behind `npm run gate`, its allow-list empty.*

```
app/web/
├── index.html  public/      # favicon.svg (the brand mark), manifest.json, theme.js (pre-paint)
├── scripts/                 # check-contrast.mjs · style-gate.mjs (+ their tests) · style-gate-allow.txt
└── src/
    ├── main.tsx  App.tsx    # App.tsx holds the rail, the routes and the command palette
    ├── styles.css           # the tokens (one neutral set under both themes) + Tailwind layer
    ├── api/client.ts  live.ts   # ONE hand-written typed client; the server-sent stream
    ├── components/          # ui.tsx (vocabulary) table.tsx charts.tsx PriceChart.tsx command.tsx
    │                        # stepper.tsx StatusStrip.tsx theme.tsx toast.tsx tooltip.tsx tour.tsx
    │                        # notifications.tsx boundary.tsx brand.tsx flag.tsx icons.tsx sale.tsx
    │                        # provider.tsx clock.tsx — and the pure helpers beside them, each with
    │                        # a .test.mjs: format, overlayStack, stepperState, statusStripText,
    │                        # tooltipClip, uniqueKeys, navSplit, clipboard, readiness, notes, cx
    └── features/            # one folder per screen
        ├── dashboard/  inventory/ (the table, drawers, Sell dialog, run console, runs board)
        ├── prices/  sales/  buyers/  imports/ (wizard, deliveries, exits, health scan)
        ├── profile/   # Connects: the accounts you sell from, the provider card, the exits
        ├── tglab/  activity/  people/  settings/ (site settings, lanes, API keys)
        ├── account/   # the signed-in person: AccountPage, Claim, TwoFactor, ScreenLock,
        │              # DevicePermissionsTab, LoginEventsTable, session.ts
        ├── setup/     # the first-run permission screen
        └── onboarding/   # GettingStarted, HelpMenu, the tour's steps
```

Layers are directories, so an illegal import shows up in a diff. The frontend is
feature-sliced, so a change to selling touches one folder.

**The client is hand-written, not generated.** The test that once pinned every path in it to
the OpenAPI document (`test_the_ui_reaches_the_backend.py`) went with the 2026-10-08 suite
purge (REVIEW-2026-11-01 §7.1) and has not been rebuilt; the 2026-11-03 alignment pass checked
every call by hand instead (`bugs.md`). Rebuilding that test is on `docs/TODO.md`.

## 12. MVP versus scale

| Concern | MVP | Later, without redesign |
|---------|-----|--------------------------|
| Process model | One process: API + worker + listener + scheduler | Worker and listener become separate entrypoints against the same tables |
| Database | SQLite WAL | Postgres via SQLAlchemy + Alembic |
| Queue | Tasks table with leases | Same table, or swap the `queue` port |
| Buyers | 3 active + 1 dormant | *n* — they are rows |
| Transports | bot chat, mini app (read), HTTP API, channel | A sell-side buyer API is a fourth adapter |
| Auth | People sign in with their Saba MoBeLa account — email, password and authenticator code — checked by the Saba Center gateway (`infra/center.py`, **D115**), seven days offline, re-checked every five minutes; three roles and named grants here, a per-person screen PIN (**D80**); each person's password opens the vault through their copy of its key, and the recovery key when it cannot (**D112**) | TLS and remote access — the cookie flips `secure`, the `Host` check relaxes, nothing else moves |
| Concurrency | 1 selling conversation | Per-buyer concurrency; the account lease already prevents the dangerous case |

Nothing in the right-hand column touches `domain/`. That is the test of whether the layering
earns its keep.

## 13. The platform: this app beside a hub (decided 2026-11-20)

The table above is the road for **one installation** growing up. The owner's platform is a
different shape, decided on 2026-11-20 (**D181–D196**, the whole design in
`docs/superpowers/specs/2026-11-20-saba-platform-design.md`):

- **The website (`sabamobela.com`) is the one identity** — for people and for programs. This app
  keeps no list of people of its own once it signs in through the person's browser (D185) with
  a key of its own on the PC (D186).
- **The hub (`app/hub/`, PostgreSQL, many tenants) is the source of truth** and runs no Telegram
  work: it holds the accounts, the leases, the files (encrypted file by file, D189) and the one
  event log (D192). Its API and WebSocket answer at `hub.sabamobela.com`, its staff dashboard at
  `center.sabamobela.com`.
- **This app is the executor.** It takes accounts the hub leases to it — one holder at a time
  (D190) —, works them with the layers above, unchanged, and sends every event that matters
  through an outbox over one WebSocket (D191).
- **Clients get a build of their own** (*Saba MoBeLa Desktop*, D187) that sends account files and
  holds none of the team's code.

What stays: `domain/` and the four layers, the worker and its lanes, the gateway and buyer ports.
What moves into a package both sides use: the account model, the importer's checks, the delivery
guard. What the hub does not inherit: SQLite, sessions in memory, the vault that locks when the
last person signs out, and the rule that the first person in is the owner.
