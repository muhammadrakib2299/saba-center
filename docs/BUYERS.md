# Buyers and the price engine

The most variable part of the system, and the part that decides both how much money arrives
and whether an account is destroyed.

> **Verified on 2026-08-24** by reading the operator's own Telegram, read-only — every
> wording, price and peer id below came from existing chat history.
>
> **Revised on 2026-08-25 by driving TG-LioN directly**: its command menu was opened, every
> command sent, and every menu button pressed. Three things this document previously stated
> turned out to be wrong, and each of them was costing money or prices — see
> [§2](#2-tg-lion--api--tglionapi_bot--peer-7407502440). Nothing was sent to TG GET or
> NewOne; those sections remain read-only observation.
>
> The captured samples live in [`tests/fixtures/`](../tests/fixtures/transcripts/README.md)
> and are the corpus the classifier and the price parsers are tested against.

---

## 1. The four connected platforms

*Three more are known since 2026-12-26 and none of them has been sold to: §4c.*

| | TG-LioN \| API | TG GET | NewOne Receiver | BOT - STAR |
| --- | --- | --- | --- | --- |
| Handle | `@TGLionAPI_bot` | `@tg_get2_bot` | `@Virtual_Nuumberr_bot` | `@STTAR1_BOT` |
| **Peer id** | **7407502440** | **7727979280** | **6507648134** | **7791593059** |
| Monthly users | 108,859 | 4,856 | 21,158 | 2,629 |
| Transport | bot chat (inline keyboard) **+ mini app** | bot chat (plain) | **mini app** | bot chat |
| Sell entry | **`/sell`** → "Send phone number", every number | **`/start`** first — a *reset*, sent `once_per_run` — then the account | "＋ Sell account" in the app | `/start`, the number, then **the login code it asks for** (§4b); `/sell` is not a command here |
| Price command | `/list` → *Sell* \| *Buy* — **not `/start`** | `/cap` | mini app `GET /orders` + channel | `/cap`, and its channel |
| Price format | `[🇺🇿]+998–UZ: 0.40$` — **flags are bracketed** | `🇽🇰XK +383 → $1` | `+964 \| Iraq \| 2.00$ \| 🇮🇶` — **flag last** | `🇫🇰+500 FK → $8` — TG GET's arrow, **dial code first** (since 2026-11; read since 2026-11-09) |
| Capacity | **`→ Full` inline in the price list** | not published | unknown | — |
| Balance | `/settings` → `Balance sell \| 14.90 USD` | `/account` → `Total balance: 16.93$` | app: Balance / Pending / Income | `/coin` → `💰 Your balance: 0$` (read since **D63**) |
| Tier | **VIP1** | — | Level 0 | — |
| Channel | [@TGLion_API](https://t.me/TGLion_API) · peer `2335370166` (210K) | — | *NewOne Receiver News* · peer `3962208686` (22.6K) | `t.me/+WvuURnelU2kzM2Rk` |
| Status | **active**, live runs on | **active**, live runs on | **active**, live runs **on** since 2026-10-04 (§275, **D93**). Its sell flow is automated over its own API since §272. A run of 57 on the operator's machine (2026-11-09) sold one and was refused before the code on seventeen, and those now keep their numbers (`bugs.md`). It **requires the sign-out** (§274): a completed `sign-in` is the hand-over | **active** since §100, live runs on. Its protocol was read off 1,673 real messages and installed by migration `a7f3c81e40d2`; no run sold to it until the login code was added (2026-12-09, `c9e4a7b2d5f1`, §4b) |

**Three corrections, and the last one was self-inflicted.** TG GET really does receive an
account with no command at all. TG-Lion, however, *does* have `/sell` — it is the second entry
in the bot's own command menu, which nobody had opened. The earlier note said there was none
because no `/sell` appeared in the chat history: the operator had always used the button.
Absence from a transcript is not absence from the bot, and the menu is one tap away.

**A buyer is a row plus a script (D17).** Four platforms, four different protocols, and more
coming. A `if buyer == …` ladder inside the module allowed to destroy credentials is how this
ends badly.

```
Buyer
├── identity      display name · @handle · PINNED PEER ID           (B13)
├── transport     bot_chat | mini_app  (+ channel feeds, read-only)
├── entry         command | inline button | file/app submission
├── dialogue      the ordered steps of one sale, per buyer          (§5)
├── price source  channel > command > manual                        (§6)
├── capacity      inline "Full" marker | reply marker | none
├── markers       duplicate → failed → sold → country_full → …      (B10)
└── policy        expects_otp · requires_2fa · verification_seconds
```

---

## 2. TG-LioN | API — `@TGLionAPI_bot` · peer `7407502440`

**The command menu, read off the bot itself** (the ☰ button beside the message box). This is
the authoritative list and it settles three arguments the chat history could not:

| Command | The bot's own description | Reply |
| --- | --- | --- |
| `/start` | Main menu | the account menu — **no prices** |
| `/buy` | Buy account | — |
| **`/sell`** | Sell account | `Send phone number ⌕ Prices` |
| **`/list`** | List country prices | `Select price list type:` → *Sell* \| *Buy* |
| `/payment` | Top up balance | Crypto · Telegram stars · Binance Pay · Egypt wallet · Jaib wallet |
| **`/withdraw`** | Withdraw balance | `Select the network to pull:` → TRC-20 \| TRX · BEP-20 \| USDT |
| `/myclay` | Win free credit | — |
| `/settings` | My Profile | the balance mirror, below |
| `/language` | Bot language | — |

**Main menu** (`/start`):

```
• TG-Liон - Buy and Sell Accounts •
• Your account ID | 1425822773
• Total balance | 18.15 USD
• Your rank | VIP1

[ Sell Account ]  [ Buy Account ]  [ Buy and Sell sessions ]
[ APIKEY ]        [ TopUp Balance ]
[ More ]          [ Payout money ]
[ Sales channel ] [ Countries we buy ]
```

### The buttons are deep links, and that is why the price sync read the wrong thing

Press *Sell* on the `/list` menu and the chat shows an outgoing **`/start`**. Press *APIKEY*
and the chat shows an outgoing **`/start`**. Type `/start` yourself and you get the account
menu. Same visible text, three different answers — because these are not callback buttons but
`t.me/TGLionAPI_bot?start=<payload>` links, and Telegram sends the payload while displaying
only the command.

That is what a previous session mistook for "`/start` returns the payout list", and the price
command was set to `/start` on the strength of it. Two failures followed, and neither made a
sound:

1. `/start` returns the account menu, which contains no `$` anywhere. Nothing parsed — and
   nothing *looked* like a price either, so nothing was flagged. TG-LioN read **never** in
   the freshness header for a day while TG GET filled the column beside it.
2. Worse, the sync then looked for a price button in that reply and found **`Sell Account`**,
   which is not *Sell*: it opens the sell dialogue. The bot answered `Send phone number` and
   sat waiting for an account, and the sync parsed *that* as the price list.

**What the app does now.** `prices` is `/list`; the button aliases are `sell` and
`we buy from you` only, with `sell account` explicitly excluded and a test that says so; the
Telethon adapter recognises a URL button, reads the `start` payload out of the link and sends
the `/start <payload>` the button stands for; and a price command that is answered with no
price in the reply is now reported as an error instead of counting as a successful ask.

### Selling — observed end to end

```
/sell                                   →  Send phone number ⌕ Prices
+18733740378                            →  (nothing; it waits for the code)
84316                                   →  Account Received completed-[ 🇺🇸 ]
                                           ⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯
                                           • Number: +18733740378
                                           • Sell price: 0.20 USD ✓
                                           • Country wait time: 18 hrs ✓
```

**Confirmations arrive unprompted**, up to the wait time later, one line per account, with the
price in the line:

```
🎉 Congrats +34600333214 Add 1$          ← sold
❄️ Freeze  +34643850914 No Add           ← rejected, nothing paid
```

`+380969539213` was received at 16:58 and credited `Congrats … Add 0.60$` at 11:02 the next
morning — **18 hours, as the receipt said**. `verification_seconds` was `None` in the seed,
so every TG-LioN sale had no deadline it could be late against; it is now `64800`.

**`Freeze … No Add` is a verdict the inherited audit never mentions** and it is not a
`duplicate`, a `country_full` or an OTP failure. It maps to `rejected`: no payment. Since
2026-08-25 it also means a **lost account** — the sign-out now happens on the receipt, hours
before this line arrives, because the buyer will not credit an account it cannot take over
(**D29**). One in eight on 2026-08-24. That is the cost of being paid for the other seven. Without a marker for it, every frozen account would classify as `unknown` and pile
up in the review queue.

### Three replies that stop a sale before it starts

All three arrive *before* the bot has taken anything, and none of them names a phone number —
so none can be a rejection, and none reaches reconciliation:

```
This country is full                                          ← refused at the door
[⚠️]-Send Password [two-step]                                 ← it wants the cloud password
Sorry, you must cancel two-step verification before adding…   ← it will not take one at all
```

The two-step case was watched going wrong: on `+491717460714` the bot asked for the password,
a login code was sent back instead, and the sale simply never completed. `parse_event` returns
`SECRET_REQUIRED` and a `needs_2fa` marker stops the run there (**R2** — the run never
improvises a secret). `This country is full` becomes `country_full`, which leaves the account
sellable elsewhere.

**The third is TG GET's and BOT - STAR's, and it is the opposite answer to the same fact**
(2026-09-10, **D73**). TG-Lion *asks for* the password and will go on if it is given one; these
two refuse the number outright and want the 2FA taken off before it is sent again. 38 of them
on the operator's record read as nothing at all, so the run waited out its timeout and the
number went back in the pool to be offered to the same bot next time. It is `TWO_STEP_REFUSED`
now, and both it and `SECRET_REQUIRED` land the account in the **2FA** bucket — where the
drawer's seven-day cloud-password reset (**D59**) is the way out of it.

### TG-Lion's three per-number verdicts

It signs into everything it was handed and reports one line each, in a burst — 23:35:20,
23:35:22, 23:35:28 on 2026-09-08 — in one shape:

```
🎉 Congrats +584245532952 Add 0.90$      ← sold
❄️ Freeze   +34643850914 No Add          ← frozen
🔴 Deleted  +584248712668 No Add         ← the account is gone
🔴 Spam     +584245222484 No Add         ← Telegram has limited it
```

`Freeze` has been read since the beginning. The other two were not, for 46 and 41 messages
respectively, and both went back into the sellable pool for the next run to offer again.
`DELETED` is its own event because it is its own fate; `Spam` opens its detail with the words
`refusals.is_spam` reads, so TG-Lion's spam line and TG GET's `rejected due to spam` file the
same number in the same bucket (**D73**).

### `/list` → *Sell* — the payout list

"We buy from you", ~184 countries, capacity inline, **every flag wrapped in brackets**:

```
[🇺🇿]+998–UZ: 0.40$
[🇪🇸]+34–ES: 1$
[🇰🇬]+996–KG: 0.80$ → Full
[🇵🇷]+1787–PR: 0.45$        ← a NANP area code, not a mismatch
```

The brackets are the second reason this buyer showed nothing: the parser strips flags first,
which left `[]+998–UZ: 0.40$` in front of a pattern anchored on the `+`. Every line failed,
and because the failures were not *shaped* like prices after stripping, none of them was even
reported. Flags now take their brackets with them.

`+1787–PR` and `+14–BM` are Puerto Rico and Bermuda written with their area codes attached.
Rejecting them as dial/ISO disagreements dropped two real prices; the rule now accepts a dial
code whose country's own code is its prefix, and stores the canonical `+1`.

**`→ Full` is the capacity signal**, published before an offer is made rather than discovered
by burning one. That closes **B27** for this buyer without any API.

**Prices and capacity move within a day.** Between two pulls: IT 0.30 → 0.45, IQ 1.3 → 1.4,
IN 0.15 → 0.20, while TR, AR, TH and LB came *out* of Full and DZ, BW went *into* it. A price
list fetched this morning is already wrong this afternoon — which is the whole argument for a
live feed (**D21**) rather than a nightly poll.

### `/settings` — the account mirror

```
Account ID: 1425822773   ·   Rank: VIP1
Total buy: [0 account]   ·   Total sell: [24 account]
Balance buy | 0.00 USD   ·   Balance sell | 18.15 USD
```

Observed climbing 5.10 → 11.35 → 14.90 → 18.15 USD in a single day, which is what makes it
worth mirroring (**B31**). `parse_balance` reads this verbatim format with no adaptation.

### The channel — `@TGLion_API`, peer `2335370166`

Opened by the menu's *Countries we buy* button. 209,560 subscribers, **one country per post**:

```
+964 | 🇮🇶 | Iraq | 1.4$
+-----------+-------------+----------+----------|

@TGLionAPI_bot
```

Now registered as a `BuyerChannel`, so the sync listens to it as well as asking. One country
per post is also why the channel reader had to change: it used to stop at the newest post that
parsed, which recorded exactly one country and called the channel read.

The channel also carries policy worth knowing: **an account rejected as spam can be recovered**
from *More → Record buy and sell* for **7 days**, after which it is deleted and unrecoverable.

### Withdrawing — `/withdraw` or *Payout money*

```
📦 Select the network to pull:
• Total balance: 18.15 USD
[ 🔴 TRC-20 | TRX ]
[ 🟡 BEP-20 | USDT ]
[ • back • ]
```

Read only — no payout was made, and nothing in the app can make one. This is the entry point
for the withdrawal feature on the roadmap; what follows the network choice is not captured yet
(**Q9**).

### Other menu items

*More* opens: `Record buy and sell` (a **mini app** — the sales history and the 7-day spam
recovery), `About account`, `Win free credit`, `Contact Support`, and four how-to pages.
*Sales channel* opens *TG-Lion sales | عمليات الشراء*, a public feed of `✅Number purchased
successfully✅` lines.

**The API key** is issued in this chat with `Copy key` / **`Change key`** / `Documents API`
buttons, against `www.TG-Lion.net`. The app never uses it (**D25**) — and the key is a secret,
so it is not reproduced here. `Change key` is how an exposed one gets rotated. A documented
HTTP API is the obvious escape from parsing chat text at all, and is worth a look before any
more parser work (**Q10**).

---

## 3. TG GET — `@tg_get2_bot` · peer `7727979280`

Historically the highest-volume buyer. Bio: *"Buy Bot: @S_PIDERRBot · Sell bot: @tg_get2_bot ·
Support: @smsde"*.

**`/start`** answers:

> Welcome to the account receiving bot!
> — To start, send the **default account**

**There is no sell command.** The account is submitted and the bot acknowledges:

```
📥 - Account received - Number • +351960320803 [ 🇵🇹 ] - Price ( 0.65 ) !
     Account will be automatically verified after 3600 seconds •
```

Then, usually within a minute:

```
Congratulations, the number +351960320803 has been verified and 0.65$ has been added to your account ✅
```

or, when it could not verify at all — **no reason given, and no money**:

```
❗ Cannot verify the number +5581985014584
```

or, when the reason is *us*:

```
❗ Cannot verify the account with number +447507346261, you have an active session
   you haven't logged out from. Please wait 24 hours to verify the number ⏰•
```

**Those last two look alike and mean opposite things.** With the active-session reason the
account is untouched and still sellable once signed out; without it the buyer took the number,
failed to verify it, and owes nothing — the same shape as TG-Lion's `Freeze … No Add`. The
short form matched no pattern at all until 2026-08-25, so it read as `unknown`, and the only
way an operator learned of it was noticing a `Congratulations` that never came. It is now
parsed as a **rejection** and has its own marker.

or, for a reason other than spam — seen twice in one run on 2026-11-18, three to four seconds
after the receipt and before our sign-out:

```
🚧 | The number +963900000615 🇸🇾 is rejected due to contact address restrictions!

🔓 : ho4Acp
```

Any reason after *rejected due to* is a refusal of that number (`classifier.REJECTED_DUE_TO`,
migration `f3a9c2d7e1b4`); it matched nothing until then, and the account was signed out.

or — **after** the receipt, on the same bubble — the refusal that took longest to read:

```
📵 | Number +447932325217 🇬🇧 rejected due to spam!

🔓 : TGX0gQ
```

**This arrives as an edit.** The bubble that said *Account received … Price ( 0.40 )* becomes
this one a few seconds to a minute later, once the buyer has signed in with our code and Telegram
has told it the account is spam-limited. By then a run has read the receipt, signed the account
out and moved on (**D29**), and the record's parser wanted the word *is* — BOT - STAR's wording —
so seventeen of these on the operator's laptop carried no event kind at all. Since **D62** both
wordings are read, a run reads its chat back after every settlement, the sale is voided and the
account is set aside as *frozen* with the code on its note. **What the `🔓` code unlocks is not
written anywhere the buyer has written**: it has never been sent back to the bot on this record,
and the bot's menu has no command that takes one (**Q17**).

Three things follow, and they matter more than anything else in this document.

**(a) The acknowledgement is where the price is, not the confirmation.** `Price ( 0.65 )`
appears at *received*, minutes before the money lands. So an offer has two prices —
**quoted at receipt** and **credited at verification** — and they can diverge. The schema
already separates `quoted_price_cents` from `price_cents` (**B12**, **B26**); this is why.

**(b) The verification window is per account, not global.** 3600 s for most, 3200 s and other
values seen, **21600 s for `+44`**. The seed's number is only a fallback — the figure that is
stored comes from the reply itself, per sale (**B18**).

**(c) Signing out is part of the sale protocol, not bookkeeping.** *"you have an active session
you haven't logged out from"* is the buyer refusing to verify because a session is still live on
the number. Three of the observed submissions failed this way. The predecessor's `log_out()` was
never merely a way to mark stock as spent — **it is what makes the buyer pay**. See **B7b**.

And the session it means is usually **not ours** (**D46**): every refusal on record landed on an
account this app had signed out of seconds after the receipt, and every one carried another
device — the registrator's, as a rule. Since **D57** those devices are signed out *before* the
number goes over, from the account's own connection, and a buyer that requires sole possession
gets only an account that is alone.

This is why the sign-out now happens on the **receipt** rather than on a confirmed sale
(**D29**). Waiting for the `Congratulations` first is a deadlock: it will not come while our
session is live. Until 2026-08-25 an automated run signed out of nothing at all, because the
receipt classifies as `unknown` and the only door accepted a `sold` verdict.

**`/account`** is the mirror and the free reconciliation feed (**N12**):

```
🆔 - ID: 1425822773
✅ - Verified accounts: 27
❌ - Unverified accounts: 0
💰 - Total balance: 16.93$
📅 - Date: 26/08/23
```

**`/cap`** publishes ~200 countries as `🇽🇰XK +383 → $1`. No capacity marker; when a country is
closed the bot refuses at submission time.

---

## 4. NewOne Receiver — `@Virtual_Nuumberr_bot` · peer `6507648134`

A **Telegram mini app**, 21,158 monthly users, support `@NewoneSupport`. Bio: *"Buy and sell
virtual numbers from all world the country."* The chat itself holds only a welcome message with
`Open App 2.0` · `Channel` · `Contact` · `Website`.

Inside the app: an identity card (`Md. Rakib · 1425822773 · Level 0 · Joined 23 Aug 2026`), a
**Payments overview** — Balance (withdrawable) / Pending / Income / Today / Week — a primary
**＋ Sell account** action, and navigation across **Payment · Accounts · Orders · Home**.

**Its channel is `t.me/+MiVkVkSFEgxiZjlk`**, confirmed in the bot's own bio — *not*
`t.me/TGLion_API`, which belongs to a competitor. **[Q5] is closed** (**C10**).

**The price sources this buyer has:** originally the channel *NewOne Receiver News* (peer `3962208686`,
22,640 subscribers, **one country per post**), and since **2026-09-09** primarily its own
mini-app **`GET /orders`** endpoint (194 countries with live quantities and eligibility rules; line 426):

```
+380 | Ukraine | 1.60$ | 🇺🇦
-----------------------------
```

Some posts quote an earlier one and add a status — `Open`, `Open again`, or
`Risk control active for this country`. Those words are not read yet (**Q11**); the price is.
Note the column order: the amount is third and the **flag is last**, the mirror of TG-Lion's
channel. Assuming the amount came last is what produced 68 unreadable lines and an empty
column, and the buyer has no price *command* at all — so a channel that would not parse meant
no prices whatsoever.

Prices from a channel are stamped when they are **read**, not when they were posted. For a
buyer that publishes a country and then leaves it alone, that is the honest reading: the price
stands until they post a new one.

**The capture happened on 2026-09-09, and the prices changed that day.** **[Q13]** is closed
for reading: the app's whole API was read from the operator's own browser with no sale spent
(`docs/capture/newone-miniapp.md`). Its own **`GET /orders`** is now this buyer's price source —
**194 countries where the channel gave 44**, each with the quantity still wanted, its own
verification delay and the buyer's three eligibility rules. The channel is still read; it is no
longer all there is.

Two things the channel never said, now read every pass:

* **`capacity`** — how many more of a country they want. Zero is *full*, and stops routing.
* **`high_freeze_risk`** — their own flag, which is what the channel's *"Risk control active
  for this country"* was prose for. One country carried it on 2026-09-09: Ukraine.

And two the channel had wrong: the **verification delay is per country** (`86400`, `60000` and
`120000` all occur, against the flat 24 h this buyer was seeded with), and **one country is not
one price** — Barbados carries two orders, so the pass keeps the better-paying one.

**Selling is built, behind the same two switches (2026-09-23).** The sell flow was read off
the app's own bundle and is now driven over its HTTP backend — `membership` → `permissions` →
`send-code (login)` → read the code from the account's own Telegram → `sign-in` →
*"Your account has been added"* (empty `awaiting`). The buyer's `error_code` is the verdict:
`product_rejected` → rejected-and-deleted, `phone_number_unoccupied` → failed,
`session_password_needed` → needs_2fa, `idempotency_key_reused` → duplicate,
`submit_throttled` → stop the run. The sell screen is still why pre-flight matters: *"Rejected
accounts are deleted right away and can't be returned."*

**Both of D53's switches are on as of 2026-10-04 (§275).** They could not be turned on before:
`supports_automated_settlement` had no handle anywhere in the product, so this buyer was
unsellable through the UI no matter what the pipeline could do (**D93**). The operator threw it
from the Buyers page; a live preview for NewOne now returns `live_blockers: []`. **Nothing has
been sold to this buyer by a run yet** — one watched live sale remains, to observe the exact
wire shape of the success response and the refusal envelopes
(`docs/capture/newone-miniapp.md` §7).

**Three of its four order requirements are read and not enforced.** `require_phone_prefix` is
refused at pre-flight (**D92**); `require_not_limited`, `require_not_old` and `require_not_used`
are parsed into `Order` and dropped before they reach a column. At this buyer that gap is paid
for in deleted accounts rather than refusals — **[Q19]**, and
`docs/capture/newone-miniapp.md` §7d has the buyer's own wording for each.

---

## 4b. BOT - STAR — `@STTAR1_BOT` · peer `7791593059`

Read again on 2026-12-09 from 3,273 messages of the operator's account `8801351643115`
(2026-08-27 → 12-09), after no automatic run had ever sold to it.

### One sale, as the bot runs it

```
/start          ->  "- Welcome to the account reception bot . - To start, send the desired
                     virtual account number or send /help for assistance."
+32479014386    ->  "- Enter the code sent to the number +32479014386 . /cancel"
<login code>    ->  the SAME bubble, edited:
                    "🇧🇪 Account +32479014386 received!
                     ❗️ To confirm the account, please log out
                     then return to the bot and use the button below"   [ You will get 1.10$ ]
(sign out, press the button)
... hours later  ->  "🎉 Congratulations, number +32479014386 confirmed"
```

**It always asks for the code.** The record hid this: a stored message keeps only its last
words, so by the time it was read the code request had become the receipt (or the refusal),
and every receipt sits *before* the code that produced it. Counted per number sent: 143 ×
*number, receipt, code*; 51 × *number, rejected due to spam, code*; 6 × *number, cancel two-step,
code*; 4 × *number, frozen, code* — and never once *number, code request, code*. The 45 code
requests still standing are the ones the operator abandoned with `/cancel`. The first reading
(2026-09-01) took the receipt as the usual answer to a number and left `read_otp` out of the
dialogue, so a run sent the number and waited for a receipt that only the code could bring.

**Answered before the code:** *"⚠️ ⚠️ Error, the number is already registered."* (duplicate),
*"⚠️ Error, the number capacity for this country is full!"*. **After the code** (the edited
bubble): the receipt, *"rejected due to spam"*, *"is frozen by the company"*, *"you must cancel
two-step verification"* — two-step has to be off, and pre-flight holds an account that still
has one.

**An unanswered prompt outlives `/start`.** A number sent after one was answered *"⚠️ Error, the
sent code is incorrect"* — the number read as a code (3 × straight after `/start`). `/cancel`
always answers *"❎ The process has been canceled!"*, even with nothing open. So a run sends the
buyer's `commands.close_code_prompt` (`/cancel`) after any offer whose code request got no
receipt (`DialogueInterpreter.close_open_code_prompt`). `/start` still goes before every number,
as the operator sends it (309 times): it leaves the withdraw flow, where a number reads as
*"Sorry, this is not an address USDT"* (7 ×).

**Balance and payout:** `/coin` → *"💵 Your user account in the robot: … 💰 Your balance: 0$"*;
a payout asks *"Send your wallet address USDT- BEP20"*.

---

## 4c. Three more, added on 2026-12-26 — not sold to yet

At the owner's ask. Read that day in the owner's own Telegram, and nothing was sent: each chat held one
`/start` and what answered it. **No sale with any of them has been seen.** Script and markers are those of the
bot each is built like, so a sentence that differs reads as *unknown*, which sells nothing and signs nothing
out. Live runs are off. The first sale is made by hand.

| | TG-Cheetah \| API | bot elite tg | TGIN BOT (Super Receiver) |
| --- | --- | --- | --- |
| Handle | `@TgCheetahAPI_bot` | `@ELITETGBOT` | `@SuperReceiverBot` |
| **Peer id** | **8381784431** | **8670601969** | **7962661231** |
| Its menu | `/start /buy /sell /list /payment /withdraw /myclay /settings /language` | `/start /cancel /account /withdraw /caps /languages` | `/start /cancel /account /withdraw /lang /cap` |
| Built like | **TG-LioN**: the same menu, word for word | **TG GET** | **TG GET** |
| Price command | `/list` → *Sell* | `/caps` | `/cap` |
| Price channel | `@TGCheetahAPI`: no posts | *bot elite tg* `3788365452`, private | *TGIN BOT CHANNEL* `2642743109`, `@TGINHQ` |
| Time to pay | 18 h, as TG-LioN | 1 to 24 h by country; 24 h is used | 25 min to 6 h by country; 6 h is used |
| Answer to `/start` | **none** that day | *You must subscribe to the official bot channel to use the bot* → *Verify subscription* | *You must joined this channels below to using this bot* → *Check Join* |

**Two of them take nothing from an account that is not in their channel.** That line is read as an event since
2026-12-26 (`EventKind.UNAVAILABLE`, as *under maintenance* is): the run stops before the number goes out. It
used to read as nothing, and the number was sent after it. After joining, ELITE says *"Send your default account
to start"*. *Add buyer* had set these two up like BOT - STAR, which asks for `/coin`; neither has it.

---

## 5. Dialogue — one sale, described rather than coded

The two chat buyers need genuinely different scripts, which is the point of expressing them as
data:

> **`submit_account` sends the number in E.164 — `+` and the digits** (§97). `accounts.phone`
> stores the digits alone, because that is the account's identity (**B1**); the wire format is
> not the identity, and sending the identity is what TG GET refused with *"The number you sent
> is not a phone number"*. A buyer that genuinely wants the digits bare says so in its own
> script — `{"step": "submit_account", "text": "{phone}"}` — which is what "buyers are data"
> is for. `{phone}` always interpolates the digits.

```jsonc
// TG GET — a reset, the number, the code, the receipt
[
  { "step": "send",  "text": "/start", "once_per_run": true },      // a RESET, not a command
  { "step": "await", "kind": "prompt", "timeout_s": 20, "once_per_run": true },
  { "step": "submit_account" },
  { "step": "await",     "kind": "code_requested", "timeout_s": 60 },
  { "step": "read_otp" },
  { "step": "await",     "kind": "received",  "timeout_s": 120 },
  { "step": "capture",   "field": "quoted_price" },
  { "step": "capture",   "field": "verification_deadline" },
  { "step": "sign_out_required" },        // (c) above — the buyer will not verify otherwise
  { "step": "await_final", "timeout_s": 60 },
  { "step": "classify" }
]

// TG-Lion — a command, the number, waiting to be asked, the code, the receipt
[
  { "step": "send",        "text": "/sell" },        // the bot's own menu lists it
  { "step": "await",       "kind": "prompt",   "timeout_s": 60 },   // Send phone number
  { "step": "submit_account" },
  { "step": "await",       "kind": "code_requested", "timeout_s": 90 },  // [🇸🇷]-Send Code
  { "step": "read_otp" },
  { "step": "await",       "kind": "received", "timeout_s": 180 },  // Account Received …
  { "step": "capture",     "field": "quoted_price" },
  { "step": "capture",     "field": "verification_deadline" },
  { "step": "await_final", "timeout_s": 45 },
  { "step": "classify" }                  // Congrats … Add x$  |  Freeze … No Add
]
```

**`once_per_run` marks an opener that is a reset.** TG GET's `/start` puts the bot back at
the top of its own flow so the number cannot land in whatever it was left in — the bot was
once found sitting in its withdraw flow, answering a phone number with *"Sorry, this is not a
valid address USDT"*. A reset is worth doing once per conversation, so both that step and the
prompt wait beneath it carry the flag and are skipped for every number after the first
(**D49**, migration `d1c8b47e6a92`). TG-Lion's `/sell` carries no flag: it is not a reset but
the command that starts one sale, and it runs every time. That the two differ is exactly why
this lives in the dialogue rather than in the interpreter (**D17**).

**Both `code_requested` waits are load-bearing.** Neither bot asks for the code at the moment
the number lands — TG-Lion answers `[🇸🇷]-Send Code +<number>` and TG GET `The code sent to
number +…`, and only then does Telegram send anything. Reading immediately after submitting
hunts for a code nobody has caused yet: the first live run burned all three attempts in 120 s
and gave up seconds before the request arrived (**§77**). And when the code is read, it is read
from the **account's own service chat first** and only then from a live listener (**D50**) —
a push that lands while the exit is resetting is never delivered.

**Each `await` ends on its own answer** (2026-11-18). The two patient waits listen in
five-second slices, past the bot's small talk, until the answer their `kind` names, the
buyer's own refusal (a parsed refusal or any verdict its markers read), or their timeout:
`code_requested` on the buyer acknowledging the number, `received` on a receipt naming
**this** number. Until then they shared one exit, *the buyer acknowledged*, which the code
request had already set — so the wait for the receipt ended after its first slice and a
receipt twelve seconds late was never heard (`bugs.md`, 2026-11-18). A line read once is not
read again: a slice that hears nothing new is charged as spent, and the code request the
history fallback hands back is not written on the transcript twice. A wait for the receipt
after a code that was due and never went takes one look (§241).

**The TG-Lion script no longer presses anything.** It used to open with
`press: "Sell Account"` — a button, and a *deep link* at that, which Telethon will not follow.
`/sell` is the same door with a handle on it. And `await_final` deliberately does **not** wait
out the 18-hour verification: the run waits for the receipt, which arrives in seconds, and the
verdict is picked up later by reconciliation from the unprompted `Congrats`/`Freeze` line. A
step that blocked for 18 hours would hold a worker for a day per account.

Rules that hold for **every** buyer:

* Only `classify` yields a verdict, in the fixed kind order (**B10**).
* **The interpreter has no sign-out verb.** `sign_out_required` is a *flag on the offer*, not an
  action: settlement still happens outside the dialogue, behind the confirmation token.
* Every step is transcribed as it happens; a crash never loses the evidence.
* An unknown step, a timeout or an unmatched reply → `unknown`, account untouched.

**[Q6] is now answered for both chat buyers** — the wordings, the price positions and the
failure modes are captured. What remains is *how* an account is submitted (a file, a string,
an app upload). One observed submission settles it.

---

## 6. The price engine

Same stock, two buyers, prices captured the same afternoon:

| Country | Held | TG-Lion | TG GET | Best | Spread |
| --------- | -----: | --------: | -------: | ------ | -------: |
| ES | 7 | **$1.00** | $0.75 | TG-Lion | +33% |
| CU | 5 | $0.30 | **$0.35** | TG GET | +17% |
| FJ | 5 | $0.50 | $0.50 | either | — |
| GB | 3 | $0.35 | **$0.40** | TG GET | +14% |
| SY | 3 | $0.20 | **$0.55** | TG GET | **+175%** |
| CV | 2 | **$0.60** | $0.55 | TG-Lion | +9% |
| UA | 1 | $0.60 | **$1.60** | TG GET | **+167%** |
| DE | 1 | **$1.30** | $1.00 | TG-Lion | +30% |
| FR | 1 | $0.70 | **$0.90** | TG GET | +29% |
| BA · MX · SR | 3 | 0.60 · **0.45** · 0.70 | **0.50** · 0.40 · 0.70 | split | — |

```
all to TG-Lion   $18.20
all to TG GET    $18.55
best per country $20.85     ← +12% over the better single buyer
```

**+12% for a parser and a routing rule**, on 31 accounts, before any other improvement. And the
per-country spreads — 175% on Syria, 167% on Ukraine — are what makes *choosing wrong* the
expensive mistake rather than choosing slowly.

### Sources, in priority order

| Priority | Source | Latency | Notes |
| :--: | -------- | --------- | ------- |
| 1 | **Channel post** | read every 60 s, incrementally | `@TGLion_API` (`2335370166`); *NewOne Receiver News* (`3962208686`) |
| 2 | **Chat command** | asked hourly, and before every run | `/list → Sell`, `/cap`. NewOne has none |
| 3 | **Mini app** | hourly / before run | NewOne `GET /orders` (194 countries, active since 2026-09-09) |
| 4 | **Manual** | never expires | Operator override, visibly flagged |

**Two cadences, on purpose (2026-08-28).** A **channel is listened to every 60 s** — an
incremental read of only what is new since the last parsed post — while the **bots are asked
hourly** and before every run. Pinging a bot each minute is a rate-limit risk for a price that
barely moves within the hour; a channel post, by contrast, is a live update worth catching at
once (**N17**). The first read of a channel, and every hourly pass, still replays the whole
window.

Both channels post **one country per message**, so the reader replays the whole lookback window
oldest-first rather than stopping at the newest post that parsed. Stopping there recorded a
single country and reported the channel as read — NewOne had 25 countries on offer and one row
in the table.

**And a record, ninety days deep (2026-08-29).** Both channels' posts, and both bots'
conversations with each connected account, are kept — `buyer_channel_posts` and
`buyer_messages` — read on connect and topped up every five minutes (**D39**, **D63**). The channels are attached
to their buyers by the ids above the moment a connected account's scan sees them (**D38**):
TG-Lion's shows in a chat list as *TG-Liои We buy frом you*, Cyrillic look-alikes included, which
is why it is matched by id and never by title. NewOne, meanwhile, has started bundling several
countries in one post, separated by a rule of dashes, and now and then drops the `$` (`+964 |
Iraq | 3.10 | 🇮🇶`); the parser reads a bare decimal as an amount, a bare integer never.

All normalise to `(buyer, country_iso, dial_code, price_cents, capacity, source, raw_line,
observed_at)`.

### Parsing

Each format is a pure function with a captured fixture, read by
`tests/test_every_buyers_price_list_is_read.py` and, for the last two,
`tests/test_the_prices_of_elite_and_super_receiver_are_read.py`:

```
[🇺🇿]+998–UZ: 0.40$        → uz  +998  40   open      (TG-Lion /list → Sell)
[🇰🇬]+996–KG: 0.80$ → Full → kg  +996  80   FULL      (TG-Lion /list → Sell)
[🇵🇷]+1787–PR: 0.45$       → pr  +1    45   open      (TG-Lion — a NANP area code)
🇽🇰XK +383 → $1            → xk  +383  100  unknown   (TG GET /cap)
🇫🇰+500 FK → $8            → fk  +500  800  unknown   (BOT - STAR /cap since 2026-11 — codes swapped)
1-🇫🇰 +500-FK: $8          → fk  +500  800  unknown   (BOT - STAR /cap before — $ in front)
+7 | 🇷🇺 | Russia | 1.4$   → ru  +7    140  unknown   (TG-Lion channel — amount last)
+964 | Iraq | 2.00$ | 🇮🇶   → iq  +964  200  unknown   (NewOne channel — flag last)
-Croatia: 🇭🇷 - $0.80 - +385 → hr  +385  80   unknown   (BOT - STAR channel — named)
- $0.60 |  +971 ( AE )      → ae  +971  60   unknown   (ELITE channel — *Stock: 1000* under it)
🌏 - Country - 🇱🇾 Libya - +218
💰 - Price - 0.5$            → ly  +218  50   unknown   (SuperReceiver channel — two lines)
```

SuperReceiver prints Cayman as `+345`, its area code without the `+1`. The flag and the code disagree, so it is
reported as a line that could not be read, with the country and the price together, and not guessed.

A channel's posts are read together, a week of them, and nothing is carried from one post to the next
(`as_one_list`): a quantity under a price that was not read is nobody's.

**A new buyer that gives no price is not an error** (2026-12-26). Until it has given one, or live runs are on, its
silence is a skip in the pass's notes, and the bell does not call its prices stale. A reply that is not understood
is still an error, because that is a wrong command, and so is a wait that Telegram asks for.

**BOT - STAR's `/cap` turned its arrow round** by 2026-11-05: `🇫🇰+500 FK → $8` is TG GET's
shape with the dial code first, and not one of its 212 lines matched any pattern. The
installation that found it (2026-11-09) held 245 *unreadable* alerts and **no** BOT - STAR price,
while the lines themselves said it out-paid the other three buyers in sixteen countries (Iraq
$1.70 against TG-Lion's $1.20) and matched the best price in sixty-two more. It is one pattern
beside TG GET's now, with the same dial-and-letters agreement; Israel's line carries `💩` where
the flag goes, as TG GET's does, and the leading-glyph rule takes it off. An *unreadable* alert
retires itself once the parser reads its line, even when the buyer's price has since moved
and the line will never come back verbatim (`pricing._retire_learned`).

**The BOT - STAR channel's is the only one that names the country in words**, and the name is deliberately not
what it is read by: the flag *is* an ISO code, and a calling code is not — `+7` is Kazakhstan
and Russia both, and this list prices Kazakhstan. It went unread from the day the channel was
attached: thirty-five lines re-parsed and re-failed every sixty seconds, so BOT - STAR's column
in the matrix was empty, routing could never rank it, and the bell carried a standing
*"prices have gone stale"* about a feed that was never late (§131).

The two pipe shapes are one format with the columns swapped, so the dial code and the amount
are **found** among the fields rather than counted to from either end. Counting read one of
them and silently rejected the other: NewOne had 68 unreadable lines and not one price.

Non-negotiables:

* The country must agree between the **dial code and the ISO letters**; disagreement rejects the
  line rather than guessing. (`+7` appears as both RU and KZ; `+1` as a dozen territories; `+599`
  as BQ and CW.) The one licence: a NANP territory printed with its area code attached —
  `+1787–PR`, `+14–BM` — agrees, because the country's own code is still the prefix and the
  letters are unambiguous. The canonical `+1` is what gets stored.
* **A flag takes its brackets with it.** TG-Lion writes `[🇺🇿]+998–UZ`, and a stripped flag
  that leaves `[]` behind breaks every pattern anchored on the `+`.
* Prices parse to **integer cents** — `1.2$` is 120; values `<= 0` (e.g. `0` cents) are ignored rather than stored (`a6409b33`, 2026-11-29).
* **`→ Full` sets capacity, not price.** A country marked Full keeps its price and stops being
  offerable.
* A line that does not parse **never overwrites** a good price (**B29**); the bell's *Price lines that could not be read* counts `parse_failed` alerts alone, not delistings (`a6409b33`).
* **`+0` is not a dial code.** TG GET's `/cap` prices thirteen flag-only territories that way —
  🇦🇶 Antarctica, 🇪🇺 the EU, 🇺🇳 the UN, 🇧🇻 Bouvet Island. No phone number can carry one,
  so they are skipped in silence. They are not a misread, and flagging them buried the lines
  that were: they were 26 of the 94 "unreadable" alerts on the Prices screen.

### Routing

`best_buyer(country)` = highest `price_cents` among buyers that are active, priced fresh, not
Full, not already offered this account locally (**B6**) or on another hub computer
(`offered_elsewhere`/`sold_elsewhere` via `offer_marks`, `bbd2c4d5`), not holding an unremoved
2FA password (`twofa_held`), and whose policy the account satisfies. Ties break toward the better
historical sold-rate. It recommends; the operator decides; the confirmation token records the
decision (**B30**).

**A price list never sets a recorded sale price.** The books take the credited figure from the
buyer's own confirmation, and a gap beyond tolerance is an alert — which is how underpayment
gets noticed instead of absorbed.

---

## 7. Balances, orders and reconciliation

| Mirror | Source | Answers |
| -------- | -------- | --------- |
| `Balance sell` · rank | TG-Lion `/settings` | "Is the money real? What tier are we on?" |
| Verified / unverified / balance | TG GET `/account` | An independent check on our own sold count (**N12**) |
| Balance / Pending / Income | NewOne mini app | "Is any of it stuck in pending?" |

At capture: TG-Lion held **$14.90** across **24 sold**; TG GET held **$16.93** across **27
verified**. Neither figure exists anywhere in the inherited ledgers — which is precisely the
gap reconciliation closes (**D24**).

## 8. Adding a buyer

A bot in `buyers.SEEDS` is set up whole by its handle or its id: script, commands, markers, pinned peer and
price channel. It is in the list from the first start after it was added to the code, unless it was deleted here
or is there under another key. *Add buyer* offers a deleted one again. For any other bot:

1. Create it: name, handle, transport, entry mechanism.
2. **Pin the peer** — resolve once, store the id (**B13**).
3. Attach a price source and verify a few countries by hand.
4. Import or write markers; the tester replays them against the captured corpus.
5. Write the dialogue, or copy one and adjust.
6. **Turn on live runs**, on the Buyers page. One switch since 2026-12-26 (**D266**): it lets a run
   sell to the buyer and settle the sale. A rehearsal does not lift it, which is why it is no
   longer a prescribed step (**D53**).
7. **Sell one account, watched**, and read its transcript in the run console. Any later marker
   or dialogue change turns the switch off again, and this step repeats.

## 9. Per-buyer facts, as they are learned

| Field | TG-Lion | TG GET | Prevents |
| ------- | --------- | -------- | ---------- |
| Asks for the login code? | **yes** — `[🇸🇷]-Send Code +<number>` | **yes** — `The code sent to number +…` | OTP timeouts (**R3**) |
| Asks for the 2FA password? | **yes** — `[⚠️]-Send Password [two-step]` → `SECRET_REQUIRED` | not observed | The recorded TG-Lion failures (**R2**) |
| Requires our session signed out? | **yes**, on the receipt (**D29**) | **yes** | Unpaid, unverified sales |
| Opener | `/sell`, every number — it starts one sale | `/start`, `once_per_run` — it is a reset | A number landing in whatever flow the bot was left in |
| Signs out on a duplicate? | no | no | A duplicate reaching the one-way door on wording captured once |
| Answers a number it has seen | `👎 Number already exists` | `Error, the sent number is already registered` | Ninety seconds per number spent waiting to be asked for a code that is not coming |
| Verification delay | immediate | 3600 s, 21600 s for `+44` | Counting money as final too early |
| Capacity behaviour | `→ Full` in the list | refuses at submission | Runs that die halfway |
| Rejection wording | `Freeze … No Add` | `Cannot verify …` | Verdicts falling through to `unknown` |

## Answers read from both connected accounts' chats (2026-11-18)

Grouped from 24,810 stored lines; each was read as nothing until that day, and is a marker now
(`domain.classifier.DEFAULT_MARKERS`, migration `f3a9c2d7e1b4`):

| Buyer | Their words | Times | Read as |
| --- | --- | --- | --- |
| TG GET | `❌ The number you sent is not a phone number, you must use a valid phone number.` | 61 | `failed` |
| TG GET | `⚠️ Login timeout, please try again later! ⛔️ +…` | 8 | `failed` |
| TG GET | `❌ Invalid number` | 6 | `failed` |
| TG GET, BOT - STAR | `- ❌ Error, the sent number is banned` | 3 | `rejected` |
| TG GET | `🚧 The number +… is rejected due to contact address restrictions!` | 10 | `rejected` |
| TG-LioN | `✖️Code is incorrect or expired` | 11 | `failed` |
| TG-LioN | `👎 Number is incorrect` | 9 | `failed` |
| TG-LioN | `👎 Number is not working` | 2 | `rejected` |
| TG-LioN | `🔴 Reset +… No Add` | 1 | `rejected` (parser: deleted) |
| TG-LioN | `✖️Password is incorrect try again` | 1 | `needs_2fa` |
| BOT - STAR | `❌ The number is incorrect` | 1 | `failed` |

The rest of what was unread is not about an offer: price lists, the bots' menus and prompts,
and the withdrawal conversation.
