# NewOne Receiver — the mini app, observed

**This is the observation [Q13] asks for and D20 waits on.** Read on **2026-09-09** from the
operator's own browser: Telegram Web → `@Virtual_Nuumberr_bot` → *Open App 2.0*, the app's
published bundle read from its own origin, and then **the live API called with the operator's
own session** — read-only.

**It cost no stock and no sale.** `docs/OPERATIONS.md §8` prescribes a HAR of one real sale.
That is still the way to learn what a *completed sale* returns. Everything else — the backend,
the whole endpoint list, the auth exchange, the order book, the money, the refusal words — was
readable without handing an account to anybody.

**Nothing secret is written here.** No `initData`, no token, no phone number. Balances and
counts are the operator's own figures, kept because they are the reconciliation baseline.

---

## 1. Where it lives

| | |
|---|---|
| Front end | `https://newonereceiver.netlify.app/` — a Vite SPA, one bundle, `<title>receiver-v2` |
| **Backend** | **`https://numbernewone.com/api/v2`** — the only non-Telegram host in the bundle |
| Bundle read | `assets/index-B8GvD4iT.js`. **Re-read this file if that name changes** |

### Auth — confirmed live, HTTP 200

```
POST /api/v2/auth/twa/authenticate
     {"init_data": "<the Telegram initData blob, verbatim>"}
  ->  {access_token, refresh_token, token_type, expires_in, refresh_expires_in}
```

Then `Authorization: <token_type> <access_token>` on every call. **`expires_in` is 300 — the
access token lives five minutes**, measured on the first live pass. A token went stale inside
the reading session, and re-authenticating with the *same* `initData` was refused too, because
the blob itself ages out. **An adapter must mint a fresh `initData` per run through Telethon's
`requestWebView`** and authenticate from there rather than caching either. That closes the
question `scripts/read_miniapp_capture.py` raised in its own notes.

> **Proved end to end on 2026-09-09, 20:57.** `requestWebView` through the operator's own
> connected account → `/auth/twa/authenticate` → `/membership` → `/orders`, from the app's own
> price pass. **Unknown 4 below is closed:** the blob Telethon mints is accepted exactly like
> the browser's.

**Errors have one envelope**, and `error_code` is what a classifier matches on:

```json
{"error_code": "invalid_access_token", "message": "Access token is invalid or expired...", "data": {}}
```

## 2. The whole API — 33 endpoints

Read off the bundle's own call table, so this is the complete list, not a sample.

### The sale
```
POST   /telegram/send-code               the number  (Content-Type: application/json)
GET    /telegram/{id}                    poll one submission
POST   /telegram/{id}/resend-code
POST   /telegram/{id}/sign-in            the login code
POST   /telegram/{id}/check-password     the 2FA password
POST   /telegram/{id}/send-email-code    accounts that log in by email
POST   /telegram/{id}/auto-email
POST   /telegram/{id}/verify-email
```

The reply to `send-code` carries **`awaiting`** (what the server wants next), **`code_type`**,
**`code_length`** and **`session_expires_in`**; the app routes on those, so a run can too. The
sale is keyed by a **`session_uuid`**, which the app keeps in `localStorage` under `sell-session`
beside `telegram_user_id`. A cached 2FA password is deliberately **not** persisted.

**Code delivery is named:** `sms` · `call` · `flash_call` · `missed_call` · `app` · `fragment`,
with resend offered `via_sms`, `via_call`, `via_fragment`, each with its own cooldown.

### The stock and the money
```
GET    /accounts/            GET /accounts/{id}      DELETE /accounts/rejected
GET    /orders               GET /orders/{id}        PATCH /orders/{id}
GET    /dashboard            GET /me                 GET /membership
GET    /currencies           POST /quotes            POST /transactions
GET    /withdrawals          POST /withdrawals       GET/PATCH /withdrawals/{id}
POST   /withdrawals/{id}/retry                       GET /withdrawals/{id}/accounts
GET    /referral-link        DELETE /referral-link   GET /referral-link/overview
GET    /meta/time
```

**Paging is a cursor**, and the parameter is **`cursor`** — not `page`, which is accepted and
silently returns page one for ever. The envelope is
`{results, total, current_page, current_page_backwards, previous_page, next_page}`, 50 a page.

### Live status
```
POST   /events/ticket        GET /events/changes?ticket=...
```
A ticket, then a stream. **This is where a sale's outcome arrives.** Its frame shape is the one
thing still unread — the token aged out before a frame arrived.

## 3. `GET /orders` — 195 orders over 194 countries

