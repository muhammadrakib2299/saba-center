# Database

SQLite (WAL) via SQLAlchemy 2.0, migrated with Alembic. Every table exists because a business
rule in [`PRODUCT.md §6`](PRODUCT.md#6-business-rules) needs it; the rule is cited.

**Conventions**

- `id` INTEGER PRIMARY KEY; natural keys get unique indexes.
- Timestamps are ISO-8601 UTC `TEXT` (SQLite has no native type; ISO-8601 sorts correctly).
- **Money is `INTEGER` cents. There is no `REAL` column in this schema** (**B12**).
- Enums are `TEXT` with `CHECK` constraints — the only thing that would have prevented **F7**.
- Soft delete (`deleted_at`) only on `accounts`; everything else is append-only or config.
- Secrets are ciphertext in `*_enc` columns.
- `PRAGMA journal_mode=WAL; synchronous=NORMAL; foreign_keys=ON; busy_timeout=15000` —
  `foreign_keys` is off by default in SQLite and must be set per connection.

---

## 1. Map

```
imports ──< accounts >── proxies
              │  │
              │  └──< account_events            (append-only history)
              │
              └──< offers >── transcripts
                    │  │
                    │  └──< sales ──< sale_adjustments
                    │
             sell_runs ─┘        buyers ──< buyer_markers
                                    │  ├──< buyer_country_prices
                                    │  ├──< buyer_price_history
                                    │  ├──< buyer_channels ──< buyer_channel_posts
                                    │  ├──< buyer_balances
                                    │  ├──< buyer_messages >── seller_accounts
                                    │  └──< country_capacity
                            seller_accounts ──< conversation_scans >── accounts
                                                       └──< account_conversations

users                                            (a team is a label on the row, D60)
  └──< login_events                              (every sign-in attempt)

tasks · audit_events · settings · sync_runs      (no parents)
```

`buyer_messages` and `buyer_channel_posts` are **the buyer record** (§3.24, §3.25): the one
deliberate exception to the no-stored-content rule, scoped to a buyer's own bot and a buyer's
price channel — never a person, a group, or an inventory account's chats (**D39**).

`conversation_scans` and `account_conversations` hang off **either** an inventory `account`
or a `seller_account` — exactly one, by CHECK (§3.21).

## 2. State enums

```
liveness      : unknown | alive | dead | banned
availability  : unverified | sellable | held | locked_2fa | offered | sold | quarantined
offer_state   : queued | precheck | dialing | offered | awaiting_reply | replied |
                classified | settling | settled | needs_attention | aborted
verdict       : sold | duplicate | rejected | failed | unknown | country_full |
                blocked | needs_2fa | rehearsed | skipped_already_tried | stopped
run_state     : queued | running | paused | stopping | stopped | completed | failed
transport     : bot_chat | mini_app
price_source  : channel | channel_post | command | manual
task_state    : pending | leased | done | failed | dead
```

`liveness` and `availability` are separate on purpose —
[`ANALYSIS.md#c3`](ANALYSIS.md#c3--status-vocabulary-vs-actual-data).

## 3. Tables

### 3.1 `imports`

*Provenance for every account · rules: B1, B2*

`id` · `source_path` · `source_kind` · `started_at` · `finished_at` ·
`found_pairs` · `imported` · `duplicates_skipped` · `quarantined` · `orphans_resolved` ·
`operator_note` · `error` · `verify_after` · `check_proxies`.

`source_kind` was specified as `folder`/`zip`/`inbox` and is written exactly once, as the
literal `"folder"`, by the only code that creates a run — a zip and an inbox were never built.
It stopped being published on `/imports` on 2026-09-07 (§183), where it gave every client a
constant to carry that no screen has ever drawn. The column stays: it is cheap, and the day an
import comes from something other than a folder it is where that fact belongs.

Counts must reconcile: `found = imported + duplicates_skipped + quarantined`. This table is
what answers "where did this account come from, and what else arrived with it" — the question
every data-quality finding in the audit ends at.

`verify_after` and `check_proxies` record **what the operator asked for**, not what a task
payload happened to carry. They exist because a payload dies with its task: with verification
switched off there were no `verify_account` tasks to count, so the post-import scan could
never reach "done" and the screen span forever. The run row can now be asked, so the answer
is *"verification skipped"* rather than a spinner.

`error` and the derived `status` (`running` · `completed` · `failed`) close the other half:
a fatal import used to leave `error` unwritten — the column existed and nothing ever set it —
so a failed import was indistinguishable from an empty one in history.

### 3.1b `import_items`

*One line of the import report · rules: B1, B2*

`id` · `import_id` · `phone` · `outcome` · `detail` · `country_iso` · `created_at`.

`outcome` is `imported` · `duplicate` · `quarantined` · `resolved`, and the four are what
make the report modal's counts reconcile — `found = imported + duplicates + quarantined`,
with `resolved` counting inside `imported` because a completed orphan *is* an import (**B2**).
Every non-imported artefact is one row and one click away, which is the whole answer to the
audit's invisible-orphans finding (**F1**, **F2**).

### 3.1c `quarantine_items`

*Broken artefacts, visible rather than skipped · rules: B2, F1, F2*

`id` · `import_id` · `reason` · `phone` · `filename` · `stored_path` · `source_path` ·
`note` · `created_at` · `resolved_at` · `resolved_by_import_id`.

`reason` is `orphan_session` · `orphan_sidecar` · `bad_sidecar` · `bad_session` ·
`legacy_marker` · `collision` · `dead_session` · `banned_account`. Index `(reason,
resolved_at)` is what makes "what is still open" a query.

The last two are **D41**'s: an account Telegram refused is not inventory, so its row is removed
and its pair is kept here with the verdict in `note`. They are distinct from `bad_session`,
which means the file could not be *read* — a dead session reads perfectly, it is the
authorisation behind it that is gone. `dead_session` and `banned_account` are kept apart
because they mean different things commercially: a revoked session may sit on a perfectly good
number, a ban does not.

**Quarantine is a waiting room, not a bin.** An orphan half-pair is resolved — never deleted
— when a later import supplies its missing half, and the row records which import did it. An
orphan sidecar is also the *signature of a completed sale* rather than a broken file, since
`log_out()` deletes the `.session` and leaves the `.json` (**N15**), which is why this table
carries a phone: it can be matched against the ledger before anything is called broken.

### 3.2 `proxies`

*Extracted from sidecars, deduplicated · rules: R5*

`id` · `kind` (`socks5`/`socks4`/`http`, from the sidecar's numeric type — **C4**) · `host` ·
`port` · `username` · `password_enc` · `rdns` · `health` (`unknown`/`ok`/`degraded`/`dead`) ·
`last_check_at` · `fail_count` · `success_count` · `last_code` · `last_detail` ·
`credential_fingerprint` · `retired_at` · `saved_at`. Unique `uq_proxy_identity_v2 (kind, host,
port, username, credential_fingerprint)`.

**`retired_at` is "out of service", never "deleted".** Custody and admission are separate
(**D41**), so a number Telegram refuses leaves inventory and leaves its exit row behind.
Nothing collected them: on 2026-09-02 one machine held 97 accounts and 254 exit rows, and the
hourly sweep dialled all 254 — six minutes and eighteen seconds, two thirds of it spent on
exits carrying nothing, with the app answering requests in 7.9 s while it ran. The same
leftovers made *"an exit is not answering"* unable to escalate, because 14 of 254 is a warning
however many of the exits in use are dead.

An exit with no account we still hold is stamped and stops being dialled, counted, listed or
escalated on; attaching an account to it clears the stamp the same instant
(`services.proxies.get_or_create`), which is what importing onto an old exit does. The row
itself stays, because it holds a sealed credential and is named by offers and by history.
`services.proxies.retire_unused` maintains it, and runs in **its own transaction before** each
sweep — a write inside the sweep would hold SQLite's write lock across every dial, which is
§96 (*database is locked*) exactly.

**`saved_at` is an exit the operator kept for later** (2026-10-07, *Connects → Proxy*): typed
in, tested, saved, and offered by name in *Change proxy*. It may carry no account at all —
waiting for one is the point — so `retire_unused` never retires it; the hourly sweep still
checks it. While it carries nothing it is a spare, and a spare is left out of what the
breaker and the exit notices judge (`services.proxies.IN_USE`): a healthy one must not hide
a total outage of the exits in use, and a dead one is a red row, not an alarm. Removing it
is refused while an account we hold dials through it; otherwise it is retired like any
other.

**The fingerprint is the identity, and it had to be.** Until 2026-08-27 a proxy row was
`(kind, host, port, username)` — the password deliberately excluded, on the assumption that
one endpoint plus one username means one credential. The real stock falsified it: 22 sidecars
sharing a hostname, a port and a username, each carrying a **different password**. They
collapsed into 2 rows, and 20 accounts were pointed at a credential that was not theirs.

`credential_fingerprint` is SHA-256 of `username\0password`, hex. The password itself never
enters an index, a log, the UI or an export. A rotated credential becomes a **new row**;
nothing is overwritten in place, so an account can never silently inherit another account's
exit. Rows migrated from before the change carry the literal fingerprint `legacy`.

### 3.3 `accounts`

*Inventory · rules: B1–B5, B20*

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `phone` | TEXT | **UNIQUE** — E.164 digits, no `+`. The identity (**B1**) |
| `telegram_user_id` | INTEGER | |
| `first_name` / `last_name` / `username` | TEXT | UTF-8 (**V6**) |
| `liveness` / `availability` | TEXT | CHECK enums |
| `country_iso` | TEXT(2) | **derived from the phone** (**B4**) |
| `country_source` | TEXT | `e164` \| `sidecar` \| `ambiguous` — makes **R4** explicit |
| `dial_code` | TEXT | used to join price lists |
| `sidecar_country` | TEXT | verbatim, including junk like `117` (provenance only) |
| `import_id` / `proxy_id` | FK | |
| `vault_path` | TEXT | derived, immutable (**B20**) |
| `api_id` | INTEGER | 6 or 4 in this stock (**V5**) |
| `api_hash_enc` | BLOB | |
| `device_fingerprint` | TEXT (JSON) | app_version, device, sdk, langs, tz_offset, perf_cat |
| `has_photo` / `photo_at` | INTEGER / TEXT | the profile photo. `has_photo=0` **with** a `photo_at` means we looked and there is none; both null means nobody has looked — the drawer draws those differently. The JPEG lives in the vault, not the row |
| `dialogs` / `dialogs_at` | TEXT (JSON) / TEXT | chat counts by kind — `private`, `bots`, `groups`, `channels`, `archived`, `unread`, `total`. Filled by verification, the only moment the account is legitimately open |
| `twofa_present` | INTEGER | |
| `twofa_password_enc` | BLOB | the **R2** gap is `twofa_present=1 AND twofa_password_enc IS NULL AND twofa_wall=0` |
| `twofa_wall` | INTEGER | The registrator saved this session **at** the cloud-password wall and never signed in (§240). A password stands, and it is deliberately *not* `twofa_present`: that flag is what `cloud_password_gap` is built from, and everything reading the gap offers the seven-day reset — a request only a signed-in session can make. Written at import from the sidecar's own `twofa_state`, never by Telegram |
| `cost_cents` | INTEGER | **[Q1]** — null until answered; the column exists from day one (**M1**) |
| `register_time` / `imported_at` / `last_verified_at` | TEXT | |
| `verify_result` | TEXT | `alive`/`dead`/`unreachable`/`needs_2fa`/`no_exit`/`wrong_number`. `no_exit` is a verify that did not dial: the account has no exit (**D99**). `wrong_number` is a session that signs in — as a different number than the row's; the row is set aside and its note names both (review I7) |
| `unreachable_since` / `unreachable_attempts` / `unreachable_last_at` | TEXT / INTEGER / TEXT | The current **unreachable streak** (§260): when the first dial of it failed to reach Telegram's answer, how many dials through an exit have failed since, and the last try. Written by verification (a miss starts or extends it; **any** answer from Telegram clears all three) and by the re-proxy (a fresh exit that finds no working exit moves `unreachable_last_at` and counts no attempt — the provider's outage is not evidence about the account). The hourly `unreachable_sweep` retries by them — 1 h after a miss, then 3, 6, 12 h, then daily, for 14 days — and the proposal to mark an account dead reads them: 7 days and 3 attempts, still in the pool. Migration `6e2156a08d53` backfilled them from the `account.verify_unreachable` audit rows after each row's last Telegram answer (sold rows left out) |
| `flood_until` | TEXT | **Telegram's own wait** on this account: nothing that only dials it goes out before this (**D103**, review T3, migration `d5f1b8e42a70`). Written by `verification.note_flood_wait` — which the one opener of a stock account's connection calls (`verification.open_account`) — and never shortened. Read by `worker.claim_one` (the kinds in `WAITS_OUT_A_FLOOD_WAIT` are not claimed), by a verify (answers `flood_wait` without dialling), by the run's pre-flight and `eligible`, by the unreachable ladder, and by readiness. **Kept after the wait has passed**, until Telegram answers the account again: non-`NULL` means *the last miss was Telegram's wait, not the exit's*, so `inventory.exit_in_doubt` is false, the exit doors refuse (`account.flood_wait`) and the re-proxy changes nothing. Any dialled answer clears it. The operator's own accounts have the same thing as `seller_accounts.cooldown_until` |
| `other_sessions` / `other_sessions_at` | INTEGER / TEXT | How many authorizations **besides ours** were live at the last verification, and when that was counted. **This is what a buyer refuses to pay for** — TG GET's *"you have an active session you haven't logged out from"* is about the registrator's login, not ours (**D46**, **B7b**). Read on the same dial as the snapshot, never allowed to change a verdict. `NULL` means nobody has looked, which is a different fact from `0` and is drawn differently. Acted on since **D57**: the other devices are signed out *before* a hand-over, from the account's own connection, never after one |
| `other_sessions_detail` | JSON | The other devices themselves — `device`, `app`, `ip`, `country`, `created_at`, `active_at` per entry, as Telegram's own Devices screen lists them. What turns "1 other session" into a registrator's tablet with a date. No secret in it (**D57**) |
| `session_created_at` | TEXT | When *our* session on this account was created, as Telegram lists it. Telegram lets a session end the others only once it is a day old, so this plus 24 h is when a shared account can be made ours alone (**D57**) |
| `waiting_until` | TEXT | When a *Waiting* fate ends. Set with the fate — a sessions reset Telegram will allow from then, a cloud-password reset that completes then — and read by the hourly `possession_sweep`, which puts the account back and re-checks it, or holds it when a buyer may have it (**D98**). Indexed; `NULL` on every other row |
| `waiting_kind` | TEXT | *What* it waits for, so the sweep knows what to do on the day: `sessions` (release, sign the other devices out — **D57**) · `twofa_reset` (ask Telegram again; only its *ok* puts the account back — **D59**) · `NULL` (a date the operator typed; release and re-verify) |
| `scrubbed_at` | TEXT | When this account was last **cleared back to what a fresh signup looks like** — photos, bio, last name, username, contacts, drafts, chat history, block list and the other devices, gone *at Telegram* (**B37**, **D68**). Not a sign-out: the credential is untouched and the account stays as sellable as it was. The date is here because the profile columns beside it are emptied by the same pass, and a cleared username is a different fact from a number that never had one |
| `held_reason` | TEXT | the `keep/` policy, finally written down (**M7**) |
| `disposition` | TEXT | **nullable**, validated in Python (no CHECK) — `frozen` \| `banned` \| `dead` \| `deleted` \| `waiting` \| `duplicate`. *Why* an account was set aside by hand: the operator's own verdict on stock that did not sell (TG GET's `frozen by the company`, a session gone dead). Only ever non-null while `availability = quarantined`; `NULL` is the generic *Set aside*. Cleared on release. Since **D62** also the buyer's verdict: a number refused as spam *after* the hand-over is filed as `frozen` with a dated note — the one way a `sold` row leaves `sold`. Distinct from Telegram's refusal at verification, which removes the row (**D41**) |
| `sold_offer_id` | INTEGER | Which offer sold it. Documented from P3 and **not migrated until 2026-08-26** — settlement and reconciliation both assigned it and SQLAlchemy dropped it on every flush. No FK: a legacy ledger row may name an offer that predates this database |
| `notes` | TEXT | |
| `lease_owner` / `lease_until` | TEXT | one client per account (**B23**, **I6**) |
| `created_at` / `updated_at` / `deleted_at` | TEXT | |

Indexes: `phone` unique · `(availability, country_iso)` · `(availability, last_verified_at)` ·
`liveness` · `disposition` · `import_id` · `proxy_id`.

`(availability, country_iso)` carries the whole product: the inventory table, the price matrix
and the run's candidate query.

### 3.4 `buyers`

*Rules: B13, B24, F6, C11*

| Column | Type | Notes |
|--------|------|-------|
| `id` · `key` | INTEGER PK · TEXT UNIQUE | `tglion`, `tg_get2`, `newone`, `botstar` |
| `display_name` · `bot_handle` | TEXT | `TG-LioN \| API` · `@TGLionAPI_bot` (display only) |
| `peer_id` · `peer_pinned_at` | INTEGER · TEXT | **the real identity** (**B13**, **N1**) |
| `transport` | TEXT | `bot_chat` \| `mini_app` |
| `commands` | TEXT (JSON) | `{start, sell, prices, cancel, settings, language}` — menus differ |
| `dialogue` | TEXT (JSON) | the declarative sale script (**B25**). There is no `dialogue_version`: `rules_version` below already hashes the dialogue with the markers |
| `rules_version` | TEXT | hash of enabled markers + dialogue; stamped on every offer (**N4**) |
| `expects_otp` · `requires_2fa_password` | INTEGER | |
| `signout_on_duplicate` | INTEGER | (**B8**) |
| `supports_automated_settlement` | INTEGER | 1 for NewOne since **D93** (2026-10-04) |
| `verification_seconds` | INTEGER | drives the pending pill |
| `code_attempts` · `code_wait_seconds` | INTEGER | defaults 3 / 40 |
| `active` · `live_runs_enabled` | INTEGER | 4 active buyers (`tglion`, `tg_get2`, `newone`, `botstar`); live runs earned, not defaulted (**C1**) |
| `sold_rate` | REAL | *computed statistic, not money* — the routing tie-break. Written hourly by the `buyer_stats` job (`pricing.refresh_sold_rates`): sold ÷ (sold + rejected + duplicate) over live, non-aborted offers, shrunk toward the pooled rate with weight 10. NULL only when no buyer has a decided offer |
| `notes` | TEXT | the per-buyer facts table in [`BUYERS.md §9`](BUYERS.md#9-per-buyer-facts-as-they-are-learned) |

### 3.5 `buyer_markers`

*The classifier, as data · rules: B10, N4*

`id` · `buyer_id` · `kind` · `pattern` · `is_regex` · `priority` · `enabled` ·
`created_at` · `retired_at` · `created_by` · `source` (`legacy_config`/`operator`/`review`).

**`kind` is one of exactly seven, and the list is `classifier.KIND_ORDER`:**
`duplicate` · `blocked` · `needs_2fa` · `country_full` · `failed` · `rejected` · `sold`.

This line used to name `price`, `asks_code` and `asks_password` as kinds and to omit
`rejected`. None of the first three is evaluated by anything — a marker saved with one would
sit in the table and never fire, and never say why — and `rejected` is the one TG-Lion's
`Freeze … No Add` maps to, so leaving it out omitted a verdict that costs an account.

**Kind order is fixed in code**, not by `priority` (**B10**); priority only orders patterns
within a kind. Rows are never edited — they are retired and replaced — so `rules_version` is
stable and every offer records the rules that judged it.

### 3.6 `buyer_country_prices`

*What each buyer pays · rules: B26, B27, B29*

| Column | Type | Notes |
|--------|------|-------|
| `buyer_id` · `country_iso` | FK · TEXT(2) | PK together |
| `price_cents` | INTEGER | integers only; `1.4$` is `140` |
| `qty_wanted` | INTEGER | How many the buyer still wants, when the list says. NULL means *not published*, which is different from zero |
| `source` | TEXT | `channel` \| `command` \| `manual` |
| `capacity` | TEXT | `open` \| `full` \| `unknown` — TG-Lion publishes `→ Full` inline in its price list, so a closed country is known before an offer is spent (**B27**) |
| `raw_line` | TEXT | `[🇺🇿]+998–UZ: 0.40$` — the evidence behind the parse |
| `observed_at` | TEXT | staleness is shown, never hidden. Both `readiness` and `routing` refuse a price older than six hours. When the price was last **seen**, not when the buyer posted it: a channel price is stamped at each read (**D26**), and a post's own date is only compared, never stored (review P3) |
| `delisted_at` | TEXT | When a *complete* list from this buyer last omitted the country. Not buying is a different fact from paying less (**B19**); NULL means currently listed |

> **Four columns this table was documented with and never had:** `qty_available`
> (it is `qty_wanted`), `verification_seconds` (the window is read per *account* from the
> buyer's own reply, not per country), `direction` (**[Q4]** was closed by **D25** — no
> buyer API, so nothing charges us) and `parse_ok`/`stale_after` (**B29** is enforced by
> never writing a failed parse at all, so there is no flag to keep). The §4 matrix query
> below is written against the real columns.

### 3.7 `buyer_price_history`

*Rules: M13*

`id` · `buyer_id` · `country_iso` · `price_cents` · `source` · `observed_at`. Append-only.
Turns a payout cut into an alert instead of a surprise in the monthly total.

### 3.7b `price_alerts`

*What a price did that is worth a person's attention · rules: B29, M13*

`id` · `buyer_id` · `country_iso` · `code` · `detail` · `from_cents` · `to_cents` ·
`created_at` · `acknowledged_at`.

`code` is `price_drop` (a payout cut past the threshold), `parse_failed` (a line that looked
like a price and was not understood — kept verbatim, because the old price was **not**
overwritten, **B29**), `delisted` (a buyer's complete list stopped carrying a country,
which is a different fact from paying less) or `receipt_below_list` (a run's receipt named
less than `offers.listed_price_cents` by the same threshold, **D141**; `from_cents` is the
list, `to_cents` the receipt).

`acknowledged_at` was filtered on and never written until 2026-08-26, so the "Needs a look"
panel could only grow. `POST /prices/alerts/{id}/ack` writes it.

### 3.7c `price_feed_health`

*How an asked price feed is doing · rules: P2, migration `c3e7a1f45b92`*

`buyer_id` · `source` (PK together) · `last_checked_at` · `last_ok_at` · `last_parsed` ·
`best_count`. One row per buyer and *asked* source (a bot's `/cap` or `/list`, `source =
"command"`; a channel is passive and not tracked). The stale-price notice reads the newest
price of any source, and a channel is stamped every pass, so a dead `/cap` behind a live
channel never trips it — BOT - STAR's returned nothing readable 5–9 Nov 2026 and the bell said
nothing. This records the pass just run so a feed *being asked and returning nothing* (`last_parsed
= 0` while `best_count > 0`) can be told from one that is quiet because nothing changed, and
raised on the bell as *"0 of 212 since 05 Nov"*.

### 3.8 `buyer_channels`

*Price feeds · rules: B26, C10*

`id` · `buyer_id` · `channel_peer_id` (**pinned, never a link**) · `title` · `invite_or_handle`
· `format_key` (which parser) · `joined` · `last_post_at` · `last_parsed_at` · `active`.

`channel_peer_id` is Telethon’s **bare** channel id — `2335370166`, not `-1002335370166`,
which is the marked form a `t.me` link and the web client show. Two rows exist today:
TG-Lion’s `@TGLion_API` (`2335370166`) and NewOne’s *Receiver News* (`3962208686`).

Both post **one country per message**, so the reader parses the whole lookback window as a
single list rather than message by message, and it runs *before* the price command so the
buyer’s own list has the last word (**D26**).

TG-Lion's `@TGLion_API` is configured here; NewOne's channel once **[Q5]** is answered.

### 3.9 `buyer_balances`

*The buyer's own books · rules: B31*

`id` · `buyer_id` · `seller_account_id` (FK `seller_accounts`, `ON DELETE SET NULL`, nullable,
indexed `ix_buyer_balances_seller_account_id`) · `account_id` · `balance_cents` · `pending_cents` ·
`income_cents` · `sold_count` · `unverified_count` · `rank` · `source` · `raw` · `fetched_at`.

`account_id` is the buyer's **own** id for us — TG GET's `ID`, TG-Lion's `Account ID` — never
ours, and the number the operator quotes in a support chat. `seller_account_id` records **which
connected account** the books were read through: a buyer keeps a separate account per operator
Telegram, so the mirror is read through *each* connected account and tagged with the one it came
from (null on rows that predate per-account tracking — added 2026-08-28).

Filled hourly and on connect by the `sync_buyer_books` job, which reads each buyer's own account
page — TG GET's `/account`, TG-Lion's `/settings` — through every connected account that has an
**observed route** to that buyer (its conversation scan saw that bot), never cold-messaging; plus
NewOne's mini-app Payments overview (read + assist). Parsed by `domain/buyer_messages.parse_balance`,
stored via `reconciliation.record_balance`. Never authoritative for our accounting — it is the
*other* side of the reconciliation (**N12**, **D24**).

### 3.10 `seller_accounts`

`id` · `phone` · `telegram_user_id` · `username` · `label` · `authorized` · `session_path` ·
`last_check_at` · `active` · `role` · `has_photo` · `photo_at` · `dialogs` · `dialogs_at` ·
`last_error` · `cooldown_until` · `history_synced_at` · `created_at`. Several may be connected
(**B28**). The login code is typed by the operator and never stored. `history_synced_at` is
when the account's buyer record (§3.24, §3.25) was last brought up to date — null until the
first sync has read it (added in `d9a4c2e7b1f3`).

The seven columns after `active` make a connected account managed like the inventory it sells,
and mirror what `accounts` already carries so the two read the same way:

- `role` — `prices` \| `offers` \| `both` (CHECK). Lets a second connected account be failover
  or load-spreading rather than decoration; `both` is what a single account has always done.
- `has_photo` / `photo_at` — the profile photo, on the same `looked-and-none` vs `never-looked`
  rule as `accounts` (`has_photo=0` with a `photo_at` means we looked and there is none).
- `dialogs` / `dialogs_at` — chat counts by kind, from the last health snapshot.
- `last_error` — the most recent health failure, sanitised; cleared when it next answers.
- `cooldown_until` — a flood wait defers the next check to here rather than hammering (**V5**).

**State stays derived** from `authorized × active × last_error × cooldown_until`, never
duplicated into a status column — two sources of truth for one fact is how the *3 connected /
2 connected* split (**§48**) happened.

There is **no `buyer_seller_bindings` table.** It was specified here and never built, and it
does not need to be: `offers.seller_account_id` and `sell_runs.seller_account_id` already
record which account acted. A binding table earns its place only when a buyer must be pinned
to one seller, which nothing requires yet.

**`is_default` is held by a connected account** (**D56**, §159). `disconnect` hands it to the
first other connected account or clears it; a connecting account adopts it when no connected one
holds it; and startup moves a flag left on a signed-out row. A signed-out default is what made two
pages follow nobody after a swap.

### 3.11 `sell_runs`

*Rules: B15, B30*

`id` · `buyer_id` · `seller_account_id` · `state` · `dry_run` (no DB default — always
explicit, **C1**) · `params` (JSON: `phones` — the accounts the run actually took, which is
also the set its `confirm_token_hash` covers; `skipped` — `[{phone, reason}]`, the ticked
accounts it did not take and why; `limit`; `retry_tried`; `error` on a failed run) ·
`confirm_token_hash` · `routing_reason` (JSON — why this buyer was chosen) ·
`expected_revenue_cents` · `candidate_count` · `offered` · `sold` · `duplicate` · `failed` ·
`unknown` · `earned_cents` · `stop_reason` · `rules_version` · `started_at` · `ended_at` ·
`parent_run_id`.

`expected_revenue_cents` beside `earned_cents` is how "the price list said $0.70 and we got
$0.40" becomes visible per run.

`state` is always finished: `completed` · `stopped` (the operator, or two consecutive account
errors) · `failed` (something around the loop threw — the reason is in `params.error`). A run
left `running` used to be possible and meant the worker had died mid-batch with the task queued
for a retry, which would have started a **second** run over the same numbers; the task now
carries `max_attempts = 1` and the run finishes its own row in a `finally` (§96).

`sold` counts a **sold verdict** and nothing else, so a run that handed accounts over and booked
pending sales legitimately reads `sold = 0` — until the buyer credits them. What the operator sees
is derived from the offers (UI-UX §4.3) — the ledger's counter is right about what it counts.

**The counters are a recount of the run's offers, not a snapshot of the run's memory** (§257).
`offered` · `sold` · `duplicate` · `failed` (`failed` + `rejected`) · `unknown` · `earned_cents`
are written by `selling.recount` at three moments: the run's own closing block, the startup
recovery of a run whose process died, and — the reason it exists — whenever reconciliation writes
a buyer's later word onto one of a *finished* run's offers (`selling.follow_late_verdicts`, once
per pass). A run still going keeps its own counters. `earned_cents` sums the sold offers at the
newest sale's price where one was booked, zero where that sale was refused, and the offer's own
price only where no sale exists. Migration `473c16eecb5b` recounted the rows written before this:
15 of 35 on the operator's laptop, `sold` 3 → 32 across the runs.

### 3.12 `offers`

*The unit of work and of accounting · rules: B6, B16*

`id` · `run_id` · `account_id` · `account_phone` · `buyer_id` · `attempt_no` · `state` ·
`verdict` · `stage` · `stage_at` · `rules_version` · `matched_marker_id` ·
`quoted_price_cents` (what the list promised) · `price_cents` (what the buyer confirmed) ·
`listed_price_cents` (what this buyer listed for the country when the offer began — the price the
operator was shown, written at pre-flight; **D141**, migration `e8b2c6f41d07`) ·
`price_source` (`bot_field`/`parsed`/`none`) · `dry_run` · `proxy_id` · `seller_account_id` ·
`otp_attempts` · `otp_received` · `sign_out_required` · `signed_out` · `handover_ack_at` ·
`sessions_ended` (how many other devices were signed out right before this hand-over, **D57**;
`0` is an account that was already alone, `NULL` an offer made before the step existed) ·
`archive_manifest` (JSON) · `error_code` · `error_detail` · `source` · `reviewed_at` ·
`queued_at` · `sent_at` · `replied_at` · `settled_at` · `verification_deadline_at`.

Indexes: `(account_id, buyer_id)` · `(buyer_id, verdict)` · `run_id` · `settled_at` ·
`(verdict, state)` for the review queue.

`stage` / `stage_at` (both nullable) are the **live** position inside the buyer's own sequence,
written as the dialogue walks the script: `submitting_number` → `awaiting_otp_request` →
`otp_requested` → `reading_code` → `code_sent` → `awaiting_receipt` → `account_received` →
`buyer_processing`. `state` is the coarse lifecycle the ledger keeps and cannot say any of
this — *the number has been submitted*, *the buyer has asked for the code* and *the buyer is
holding the account* are three different facts, and the console needs all three (**D44**). An
offer from before this column simply has none; no verdict changes.

**A manual offer with no verdict is a hand-sale in progress** (**D45**). Opening *Sell by hand*
inserts `Offer(source="manual", verdict=NULL)` and moves the account to `offered`; that row **is**
the reservation, and `source='manual' AND verdict IS NULL AND state NOT IN (settled, aborted,
needs_attention)` is the whole query behind it. It keeps a run's pre-flight and a second tab off
the number, it makes starting idempotent, and on record it is **reused** rather than joined by a
second offer — one hand-sale is one row. `release_abandoned_sales` closes one older than an hour,
because closing the browser tab makes a reservation by accident: `aborted`, or — once a login
code was read for it — `needs_attention` with `error_code = manual_sale.closed_after_code` and
the account `held` (**D98**, amended). One that ends in *Dead*, *Banned*, *Frozen* or *Deleted* after a
code is `aborted`, and is opened again in the same way when its number would otherwise come back into
stock by itself (`manual_sales.ask_again`). Start-up recovery leaves a reservation alone.

`sign_out_required` means *a sign-out is owed on this offer*, not *this buyer demands one*: the
automated path writes `interpreter.sign_out_required or requires_sign_out` and the manual path
now writes `sign_out or buyer.requires_sign_out`. The *"Handed over, but still signed in"* alert
keys on it, so an optional sign-out the operator asked for and that then failed is watched too.

`handover_ack_at` is when the buyer acknowledged **this** number back to us. It is what
lets a sign-out happen without a `sold` verdict (**D29**), and it is deliberately a fact
rather than a classification: no marker sets it, and the phone in the buyer’s message must
match the offer’s. The classifier applies the same rule — a reply naming a different
account classifies as `unknown` and changes nothing.

`otp_attempts` / `otp_received` are written by the dialogue interpreter. They were declared
in P1, read by `reporting.otp_success`, and written by nothing until 2026-08-26, so the
per-country OTP success rate (**R3**) reported an empty list forever.

`(account_id, buyer_id)` makes **B6** a query rather than a JSON scan. Uniqueness is not a
constraint, because deliberate re-offers are legitimate; the rule lives in
`domain/sellability.py` where it is tested.

### 3.13 `transcripts`

*Rules: B9, B16*

`id` · `offer_id` (FK, unique) · `messages` (JSON: direction, peer id, text, at) ·
`raw_reply` · `captured_at`. Separate table so `offers` stays narrow, and so the review queue
can page through text without dragging accounting columns along. Also the classifier's corpus.

### 3.14 `sales`

*Append-only money · rules: B12, B17, B19*

`id` · `offer_id` (FK unique) · `buyer_id` · `account_phone` (**denormalised snapshot** —
survives account purge) · `account_country_iso` · `price_cents` NOT NULL · `currency` ·
`price_source` · `raw_price_line` · `quoted_price_cents` · `sold_at` ·
`verification_deadline_at` · `verified_at` · `rejected_at` · `blocked_at` · `source`
(`app`/`legacy_ledger`) · `created_at`.

`blocked_at` (nullable) is set from reconciliation when the buyer refuses to verify while our
session is still live — TG GET's *"you have an active session … Please wait 24 hours"*. Such a
sale is pending on **our** sign-out rather than on the buyer's clock; the Sales page reads it to
say *"blocked — sign out"* instead of counting down. Cleared when the sale verifies. The
buyer's stated wait (`verified after 3600 seconds`, `wait 24 hours`) is written to
`verification_deadline_at` at the same time, so the window is the one the buyer named, not the
buyer's default.

The repository exposes no `UPDATE` except setting `verified_at` / `rejected_at` / `blocked_at`
and the reconciliation of the buyer's stated deadline.

### 3.15 `sale_adjustments`

*Rules: B19*

`id` · `sale_id` · `delta_cents` · `reason` · `created_by` · `created_at`. Revenue is
`SUM(price_cents) + SUM(delta_cents)`, and history stays truthful.

### 3.16 `account_events`

`id` · `account_id` · `at` · `kind` (`imported`/`verified`/`held`/`released`/`offered`/`sold`/
`signed_out`/`quarantined`/`resolved`/`purged`) · `from_state` · `to_state` · `actor` ·
`detail` (JSON). Append-only. Answers "why is this account in this state" a month later, and
is what makes inventory decay measurable (**M9**, **N6**).

### 3.17 `country_capacity`

*Rules: B11, B27*

`buyer_id` · `country_iso` (PK together) · `last_full_at` · `reopen_after_at` · `note` ·
`closed_by` · `closed_at` · `closed_note`. Turns "the bot said this country is full" into a
fact with an expiry, so the matrix stops offering into a wall and the knowledge outlives the
run.

**Two facts, two sets of columns.** `last_full_at` / `reopen_after_at` / `note` are the
**buyer's** published *Full*, written by the price sync and by a run that was told the country
is full; `closed_by` / `closed_at` / `closed_note` are the **operator's** close on the Prices
page (§242). Either may stand alone and both may stand at once, so neither write can destroy
the other — which is what happened while the close borrowed the buyer's three: *Don't offer*
made a self-healing 24h Full permanent, and *Offer again* deleted a Full the buyer's list still
published. A row exists while at least one side of it does; `last_full_at IS NULL` is a row
that exists only for a close.

### 3.18 `tasks`

The durable queue — see [`ARCHITECTURE.md §4`](ARCHITECTURE.md#4-the-worker) for the columns
and the lease model. Indexes: `(state, next_run_at)` · `lease_until` · `idempotency_key`
unique.

**`started_at` / `finished_at`** are the last try's own times (review W6, migration
`e6a2c9f17b34`). `created_at` is when it was queued and `updated_at` moves with every
heartbeat, so before these *how long did it wait* and *how long did it take* had no answer.
`worker.claim_one` writes the start and clears the end; the end is written whenever the row
stops being `leased` (a listener on `Task.state`, so no path can forget it). Both are `NULL`
for a task never claimed, the end is `NULL` while it runs, and `NULL` for a try lost with the
app — nobody knows when that one stopped. `GET /state` → `work.timing` reads them.

**Finished tasks are removed after fourteen days** (review W5, `worker.prune_finished_tasks`,
run by the daily `purge_sessions` job). Kept whatever their age: `pending` and `leased`; a
`dead` task nobody has acknowledged; the newest task of each kind and the newest `done` one.
No other table here is pruned except `sync_runs` and `idempotency_keys` — the audit trail, the
buyers' messages and posts, the account events and the price history are the record.

**`acknowledged_at`** is the operator accepting that a `dead` task will not succeed. `dead` is
terminal, so the notice *"background work gave up"* counted the row for ever and the only exit
the app offered was **retry** — no exit at all for work that fails the same way every time.
Setting it changes nothing else: the state stays `dead`, the error and the attempt count stay
readable, and `notifications.collect` simply stops counting the row. Retry clears it, because
a task queued again is not one anybody has accepted the failure of.

### 3.19 `audit_events`

*Rules: I8*

`id` · `at` · `actor` · `action` · `entity_type` · `entity_id` · `run_id` · `before` (JSON,
redacted) · `after` (JSON, redacted) · `note`. Written in the same transaction as the change,
so it cannot drift from reality.

### 3.20 `settings`

`key` · `value` (JSON) · `updated_at` · `updated_by`. Operator-tunable preferences —
**34** UI-overridable definitions in `app/server/services/app_settings.py:DEFINITIONS` under the `config.` prefix (including safety, selling, prices, lanes, sign-in, retention, backup schedule, hub switches, and AI toggles) — plus the rows the system writes for
itself: `vault.key` (the **wrapped vault key**, `updated_by = operator`, with each person's copy
of it under `people`, **D112**), `center_device` (this PC's random reference at the gateway,
**D115**), `twofa` (the sealed TOTP secret of an installation from before people — read by
nothing since D115), `settlement.token_secret` (minted on first use), the reconciliation
watermark per buyer, and the scheduler's `job.last_run.*` stamps.

**No plaintext secrets** — the two that live here are sealed with the passphrase-derived key,
same as the vault. **One safety-critical default now does live here**, and it is deliberate:
`config.safe_mode` is what `services/safety.active()` reads, so the guard is a switch on a
page rather than a file edit and a restart (**D48**, §106). It is written through an
allow-list, it is flagged `danger_off`, and every change is audited in the same transaction —
which is how *who turned the guard off, and when* became answerable. What is still true of
**C1** — a run's dry/live nature and its account set come from the request and
the token, never from a settings row. But `vault.key` makes the file more than a cache:
**delete `app.db` and every `credential.enc` in the vault loses the key the app reads it
with.** The backups no longer go with it: since 2026-11-12 the same wrapped key is written
beside each backup set as `key-<stamp>.json` (**D100**), and a restore opens them from that
file. The row's value is `{kdf, salt, nonce, ciphertext}` — the key wrapped under the
passphrase and this machine's keyring pepper — plus `recovery`, the same key wrapped under
the passphrase alone; a key minted before §186 has no `recovery` until the vault is next
opened, when it is added. A wipe empties tables; it never deletes the file (OPERATIONS §5).

### 3.21 `conversation_scans`

One conversation-classification pass over one account **or one connected seller** — a workflow
deliberately separate from import, so an import never fails because a scan fails. `id` ·
`account_id` (FK, CASCADE, **nullable**) · `seller_account_id` (FK, CASCADE, **nullable**) ·
`status` (`pending · running · completed · failed · cancelled`, CHECK) · `total_conversations` ·
`person_count` · `bot_count` · `group_count` · `supergroup_count` · `channel_count` ·
`unknown_count` · `started_at` · `finished_at` · `error` · `created_at` · `updated_at`.
Indexes: `(account_id, started_at)`, `(seller_account_id, started_at)`.

**Exactly one owner.** `CHECK ((account_id IS NOT NULL) + (seller_account_id IS NOT NULL) = 1)`.
The seller reuses the whole classification pipeline — idempotent storage, soft-cancel, CSV
export and its tests — rather than a parallel `seller_conversations` table, which would be the
duplicate system the rules forbid (**Rule 5**). The cost of the polymorphic owner is one CHECK.

### 3.22 `account_conversations`

Optional per-conversation metadata kept when a scan is asked to store details. **No message
bodies or content — ever.** `id` · `account_id` (FK, CASCADE, **nullable**) ·
`seller_account_id` (FK, CASCADE, **nullable**) · `scan_id` (FK, CASCADE) ·
`external_conversation_id` (nullable 64-bit peer id) · `conversation_type`
(`person · bot · group · supergroup · channel · unknown`, CHECK) · `title` · `username` ·
`is_archived` · `is_pinned` · `last_activity_at` · `member_count` (nullable; groups and
channels) · `unread_count` (nullable; at scan time) · `details` (nullable JSON — the rest of
the same read: names, standing flags, shape, presence and the dialog's own state, keyed like
the port's `DialogDetails` plus `verified`; still never content) · `created_at` · `updated_at`.
Index: `(seller_account_id, conversation_type)`. Same one-owner CHECK as `conversation_scans`.
The two counts arrived in `7b2e4c9f1a35`: Telethon reports both on every dialog, and the
scan had been reading them and throwing them away. `details` followed in `e2f7a9c14d58`, for
the same reason and for the export.

**The table holds the latest scan's rows only** (2026-08-31). Every scan used to stack its
rows on the last scan's, and a listing that named no scan returned the stack: four scans of
97 chats read as 388 conversations on the screen and 200 in the CSV. A scan that stores
details now replaces every row of its owner, and a listing with no `scan_id` answers from the
newest scan that left rows — so a database from before still reads right until its next rescan
clears the rest. The `conversation_scans` rows themselves stay: the counts are the history.

### 3.23 `sync_runs`

*Every background pass, made observable — the brief's §10/§11*

`id` · `kind` (`seller_health` \| `price_sync` \| `seller_conversations` — a plain string, not
a CHECK, because this is an observability log whose vocabulary will grow) · `target_type`
(`seller` \| `account` \| `buyer` \| `all`) · `target_id` (the phone, id or key; null for an
all-targets pass) · `status` (`running · completed · failed`, CHECK) · `started_at` ·
`finished_at` · `duration_ms` · `discovered` · `processed` · `updated` · `skipped` · `failed` ·
`error` · `next_run_at` · `task_id`. Index: `(target_type, target_id, started_at)`.

This is what makes a scheduled pass retryable and auditable from a screen instead of from the
log — the card's *Synced 2 min ago · next in 13 min · Healthy* and the detail page's full run
history with a **Retry** both read from here. Pruned by the existing daily retention job.
`buyer_history` joined the vocabulary on 2026-08-29 (§3.24).

### 3.24 `buyer_messages`

*The buyer record, half one: what a buyer's bot said to a connected account · rules: D39*

`id` · `buyer_id` (FK, CASCADE) · `seller_account_id` (FK `seller_accounts`, CASCADE) ·
`peer_id` · `message_id` · `sent_at` · `outgoing` · `text` · `event_kind` · `event_phone` ·
`price_cents` · `created_at`. **Unique** `(seller_account_id, peer_id, message_id)` — Telegram's
own id inside the chat is the natural key, so a re-read stores nothing twice. Indexes:
`(buyer_id, sent_at)`, `sent_at`, and `event_phone` where there is one (`d1a6f3c8b047`,
2026-12-23): *which buyer has this number?* is asked before every dial (**D140**, **D263**).

Filled by the `seller_history_sync` task — queued by the first sync, on demand from the card,
and by the **5-minute** (`buyer_history_seconds=300`, D63) `sync_buyer_history` job — which reads the last ninety days
(`TGSELL_BUYER_HISTORY_DAYS`) the first time and only what is new after, **only along an
observed route** (the account's scan saw the bot; the same rule the books follow, **D36**). A
chat busier than one read (the second account's TG-Lion chat: 3,000 messages in eighteen days)
is paged *back* from the oldest stored message, a hundred at a time, until the window floor —
resumable, because each page lands before the next is asked for.
`event_kind` is what the message was read as at storage time by
`domain/buyer_messages.parse_event` — `sold` · `received` · `rejected` · `frozen` · `blocked` ·
`full` · `secret_required` · `code_requested` · `balance` — so the record can be searched by
meaning. The buyer's newest word about a number decides whether it is held back (**D140**).

### 3.25 `buyer_channel_posts`

*The buyer record, half two: what a buyer's price channel posted · rules: D26, D39*

`id` · `channel_id` (FK `buyer_channels`, CASCADE) · `buyer_id` (FK, CASCADE) ·
`seller_account_id` (FK, `SET NULL` — who happened to read it; a channel is one feed however
many accounts follow it) · `message_id` · `posted_at` · `text` · `quotes` (JSON:
`[{country_iso, dial_code, price_cents, capacity, qty_wanted}]`, parsed once at storage time)
· `quote_count` · `created_at`. **Unique** `(channel_id, message_id)`. Index: `posted_at`.

Written by the same history task and by every channel pass of the price sync (the minute poll
leaves the posts it read behind as the record), so it keeps growing between top-ups. The prices
a post carries also land in `buyer_price_history` under the post's **own** date with
`source = channel_post` — the price table flattens a channel to one price per country stamped
when it was *read* (**D26**); this is the line behind it.

### 3.26 `users`

*Rules: D55*

One person with a sign-in — never a Telegram account, which is `seller_accounts`. `id` ·
`username` · `username_key` (lower-cased, **UNIQUE**; a soft-deleted row's key is suffixed
`#<id>` so the name is free again) · `email` · `email_key` (same) · `phone` (E.164 with the
`+`, or empty) · `full_name` · `team` (a label — *night shift* — and nothing more: no
permission, no scope, **D60**; it replaced the `teams` / `team_members` tables on 2026-09-05)
· `password_hash` (**argon2id**, `services/passwords`) · `role`
(`owner · admin · member`, CHECK) · `extra_permissions` (JSON list of grantable keys from
`services/permissions.PERMISSIONS`) · `active` · `must_change_password` ·
`screen_pin_hash` (argon2id over the five-digit screen-lock PIN, NULL until one is chosen) ·
`screen_pin_set_at` — that PIN gates the *screen*, never the vault (**D80**) · `twofa_enc` (the
sealed TOTP secret of the app's own second factor, AAD `users:twofa:<id>` — written by nothing
since **D115**) · `center_linked_at` (the first sign-in through the gateway on this PC) ·
`center_contact_at` (the last time the gateway answered for this person: the start of their
seven offline days; local mode never moves it, **D261**) · `center_refresh_enc` (the gateway's refresh token, sealed, AAD
`users:center_refresh:<id>`) · `avatar_at`
(the file lives in `data/avatars/<id>.img`) · `login_count` · `failed_login_count` ·
`first_login_at` · `last_login_at` · `last_login_ip` · `last_failed_at` · `locked_until` (a
brute-force lockout that survives a restart) · `password_changed_at` · `created_by` ·
`created_at` · `updated_at` · `deleted_at` (soft). Indexes: `role`, `active`, `deleted_at`.

**No plaintext, no response.** The hash and the sealed factor never reach a response model;
`TestRedaction` walks the real OpenAPI document. The guards — nobody edits their own
standing, rank is guarded upward, the last owner stays — are in `services/users.py`.

### 3.27 `login_events`

*Rules: I8*

One row per sign-in attempt, whatever came of it — append-only, written in the same
transaction as the attempt, and **committed before a refusal is raised**, because the
request's own transaction rolls back on an error and the record of the failure *is* the
outcome. `id` · `user_id` (FK, SET NULL — NULL for a name that matched nobody) · `identifier`
(what was typed, lower-cased) · `username` · `email` · `at` · `status` (`success · failed ·
locked`, CHECK) · `reason` (`bad_password · unknown_user · inactive · twofa_failed ·
rate_limited · bad_passphrase`, or NULL; `vault_locked` on rows written before **§216** and
never again — a shut vault stopped being a failed sign-in when the key got its own screen) · `ip` · `user_agent` (512 chars) ·
`browser` · `os` · `device` (`desktop · mobile · tablet · bot`, from
`domain/user_agents.py`) · `session_id` (the opaque id of the session it opened — never the
token) · `logout_at` · `logout_reason` (`logout · expired · revoked · vault_locked ·
password_changed`). Indexes: `user_id`, `at`, `status`, `session_id`, `(user_id, at)`,
`(status, at)`. Pruned daily past `login_history_days`; the counters on `users` are kept.

**Never the password**, in any column, in any form.

### 3.28 `api_keys`

*Rules: I8 · **D75***

A credential for a **program** rather than a person — the door another project on this machine
comes in through. `id` · `name` (what it is for, and the actor in `audit_events` as
`key:<name>`) · `prefix` (UNIQUE, indexed — the public half, and what a check looks up so
exactly one hash is ever compared) · `secret_hash` · `scopes` (JSON list of keys from
`services/permissions.PERMISSIONS`; `[]` is read-only) · `created_by` · `created_at` ·
`expires_at` (NULL never expires) · `revoked_at` (indexed) · `last_used_at` · `last_used_ip` ·
`calls`.

**The secret is not here.** `secret_hash` is SHA-256 of a 32-byte `token_urlsafe` — not
argon2, which is the right hash everywhere else in this app and the wrong one here. Argon2
stretches *low-entropy human passwords*, at 64 MiB a verify; this secret has 256 bits, so there
is no dictionary to run and stretching buys nothing, while 64 MiB per request would make a
client polling a price feed a memory problem.

**Revoked first, deleted only once off (D211).** Every audit row the key ever wrote names it,
so revoking gives the row a date and keeps it; deleting it for good is refused while the key is
live. `calls` is what makes revoking possible at all: nobody turns off a credential they
cannot tell is unused.

### 3.29 `account_archives` · 3.30 `archive_files`

The permanent record of an account, written when its sale is confirmed and kept after the
vault copy is cleaned up (SESSION §282, `docs/ARCHIVE_CLEANUP_SYSTEM.md`; the retention job
that deletes nothing the archive has not preserved is bugs.md §14). One row per phone, ever.

| Table | Columns, in short |
|---|---|
| `account_archives` | `id`, `phone` (unique, indexed), `telegram_user_id`, `country_iso`, `dial_code`, `country_source`, `first_name`, `last_name`, `username`, `reg_provider`, `reg_outcome`, `register_time`, `device_fingerprint` (JSON), `sidecar_metadata` (JSON, **no secret in it**), `cost_cents`, `currency`, `import_id`, `import_source_path`, `imported_at`, `import_history` (JSON), `lifecycle_history` (JSON), `diagnostics` (JSON), `sale_id`, `buyer_id`, `buyer_name`, `price_cents`, `quoted_price_cents`, `price_source`, `raw_price_line`, `sold_at`, `payment_verified_at`, `sale_adjustments_cents`, `net_proceeds_cents`, `offers_summary` (JSON), `cleanup_status` (`archived` → cleaned), `folder_cleaned_at`, `cleanup_job_id`, `created_at`, `updated_at` |
| `archive_files` | `id`, `archive_id` → `account_archives`, `phone`, `filename`, `file_size_bytes`, `sha256_checksum` (indexed), `is_encrypted`, `encrypted_payload` (the sealed bytes of the `.session` and sidecar), `archived_at` |

Read by `GET /archive/{phone}`; `POST /archive/{phone}/restore` rebuilds the folder on disk from
`archive_files` (`settings.manage`).

### 3.31 `cleanup_jobs` · 3.32 `cleanup_logs`

One row per run of the sold-account cleanup — the `cleanup_sold_accounts` job (every **7 days**, `jobs.py:139`) or
`POST /cleanup/run` — and one `cleanup_logs` row per account it looked at, with the decision and
the reason, so a deletion can always be traced to the archive row that made it safe.

| Table | Columns, in short |
|---|---|
| `cleanup_jobs` | `id`, `job_type` (`scheduled_7day` · manual), `dry_run`, `started_at`, `finished_at`, `accounts_scanned`, `accounts_eligible`, `accounts_cleaned`, `accounts_skipped`, `accounts_failed`, `reclaimed_bytes`, `error_summary` |
| `cleanup_logs` | `id`, `job_id` → `cleanup_jobs`, `phone`, `decision` (indexed), `reason`, `sale_id`, `sold_at`, `payment_verified_at`, `archive_verified`, `files_removed` (JSON), `created_at` |

### 3.33 `twofa_recovery_batches`

A guarded batch of seven-day password resets (PR #43, 2026-11-01): the operator previews the
accounts, the preview expires, and a confirmation turns it into one task per account. The row
carries account ids, masked phones, reasons and task ids — **never a password, a session file or
any authentication material.** `id` (32-char), `created_by`, `state` (`preview` → confirmed),
`created_at`, `expires_at`, `confirmed_at`; indexed on (`state`, `created_at`).

### 3.34 `idempotency_keys`

A request a caller named with `Idempotency-Key`, for a day (**D107**, migration
`a8c4e1f39d52`). `scope` (whose name: `key-<prefix>` or `user:<name>`) · `key` — unique
together · `method` · `path` · `fingerprint` (sha-256 of method, path, query and body) ·
`state` · `boot` · `status_code` · `content_type` · `response` · `created_at` · `finished_at`.

`state` is `started` when the name is reserved — in a transaction of its own, before the route
runs — and `done` when the request's **own** transaction commits (`api.deps.request_transaction` writes
it there). So a row still `started` whose `boot` is not this process's never committed
anything, and a `done` row did. The answer is written afterwards and may be missing if the
app stopped in between; the change is then still not made twice. Rows a day old are removed
by the daily clean-up (`purge_sessions`).

### 3.35 `approvals`

What a program asked for that a person has to say yes to (**D109**, migration
`b9d5f2a40e63`). `action` (`run.live`) · `requested_by` (`key:<name>`) · `summary` ·
`payload` (the buyer, and exactly the phones that could be offered when it was asked) ·
`set_hash` (their fingerprint — the run an approval queues is bound to it) · `state`
(`pending` · `approved` · `refused` · `failed` · `expired`) · `decided_by` · `decided_at` ·
`result` (`{task_id}` once approved) · `note` · `created_at` · `expires_at` (thirty minutes
on). Kept: it is the record of who asked for a live run and who said yes.

## 4. The three queries that matter

**Buyer × country matrix with prices** — one aggregate, no N+1:

```sql
SELECT a.country_iso,
       b.id                        AS buyer_id,
       COUNT(*)                    AS offerable,
       p.price_cents,
       COUNT(*) * p.price_cents    AS expected_cents
FROM accounts a
CROSS JOIN buyers b ON b.active = 1
LEFT JOIN offers o
       ON o.account_id = a.id AND o.buyer_id = b.id AND o.verdict <> 'country_full'
LEFT JOIN buyer_country_prices p
       ON p.buyer_id = b.id AND p.country_iso = a.country_iso
      AND p.delisted_at IS NULL AND p.observed_at > :fresh_since
LEFT JOIN country_capacity cc
       ON cc.buyer_id = b.id AND cc.country_iso = a.country_iso
      AND (cc.closed_by IS NOT NULL
           OR (cc.last_full_at IS NOT NULL
               AND (cc.reopen_after_at IS NULL OR cc.reopen_after_at > :now)))
WHERE a.availability = 'sellable'
  AND a.deleted_at IS NULL
  AND o.id IS NULL                    -- one number, one offer          (B6)
  AND cc.buyer_id IS NULL             -- not full, and not closed by you (B11, §242)
GROUP BY a.country_iso, b.id;
```

**Best buyer per country** is that result ranked by `price_cents DESC, b.sold_rate DESC` —
the highest advertised price is worthless if that buyer refuses half of what it is sent.

**Revenue, without touching a single string:**

```sql
SELECT b.key,
       COUNT(*)                          AS sales,
       SUM(s.price_cents)                AS gross_cents,
       SUM(s.quoted_price_cents)         AS promised_cents,
       COALESCE(SUM(adj.delta_cents), 0) AS adjustments_cents
FROM sales s
JOIN buyers b ON b.id = s.buyer_id
LEFT JOIN sale_adjustments adj ON adj.sale_id = s.id
WHERE s.sold_at BETWEEN :from AND :to
GROUP BY b.key;
```

Compare with the predecessor, where the same answer needed a regex over `Price ( x.xx )` for
20 of 62 sales (**F4**) — and could not compare promised against paid at all.

## 5. Migrations and transactions (Server: 94 revisions, 48 tables · Hub: 14 revisions, 16 tables)

- **Server SQLite (`app/server/`):** **48 tables** in `app/server/infra/models.py`, **94 Alembic revisions** (`schema.ensure_schema()` upgrades to head on startup). **Current head (2026-12-23): `e7b2c4a9d615` (`e7b2c4a9d615_a_large_inventory_is_read_by_an_index.py`)**, four indexes and nothing else, as the one before it was one index. Recent additions after `b9d5f2a40e63` (revision 79):
  - `a7c3e9d15b48`: `kept_sign_ins` (*Keep me signed in* / Welcome back PIN sessions, **D208**)
  - `b2d8e4f6a1c3`: `ai_messages` & `ai_usage` (AI Assistant threads & cost tracking, **D221**)
  - `c4e1f7a2b9d3`: `hub_leases` & `hub_outbox` (*Work from the hub* desktop state, **D229**)
  - `d5f2a8b3c1e7`: `hub_anchors` (center's kept chain anchors, **D231**)
  - `e6a3b9c2d4f1`: `api_keys.client_tenant_id` (partner API key bound to a hub client tenant, **D234**)
  - `f7b4c0d3e5a2`: `hub_uploads` & `hub_uploaded_accounts` (*Send imports to the hub* tracking, **D235**)
  - `a8c4e9f1b2d3`: `hub_offer_marks` cache & `offers.hub_reported_at` (cross-computer duplicate prevention, **2026-11-29**)
  - `b6d1e8f3a9c2`: the website's own account id on a person (**D254**)
  - `c9e4a7b2d5f1`: BOT - STAR is sent the login code (**D256**)
  - `d1a6f3c8b047`: `ix_buyer_messages_event_phone`, the messages that name a number, by that number (**D263**)
  - `e7b2c4a9d615`: `ix_tasks_kind_state_next_run` (a claim's first due tasks of one kind, in its order), `ix_tasks_account_kind` (an account's newest proof of sign-in, for the health scan), `ix_accounts_imported_at` and `ix_accounts_availability_imported` (a page of Inventory, newest first, for all and for one availability). For a stock of tens of thousands (**D264**): additions only, no row changes
- **Hub PostgreSQL 18 (`app/hub/`):** **16 RLS-protected tables** (`app/hub/models.py`) across **14 Alembic revisions (`h001`–`h014`)**, applied by `app.hub.provision` with grants enforced from `app/hub/grants.py`: `tenants`, `proof_ids`, `installations`, `event_receipts`, `device_cursors`, `event_chain_head`, `events`, `revocations`, `intake_batches`, `intake_files`, `accounts`, `leases`, `alerts`, `hub_flags`, `chain_anchors`, and `offer_marks` (`h014`, 2026-11-29).
- Historical server baseline (`b9d5f2a40e63`, revision 79, 2026-11-12): after `e1f6a9c3b7d2` (*the buyers' books name their account*, 2026-11-09): `a7d3e9c1f5b2` (a withdrawn task is not a dead one), `c3e7a1f45b92` (`price_feed_health`), `d5f1b8e42a70` (`accounts.flood_until`, **D103**), `e6a2c9f17b34` (`tasks.started_at`, `tasks.finished_at`), `f7b3d0a28c45` (`ix_accounts_updated_at`, and the partial `ix_buyer_messages_to_apply`), `a8c4e1f39d52` (`idempotency_keys`), `b9d5f2a40e63` (`approvals`).
  `tests/test_the_models_and_the_migrations_agree.py` runs Alembic's comparison so models and migrations stay aligned.
  2026-11-18 (`money-2`): after `c1d5e8a2f0b7`, `d4e7a1c90b35` (TG GET's *capacity for this country is full* is `country_full`) and `e8b2c6f41d07` (`offers.listed_price_cents`, **D141**).
  The chain to 2026-09-06 (head `f3a8b2c9d4e1`, 46 revisions): The chain since 2026-08-31: `f4b9c2e7a1d8` (`accounts.disposition`) →
  `a3e8d1c6f204` (`sales.blocked_at`) → `b6c4f9e207a1` (`offers.stage` / `stage_at`) →
  `c7d1e93a5b28` (**scrub the login codes that were stored in `tasks.result`**) →
  `d4a7f1b60e29` (`accounts.other_sessions`) → `a7f3c81e40d2` (BOT - STAR becomes a working
  buyer) → `b2e6d90a5c31` → `c4d8b1e73f20` → `d6a2f04b8e15` → `e8c3a51d97f4` →
  `f1a5b3c07e64` (a reconstructed sale learns whose account earned it) → `b3f7d2a19c84`
  (`proxies.retired_at`) → `c9e4b1f83d70` (`tasks.acknowledged_at`) → `d1c8b47e6a92` (TG GET's
  `/start` becomes `once_per_run`) → `e4b7a2c19f36` (an offer learns whose account sent it) → `a2c5e81b4d90` (one row per
  unreadable price shape, not one per shape per poll) → `c6a4d9b21e08`
  (`seller_accounts.is_default` — the account the app speaks through when nothing else names one)
  → `d3f81a6c05b7` (`buyer_messages.reconciled_at` — a mark on the message, replacing a cursor
  that had been left pointing past the end of the table) → `e7b2d4a91c63` (`buyers.short_name`)
  → `f2a9c4d7e1b3` (**people**: `users`, `teams`, `team_members`, `login_events` — additive, and an
  installation that never creates a user behaves exactly as before, **D55**) → `a1d7e5c92b40`
  (`accounts.other_sessions_detail` / `session_created_at` / `waiting_until`, `offers.sessions_ended`
  — the account is ours alone before it is handed over, **D57**) → `b2e8f6d13c57`
  (`accounts.waiting_kind` — a Waiting fate knows what it waits for, **D59**) → `c3f9a7e25d18`
  (`users.team`; the `teams` and `team_members` tables go — a team is a label, **D60**) →
  `e9c4d7f21a58` (no schema change: TG GET's spam marker, the buyer record re-read with today's
  parser, and superseded settlement attempts aborted — a refusal after the hand-over is read,
  **D62**) → `f3a8b2c9d4e1` (an attempt the previous revision had superseded by nothing is
  reopened — its `EXISTS` ran over an aggregate; the operator's app had already applied it) →
  … → `d2f8b6c41e93` → `a1d4f7b28c65` (`accounts.scrubbed_at` — an account can be cleared back to
  what a fresh signup looks like, **D68**; `account_events.kind` gains `scrubbed` and needs no
  schema change, being a plain VARCHAR with no CHECK).
- **One of those cannot be reversed, and says so.** `c7d1e93a5b28` nulls `tasks.result` for every
  historical `read_login_code` row; its `downgrade` is a deliberate no-op, because a migration
  cannot un-forget a secret. The task rows stay, so *that* a code was read on some date survives.
- Any migration that changes data ships with a reversible path or an explicit refusal, and is
  exercised against a **copy of the real database** first. This data cannot be regenerated.
- **One use case, one transaction** — except settlement, which is deliberately split because
  the archive copy and `log_out()` are filesystem and network effects that cannot sit inside a
  database transaction. They are ordered and journaled instead
  ([`WORKFLOWS.md §6`](WORKFLOWS.md#6-the-one-way-door)).
- Backups use `VACUUM INTO` (consistent, no torn copy), **hourly** since §226
  (`backup_interval_seconds`, 3600), encrypted. The plain copy is made under
  `data/backup-scratch` and overwritten whole before it is removed; the encrypted file is
  written as `.part`, read back, decrypted, and renamed last (**D100**). A set is the
  database, the vault archive and `key-<stamp>.json`, the wrapped vault key that opens both
  with no database. **There is no weekly tier**: `backup_keep` (default 72 — three days at the
  hourly cadence; settable from Site Settings) keeps the newest N **sets**, each whole, and
  prunes the rest. The job itself can be switched off from the same page
  (`backup_daily_enabled` keeps its historical name) — one of **four** jobs in `jobs.SWITCHES`
  (alongside `twofa_sweep`, `unreachable_sweep`, and `delivery_sweep`).
