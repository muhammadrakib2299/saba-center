# Architecture

One process, four layers, two ports, one durable queue, one vault. The shape follows from
three facts:

1. The most important operation is **irreversible, slow, and conducted with an untrusted
   counterparty** over an unreliable network.
2. The money is in **routing to the best-paying buyer**, which means a live price feed is a
   first-class subsystem, not a report.
3. Four active buyers across two transports — Telegram bot chats (`TG-LioN | API`, `TG GET`,
   `BOT - STAR`) and Telegram mini app (`NewOne Receiver`), plus their price channels — with
   more buyers representable as data rows.

---

## 1. System view

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  Web UI (React 19 SPA: desktop http://127.0.0.1:8765 · server center.*)      │
│  Dashboard · Inventory · Live runs · Prices · Sales · Buyers · Imports ·     │
│  Hub* · API keys* · Assistant* · Account Lab* · Connects · Settings · Audits │
└───────────────┬──────────────────────────────────────────┬───────────────────┘
                │ REST (JSON) & Remote MCP* (/api/v1/mcp)  │ SSE (/events, /prices/realtime/stream, /ai/ask/stream)
┌───────────────▼──────────────────────────────────────────▼───────────────────┐
│  FastAPI process  (* server-only routes on center.sabamobela.com via onAServer) │
│                                                                              │
│  api/       23 route modules · schemas · auth (gateway/DPoP) · redaction     │
│  ──────────────────────────────────────────────────────────────────────      │
│  services/  99 modules (inventory, imports, selling, buyers, pricing, AI…)   │
│  ──────────────────────────────────────────────────────────────────────      │
│  domain/    PURE: classifier · price parsers · routing · states · sidecar    │
│  ──────────────────────────────────────────────────────────────────────      │
│  infra/     telegram gateway │ miniapp │ hub_client │ vault │ db │ secrets   │
│  worker/    durable asyncio consumer in 8 lanes (51 handlers) · 32 jobs      │
└──────┬───────────────┬──────────────────────┬────────────────┬───────────────┘
       │ SQLite (WAL)  │ filesystem           │ HTTP/DPoP      │ network
┌──────▼──────┐ ┌──────▼──────┐        ┌──────▼──────────┐ ┌───▼───────────────────────┐
│ app.db      │ │ vault/      │        │ app/hub/        │ │ Telegram (MTProto/SOCKS5) │
│ 48 tables   │ │ accounts/   │        │ PostgreSQL 18   │ │ bots · channels · OTPs ·  │
│ (90 revs)   │ │ backups/    │        │ 16 RLS tables   │ │ mini-app requestWebView   │
└─────────────┘ └─────────────┘        │ (h001–h014)     │ │ Anthropic / Gemini (server)│
                                       └─────────────────┘ └───────────────────────────┘
```

Beside `app/server/` sit `app/hub/` (`hub.sabamobela.com`, `hub-staff`, `hub-worker`), `app/mcp/`
(local stdio read-only MCP bridge), `desktop/` (team Electron wrapper `v0.2.3` shipped, `0.2.4` on `dev` with **D251** data-folder move), and
`client-desktop/` (*Saba MoBeLa Desktop* v0.1.0, sealed client intake).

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
| `interactive` | 2 | `lane_interactive_width` | `read_login_code`, `settle_offer`, `end_other_sessions`, `scrub_account`, `reset_cloud_password`, `remove_cloud_password`, `cancel_cloud_password_reset` |
| `sell` | 4 | `lane_sell_width` | `sell_run`, `watch_hand_sale` |
| `import` | 1 | `lane_import_width` | `import_path`, `import_delivery`, `export_chat_history`, `import_chat_history`, etc. — wider than one (`importing.one_import_at_a_time`, review I8). One folder at a time is the design: several folders are a queue in this lane (**D264**), and the speed is inside the one import (`import_pairs_at_once`) |
| `verify` | 4 | `verify_concurrency` | `verify_account`, `reproxy_and_verify`, `conversation_scan`, `provider_exit_and_verify` |
| `sync` | 1 | `lane_sync_width` | price passes, buyer books, 5-min buyer history top-ups (`buyer_history_seconds=300`, D63) |
| `maintenance` | 1 | `lane_maintenance_width` | sweeps (`twofa_sweep`, `unreachable_sweep`, `clear_sweep`, `delivery_sweep`), `tidy_unpacked`, `read_proxy_balances`, `buyer_stats`, `cleanup_sold_accounts`, reconcilers, `ai_brief`, `check_for_update`, `center_keep_alive`, and hub jobs (`hub_handoff`, `hub_sync`, `hub_alerts_check`, `hub_anchor_copy`, wired in `11f5e43e` + `ONLY_WHERE`) |
| `exits` | 1 | `lane_exits_width` | `check_proxies`: *Check exits*, in parts of 500 (**D271**). In `maintenance` the hourly passes stood behind the last part |
| `exclusive` | 1 | — | `backup` — **drains every other lane first**; while they empty, only a login-code read and a sale's sign-out are still admitted (review W4), and nothing is admitted once it has started. It does not begin to drain under a selling run, or under a folder being copied (**D264**): while an import is in flight the other lanes go on, and the import and sell lanes alone take nothing new (`HELD_WHILE_A_FOLDER_ENDS`), so the backup goes before the next folder and before a run asked for meanwhile. Under a run that is already going nothing is held, the next folder included |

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

Task kinds (**49** `@handler` registrations in `app/server/worker.py`, every one assigned to a
lane and enforced by `tests/test_every_task_kind_has_a_lane.py`, `11f5e43e`): imports, verification,
scans, selling/hand-sales/settlement, pricing/books/history, 2FA/clearing (`reset_cloud_password`,
`remove_cloud_password`, `cancel_cloud_password_reset`), reconcilers, cleanup, archive/backup, AI
(`ai_brief`), desktop update (`check_for_update`), and hub (`hub_handoff`, `hub_sync`,
`hub_alerts_check`, `hub_anchor_copy`). Note `AUTO_DISABLED_JOBS` (`verify_sweep`,
`check_proxies`, `seller_health`) remain disabled by default in `app/server/jobs.py` (D175).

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

### 4.1 What a stock of tens of thousands asks of the code (D264)

The owner imported more than 40,000 account files on 2026-12-23 and the app stopped answering.
Nothing was slow in the database: the code built a Python object for each account or exit in
order to count them, and named every account in one statement (SQLite takes 32,766 names). What
holds since, and what a new query is reviewed against:

- **Count, never load.** A figure on a page is a `COUNT` or a `GROUP BY`
  (`readiness.tally`, `proxies.counts`, `proxy_provider._exit_counts`, the bell). The time
  of a statement is not the time of a request: 50 ms of SQL was 17 s of objects.
- **No statement names one value for each account.** A set is asked about by a join or a
  sub-query, or in parts of 900 (`infra/db.in_parts`).
- **A page reads its own page,** and an answer has a size: rows that need a person first, the
  counts of everything, and a field that says what was left out (`items_left_out`, the 500 exits
  of `GET /proxies` beside `GET /proxies/counts`). A list that is cut is filtered by the database,
  and a table sorts its rows itself only when they are all there (`exitList.everyExitIsShown`).
- **Long work is asked for, then asked about.** A pre-scan (`services/prescans.py`) is started by
  `POST /imports/prescans` and read by `GET /imports/prescans/{id}`; it lives in memory, one
  folder is read at a time, fifty may be unfinished at once, and giving it up stops it. A check
  of more than 100 exits is queued in parts of 500.
- **Several folders are one request and one queue** (`POST /imports/batch`, at most 50). They are
  taken one after another by the import lane; the page shows the queue.
- **A request looks first and writes last.** Its first write takes SQLite's one writer until the
  request ends, so nothing on a disk or a network is done after it: the batch request looks at
  every folder, then queues them.
- **One import holds several pairs in hand** (`import_pairs_at_once`, default 4): the files of
  the pairs are written side by side, and each pair still has its own lock, its own transaction
  and its own commit, counted in the folder's order.
- **The queue is read by an index** (`e7b2c4a9d615`): the claim, the tasks of an account, and the
  two orders Inventory is read in.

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
    async def recent_login_code(self, max_age_s: int) -> str | None
    async def authorizations(self) -> list[Authorization]
    async def has_cloud_password(self) -> bool
    async def reset_cloud_password(self) -> Reset2faOutcome
    async def remove_cloud_password(self, password: str) -> Remove2faOutcome
    async def cancel_cloud_password_reset(self) -> bool
    async def service_chat_state(self) -> ...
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

### Live SSE streams (`§9` update)

Besides `GET /events` (`services/live`), two dedicated SSE streams are live:
- `GET /api/v1/prices/realtime/stream`: live country/buyer price updates.
- `POST /api/v1/ai/ask/stream` (`734ade45`): real-time token, thinking/tool-activity, and timing
  events for the Assistant UI on `center.sabamobela.com`.

## 11. Folder structure

### Backend (`app/server/`, `app/hub/`, `app/mcp/`)

*Verified on 2026-12-23, by counting: `app/server/` holds **23** route modules, **99** services
(incl. 6 under `services/ai/`), **51** worker handlers in **8** lanes, **32** scheduled jobs,
**48** SQLite tables across **94** Alembic migrations (head `e7b2c4a9d615`), **72** `Settings`
fields (`config.py`), and **33** UI overrides (`app_settings.py`). Beside it live `app/hub/`
(**28** modules at its top, **16** PostgreSQL 18 RLS tables, **14** migrations `h001`–`h014`) and
`app/mcp/` (local stdio MCP).*

```
app/server/
├── main.py                  # FastAPI app + lifespan, ActorContext, loopback/proxy guards, 23 route modules
├── serving.py  banner.py    # uvicorn + proxy-header config; start banner
├── preflight.py             # pre-serve checks
├── config.py                # pydantic-settings — 72 settings, each in docs/env.md; no .env is read (D101)
├── worker.py                # durable consumer + 51 @handler task kinds across 8 lanes
├── lanes.py  jobs.py        # lane widths/balancer (D74); 32 scheduled jobs (4 SWITCHES, 6 ONLY_WHERE, 3 AUTO_DISABLED)
├── schema.py                # ensure_schema() — upgrades SQLite to head e7b2c4a9d615 at startup
├── cli.py                   # doctor · import · accounts · stats · verify · proxy-refresh · buyers · reconcile · sales · backup · users · serve
├── tools_setup.py           # Account Lab tool downloader/verifier (D95)
├── api/
│   ├── deps.py  errors.py  schemas.py  reference.py  downloads.py  delivery_guard.py  idempotent.py  openapi.py  callers.py
│   └── routes/  accounts  ai  api_keys  approvals  auth  buyers  cleanup  device_permissions  health
│                desktop  hub  imports  mcp  me  network  ops  sales  sellers  selling  site_settings  tglab  users  window
├── services/                # 99 modules (incl. services/ai/: assistant, providers, schedule, store, tools, __init__):
│   │                        # inventory · importing · hub · hub_mode · hub_offers · cloud_password · selling · ...
├── domain/                  # PURE — stdlib only, zero I/O or Telethon
├── infra/                   # db (48 tables) · telegram/ (ONLY place Telethon lives) · miniapp/ · hub_client · vault · secrets
└── migrations/              # alembic — 94 revisions, head e7b2c4a9d615_a_large_inventory_is_read_by_an_index.py
```

**33 settings** in `services/app_settings.py` can be toggled without a restart (including hub
switches `work_from_the_hub`/`send_imports_to_the_hub`, `clear_cloud_passwords_automatically`, AI
settings on server, safety/lanes/backups).

### Frontend & Desktop (`app/web/`, `desktop/`, `client-desktop/`, `deploy/`)

*Verified on 2026-12-26: React 19 + TypeScript 7 + Vite 8 + Tailwind 4, **568** node tests across
69 files (66 beside the code, 3 in `scripts/`), `check-contrast.mjs` (52 text pairs + 4 focus pairs per theme), `style-gate.mjs` (empty
allow-list). Also `desktop/` (`v0.2.3` shipped, `0.2.4` on `dev` with **D251** data-folder move; 11 `node --test` files), `client-desktop/` (`v0.1.0`, clients'
sealed-delivery Electron app), and `deploy/` (Docker Compose for `saba-center`, `hub`, `hub-staff`,
`hub-worker`, `hub-postgres`, `hub-migrate`).*

## 12. MVP versus scale (historical comparison; platform now live in §13)

| Concern | Single PC | Live Hosted & Fleet (`2026-11-29`) |
|---|---|---|
| Process model | FastAPI + worker + scheduler in one process | Docker `saba-center` + `hub` + `hub-staff` + `hub-worker` + `hub-postgres` |
| Database | SQLite WAL (48 tables, 93 revs) | SQLite WAL on center/PCs + PostgreSQL 18 (16 RLS tables, `h001`–`h014`) on hub |
| Buyers & concurrency | 4 active buyers (`bot_chat` + `mini_app`); concurrent runs per free connected seller | Same core engine (`domain/`, ports, lanes) unchanged |
| Auth | `center.sabamobela.com` gateway (**D115**) + PIN (**D80**); a PC started from source checks its own sign-ins while the gateway is closed (**D261**) | Two-step sign-in (**D207**), Keep me signed in (**D208**), browser PKCE + DPoP (**D210**), `sabamobela.com` IdP |

## 13. The platform: `center`, `hub`, `desktop`, and `client-desktop` (live 2026-11-29)

*Since 2026-12-22 the server that carried `center`, `hub` and the website is closed, and a new one
is planned. What runs meanwhile, and what was on the old one, is `docs/OPERATIONS.md` §13; how a PC
signs in without the gateway is **D261**. The section below is the platform as built.*

Designed on 2026-11-20 (**D181–D196**) and shipped across **D197–D247** + 2026-11-29 updates:

- **`sabamobela.com` is the identity provider** for staff and clients (browser PKCE + DPoP device
  binding for installed programs, **D210**; **D115** for form sign-in).
- **`app/hub/` (`hub.sabamobela.com` + internal `hub-staff:8771` + no-egress `hub-worker`) runs on
  PostgreSQL 18 with Row-Level Security** (**D199**): holds multi-tenant sealed intake blobs, leases
  one holder per account, maintains HMAC `offer_marks` (`h014`) under a door key (`SABA_HUB_OFFER_KEY`
  keeping worker `blind_key` isolated), and stores hash-chained `events` anchored daily
  (`chain_anchors`). Communication uses authenticated HTTP + DPoP (`hub_sync` / `hub_handoff` /
  `hub_alerts_check` / `hub_anchor_copy`), not WebSockets.
- **`center.sabamobela.com`** hosts team server-only surfaces (`Hub`, `AI Assistant` with SSE
  streaming, `Remote MCP` at `/api/v1/mcp`, `API keys`, `Account Lab`) while **desktop PCs** run
  local Telegram work, optionally lease from or push imports to the hub (`Work from the hub`,
  `Send imports to the hub`), check/report cross-computer offer marks, and self-update from `v0.2.3+` (**D247**).
- **`client-desktop/` (*Saba MoBeLa Desktop*, `v0.1.0`)** lets clients scan, seal locally with
  DPAPI-protected keys, and upload batches directly to `hub.sabamobela.com`.