**This is the price list, the capacity and the eligibility rules in one call**, and it replaces
a channel that gave 44 countries and no capacity at all. One row, verbatim in shape:

```json
{ "uuid": "...", "name": "afghanistan", "country_name": "Afghanistan",
  "country_code": "AF", "phone_code": "+93", "require_phone_prefix": "+93",
  "price": 0.4, "points": 0.5, "capacity": 16667,
  "require_not_limited": true, "require_not_used": true, "require_not_old": true,
  "high_freeze_risk": false, "verification_delay_seconds": 86400, "pinned": false }
```

Read live on 2026-09-09:

| | |
|---|---|
| Orders / countries | **195 / 194** — Barbados carries **two** orders, $0.50 and $0.40, so *one country is not one price*. The price table holds one row per country, so the pass keeps the **better** one: written in arrival order the $0.40 stood, and the matrix would have routed Barbados ten cents under what the buyer was offering |
| Prices | **$0.15 - $10.00** (Falkland Islands $10.00 · Iraq $3.00 · South Korea $2.50 · Switzerland $2.00) |
| Verification delay | **not the flat 24 h we seeded** — `86400`, `60000` and `120000` all occur |
| Freeze risk | exactly one country flagged: **UA**. This is **[Q15]**'s *"Risk control active"*, readable at last |
| Requirements | every row is `not_limited · not_old · not_used` = true today |
| Prefix | **BM, DO, KZ, VG** require a *narrower* prefix than the country's dial code (`KZ -> +77`) |

## 4. What the sell screen says, in the buyer's own words

> **We don't accept these accounts:** used or previously sold · not recently created ·
> restricted or reported · frozen · being restored · with contact limits or synced contacts
>
> **"Rejected accounts are deleted right away and can't be returned."**

Those first, second and sixth lines *are* `require_not_used`, `require_not_old` and
`require_not_limited`. And the last line is why pre-flight matters more here than with the chat
buyers: **a refusal by this buyer destroys the account.** It is not a free "no".

## 5. `/me` and `/dashboard` — pre-flight and the books

`GET /me` carries a **`permissions`** block — `add_account`, `register_account`,
`request_payment`, `invite_user`, `use_private_config` — so *may we sell at all* is one read,
not a guess. Its **`limits`** block answers **[Q2]** for this buyer: `min_payment_amount`,
`max_payment_amount`, `payment_fee_percentage`, `payment_delay_minutes`,
`email_cooldown_hours`, `active_payment_methods` (`usdt` among two).

`GET /dashboard` is the reconciliation input **D24** wants, in one call:

```
accounts   total 12 · accepted 11 · rejected 1 · pending 0 · acceptance_rate 91.67
           submitted today 0 · this week 0 · this month 1
orders     open 364 · remaining capacity 6,162,309 · average_approve_delay_seconds 86400
payments   available 0 · pending 0 · income today/week/month 0 · all time 11 · withdrawn 11
```

`average_approve_delay_seconds: 86400` **confirms the 24 h seeded from the operator's word** —
now from the buyer's own books. `GET /accounts/` was empty (`results: []`): nothing outstanding.

## 6. The gate

The app opens on **"Join to continue"** until the seller account has joined the required
channels. `GET /membership` is the check — `{channel_id, channel_url, is_member, channels[]}`,
each channel with its own `is_member`. The operator joined the missing one on 2026-09-09 and the
app opened. **An adapter must read `/membership` before it believes it can sell**, because the
buyer can close this door without warning.

## 7. What is still unknown

1. **The event stream frames** — `/events/ticket` -> `/events/changes`: the transport is now
   known (**Server-Sent Events**, `Accept: text/event-stream`, a standard `data:`/`event:`
   stream); the frame *contents* are not. Not needed for the run — the `sign-in` response is
   the "added" signal — only for push-based pending→accepted/rejected transitions.
2. **What a completed sale returns, end to end.** The `sign-in` (or `check-password`) success
   response is the terminal signal — the app's own toast *"Your account has been added"* —
   but its exact field names on the wire are still unobserved. One watched real sale settles
   it (OPERATIONS §8).
3. **The refusal replies as the server sends them.** The `error_code` names are known from the
   bundle (below); their exact envelope on the wire is the one thing a real refusal would add.
4. ~~**Whether `requestWebView`'s `initData` is accepted.**~~ **Closed 2026-09-09**: the app's
   own price pass authenticated with a blob Telethon minted, and read the book.

## 7b. What the 2026-09-23 bundle re-read added

The bundle was fetched again (`index-CWZq3MnK.js`) and its sell flow read end to end. These
facts were previously unknown and are now the protocol the sell runner drives:

- **`POST /telegram/send-code`** takes `{"phone_number": "+…", "submit_type": "login"}` —
  `login` is the *sell an existing account* path; `register` is the app's "create a new
  account" checkbox.
- **Every mutating call** carries a client-generated **`Idempotency-Key`** header (the `auth`,
  `quotes` and `events` routes excepted). The `idempotency_*` family is the buyer enforcing
  **B6**: `idempotency_in_progress` has a `Retry-After`, `idempotency_key_reused` means the
  number was already submitted.
- **`awaiting`** routes the flow: `phone_code` → OTP screen · `password` → 2FA screen ·
  `email` → email screen · `email_code` → email-code screen. **Empty/falsy = done** — the
  account has been added.
- **`sign-in`** takes `{"phone_code": "<code>"}` and may carry `"password"` too; the 2FA
  branch is answered with `session_password_needed` → `POST /telegram/{id}/check-password`.
- **The success popup** *"Your account has been added"* is the bundle string
  `your_account_added`, shown after `sign-in`/`check-password` succeeds.
- **`send-code` returns the quote** — `price`, `verification_delay_seconds`,
  `high_freeze_risk` — the same facts the chat buyers put in their receipts.
- **The refusal vocabulary** (their `error_code`s, stable): `product_rejected` (+
  `product_rejected_reason`), `phone_number_unoccupied`, `phone_number_occupied`,
  `phone_number_invalid`, `phone_number_banned`, `phone_number_flood`,
  `session_password_needed`, `password_hash_invalid`, `password_incorrect`,
  `phone_code_invalid`, `phone_code_expired`, `code_invalid`, `code_payment_required`,
  `send_code_unavailable`, `submit_throttled`, `account_action_not_allowed`, the
  `email_*`/`auto_email_*` family, `session_expired`, `session_not_found`, and the
  `idempotency_*` family.

## 7a. What the first live pass did

```
miniapp.authenticated  expires_in=300
prices.ingested        buyer=newone source=orders
                       195 prices · 155 changed · 0 full · 0 unreadable · 4 delisted
newone: they flag freeze risk on UA — sell those elsewhere
```

**NewOne's price coverage went from 44 countries to 194.** The four delisted are `cr`, `fr`,
`jp` and `ni` — countries the *channel* still carried in old posts and the buyer's live book
does not, which is the delisting sweep working exactly as intended: their app has the final
word over a post from a fortnight ago. A second pass a minute later changed **one** price, so
the pass is idempotent.

## 8. What this changes

**D20 said "automated only after a capture". The capture is done.** What is left is ordinary
work, and it is smaller than the decision assumed: an auth step, six calls, and a classifier
over an `error_code` the buyer already names.

**The `idempotency_*` family is a gift.** The API expects a key per submission and reports
`idempotency_key_reused` and `idempotency_in_progress` — which is **B6**, *one number one offer*,
enforced by the counterparty rather than only by us.

*Read 2026-09-09 from the operator's browser, read-only. No account was submitted.*

## 7c. Re-read live on 2026-09-23 — every read endpoint, field for field

The whole reading half was called again with the operator's own session, **read-only**, to
check this document against the buyer rather than against the day it was written. The bundle
is **still `index-CWZq3MnK.js`**, so §7b's protocol is current. *(It changed on or before
2026-10-04 — see §7d, which re-checked the whole contract against the new build.)*

| | read | |
|---|---|---|
| `POST /auth/twa/authenticate` | 200 | `access_token · refresh_token · token_type · expires_in (300) · refresh_expires_in` |
| `GET /me` | 200 | `joined_at · referrer · level · permissions · limits` |
| `GET /membership` | 200 | `is_member: true` — **both channels joined; the door is open** |
| `GET /dashboard` | 200 | `accounts · payments · orders`, every field the reader parses |
| `GET /orders` | 200 | 50 a page, `next_page` a string cursor, 15 fields a row |

Three things this settled that reading the bundle could not:

- **`permissions.add_account` is real and is `true`.** The sell runner refuses every sale
  when it is false, and the buyer's *own front end never reads that key* — it looks only at
  `register_account` and `invite_user` — so a bundle grep is not evidence either way.
- **`level` is `null` at Level 0** (`points: 73.75, level: null, next_level: "1"`), which is
  a level and not an absence; the adapter reads it as `0`.
- **The error envelope, on two live refusals.** `GET /telegram/<a uuid that cannot exist>` →
  **400** `{"error_code": "session_not_found", "message": …, "data": {"session_uuid": …}}`;
  a bad bearer → **401** `{"error_code": "invalid_access_token", …}`. Both are what
  `_unwrap` routes on, and the 401 is what tells a run to mint fresh `init_data` rather than
  retry.

**`require_phone_prefix` is now enforced** (§274). It rides the quote onto
`buyer_country_prices.required_prefix` and the pre-flight refuses a number that misses it —
the warning in §2 about a number matched on the country alone is no longer only a warning.

**Still uncaptured, and still only a real sale will give it:** the success body of
`sign-in`/`check-password`, and one refusal envelope from the sell flow itself. Nothing here
submitted a number.

## 7d. Re-read live on 2026-10-04 — a new bundle, the same protocol, and three rules we drop

**The bundle changed.** §7b and §7c were read off `index-CWZq3MnK.js`; the live front end is
now **`index-UukAMSna.js`** (1,087,131 bytes, `<title>receiver-v2`, backend still
`https://numbernewone.com/api/v2`). A new build is the one event that can silently invalidate
this whole document, so the adapter's entire contract was checked against it, string by string,
from the operator's browser. **Read-only. No account was submitted and nothing was sold.**

**Everything we depend on is unchanged.** Present in the new bundle: `/auth/twa/authenticate`,
`/telegram/send-code`, `sign-in`, `check-password`, `resend-code`, `/membership`, `/me`,
`/dashboard`, `/orders`, the `Idempotency-Key` header, `submit_type` with `login`, the
`error_code` envelope, the `awaiting` state machine, and every refusal name
`miniapp_selling._VERDICTS` maps — `product_rejected`, `session_password_needed`,
`idempotency_key_reused`, `submit_throttled`, `session_not_found`, `phone_number_invalid`,
`phone_number_banned`, `phone_number_occupied`, `password_hash_invalid`, `code_invalid`,
`phone_code_invalid`, `phone_code_expired`, `email_invalid`, `send_code_unavailable`,
`code_payment_required`, `account_action_not_allowed`, `session_expired`. An unrecognised code
still falls to `Verdict.UNKNOWN`, which parks the offer for a person rather than guessing.

Three names our code reads are **absent from the bundle, and that is expected**:
`invalid_access_token` and `invalid_init_data` are server-side refusals confirmed on live 401
and 400 responses in §7c, and **`permissions.add_account`** is the gate every sale stops on
which, as §7c recorded, *the buyer's own front end never reads*.

### The order requirements — four published, one enforced

`GET /orders` carries four eligibility rules per order. The buyer's own English, lifted from
this bundle:

| field | the buyer's words | ours |
|---|---|---|
| `require_phone_prefix` | *"Only accounts with phone numbers starting with {{prefix}} are accepted for this order."* | **enforced** at pre-flight (**D92**, §274) |
| `require_not_limited` | *"Account must not be restricted or flagged as spam."* | parsed into `Order`, **then dropped** |
| `require_not_old` | *"Account must be newly created."* | parsed into `Order`, **then dropped** |
| `require_not_used` | *"Account must be fresh and unused."* | parsed into `Order`, **then dropped** |

`http_gateway._order_from_row` reads all four. `price_sync._quote_from_order` carries **only**
`required_prefix` onto the price row, so the other three reach no reader, no column and no
check. This is the same fault §274 fixed for the prefix — *"`Order` carried it,
`_quote_from_order` dropped it"* — with the other three left behind, and the cost is the one
D92 was written about, still printed on their sell screen today:

> *"Rejected accounts are deleted right away and can't be returned."*

Their sell screen lists what they refuse in full: frozen accounts, **restricted or reported
accounts**, accounts that aren't recently created, **used or previously sold accounts**,
accounts with contact limits or synced contacts, and accounts being restored.

**Why it is not simply fixed.** The prefix was mechanical — a string compared to a phone
number. These three are claims about an account's *history*, and only one of them is a fact
this installation holds:

* `require_not_used` — *previously sold* is recorded exactly (`accounts.sold_offer_id`), so
  this one is implementable today;
* `require_not_old` — needs an age threshold the buyer never publishes. `session_created_at`
  and `register_time` are here; "newly created" is not a number we have;
* `require_not_limited` — needs to know whether Telegram has spam-restricted the account,
  which nothing here currently asks. It is also the most expensive one to get wrong: the four
  UK numbers TG-Lion refused on 2026-09-24 came back `🔴 Spam … No Add`, and at this buyer
  that same account would have been **deleted** rather than returned.

Left open deliberately rather than guessed: too lax deletes accounts, too strict closes whole
countries. **[Q19]**

*Read 2026-10-04 from the operator's browser, read-only. No account was submitted.*
