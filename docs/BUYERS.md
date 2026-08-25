# Buyers and the price engine

The most variable part of the system, and the part that decides both how much money arrives
and whether an account is destroyed.

> **Everything in this document was verified on 2026-08-24** by reading the operator's own
> Telegram, read-only. No message was sent to any bot to obtain it — every wording, price and
> peer id below came from existing chat history. The captured samples live in
> [`tests/fixtures/`](../tests/fixtures/transcripts/README.md) and are the corpus the
> classifier and the price parsers are tested against.

---

## 1. The four connected platforms

| | TG-LioN \| API | TG GET | NewOne Receiver | BOT - STAR |
|---|---|---|---|---|
| Handle | `@TGLionAPI_bot` | `@tg_get2_bot` | `@Virtual_Nuumberr_bot` | `@STTAR1_BOT` |
| **Peer id** | **7407502440** | **7727979280** | **6507648134** | **7791593059** |
| Monthly users | 108,859 | 4,856 | 21,158 | 2,629 |
| Transport | bot chat (inline keyboard) **+ mini app** | bot chat (plain) | **mini app** | bot chat |
| Sell entry | **`Sell Account` button** — there is no `/sell` | **send the account; no command at all** | "＋ Sell account" in the app | unknown |
| Price command | `/list` → *Sell* \| *Buy* | `/cap` | in-app + channel | via its channel |
| Price format | `🇺🇿+998–UZ: 0.40$` | `🇽🇰XK +383 → $1` | app list | — |
| Capacity | **`→ Full` inline in the price list** | not published | unknown | — |
| Balance | `/settings` → `Balance sell \| 14.90 USD` | `/account` → `Total balance: 16.93$` | app: Balance / Pending / Income | — |
| Tier | **VIP1** | — | Level 0 | — |
| Channel | [@TGLion_API](https://t.me/TGLion_API) (210K) | — | `t.me/+MiVkVkSFEgxiZjlk` | `t.me/+WvuURnelU2kzM2Rk` |
| Status | **active** — 26 sold, $17.65 held | **active** — 27 verified, $16.93 held | connected, unused | connected, unused |

**Two corrections to what the notes assumed.** Neither buyer uses a `/sell` command: TG-Lion
sells through an inline keyboard button, and TG GET simply receives an account with no command
at all. Anything built on `/sell +{phone}` would have failed on first contact.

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

**Menu** (`/start` renders an inline keyboard, not a command list):

```
• TG-Liон - Buy and Sell Accounts •
• Your account ID | 1425822773
• Total balance | 14.90 USD
• Your rank | VIP1

[ Sell Account ]  [ Buy Account ]  [ Buy and Sell sessions ]
[ APIKEY ]        [ TopUp Balance ]
[ More ]          [ Payout money ]
[ Sales channel ] [ Countries we buy ]
```

Commands seen: `/start`, `/settings`, `/list`.

**Selling** goes through **`Sell Account`**. **Confirmations arrive unprompted**, one line per
account, and the price is in the line:

```
🎉 Congrats +34600333214 Add 1$          ← sold
❄️ Freeze  +34643850914 No Add           ← rejected, nothing paid
```

**`Freeze … No Add` is a verdict the inherited audit never mentions** and it is not a
`duplicate`, a `country_full` or an OTP failure. It maps to `failed`: no payment, no sign-out.
Without a marker for it, every frozen account would classify as `unknown` and pile up in the
review queue.

**`/settings`** is the account mirror:

```
Account ID: 1425822773   ·   Rank: VIP1
Total buy: [0 account]   ·   Total sell: [26 account]
Balance buy | 0.00 USD   ·   Balance sell | 17.65 USD
```

Observed climbing 5.10 → 11.35 → 14.90 → 17.65 USD in a single day, which is what makes it worth
mirroring (**B31**). `parse_balance` reads this verbatim format (Account ID / Rank / Total sell /
Balance buy | / Balance sell |) with no adaptation.

**Per-country wait time:** not every TG-Lion country credits immediately. `verification_seconds`
is `None` in the seed (treated as instant), but the Fiji hand-off proved otherwise — the receipt
carries the delay and the shelf that leads to a later `Congrats…Add` credit:

```
Account Received completed-[ 🇫🇯 ]
⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯
• Number: +6797919011
• Sell price: 0.50 USD ✓
• Country wait time: 18 hrs ✓
```

`parse_event` now reads that as a `RECEIVED` event with the quoted price **and** the deadline
(`hours × 3600`), and `reconciliation` books that deadline as `now + wait` — the buyer is still
holding the account for those hours, so a sale recorded as due *now* would read as overdue from
the moment it was received. The later `🎉 Congrats +<phone> Add <amount>$` message finalises the
pending sale (verified + `SaleAdjustment` on any credit delta) via `reconciliation.ingest`, and
the phone is listed in the report's `sales_verified` — the only count a finalisation moves, since
it is not a *new* sale.

**`/list`** first asks `Select price list type:` → **Sell** | **Buy**. *Sell* is the payout
list — "We buy from you" — and it carries capacity inline:

```
🇺🇿+998–UZ: 0.40$
🇪🇸+34–ES: 1$
🇰🇬+996–KG: 0.80$ → Full
```

**`→ Full` is the capacity signal**, published before an offer is made rather than discovered
by burning one. That closes **B27** for this buyer without any API.

**Prices and capacity move within a day.** Between two pulls: IT 0.30 → 0.45, IQ 1.3 → 1.4,
IN 0.15 → 0.20, while TR, AR, TH and LB came *out* of Full and DZ, BW went *into* it. A price
list fetched this morning is already wrong this afternoon — which is the whole argument for a
live feed (**D21**) rather than a nightly poll.

**The API key** is issued in this chat with `Copy key` / **`Change key`** / `Documents API`
buttons. The app never uses it (**D25**), but `Change key` is how the exposed one gets rotated.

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

or:

```
❗ Cannot verify the account with number +447507346261, you have an active session
   you haven't logged out from. Please wait 24 hours to verify the number ⏰•
```

Three things follow, and they matter more than anything else in this document.

**(a) The acknowledgement is where the price is, not the confirmation.** `Price ( 0.65 )`
appears at *received*, minutes before the money lands. So an offer has two prices —
**quoted at receipt** and **credited at verification** — and they can diverge. The schema
already separates `quoted_price_cents` from `price_cents` (**B12**, **B26**); this is why.

**(b) The verification window is per country, not global.** 3600 s for most, **21600 s for
`+44`**. It comes from the reply itself and is stored per sale (**B18**).

**(c) Signing out is part of the sale protocol, not bookkeeping.** *"you have an active session
you haven't logged out from"* is the buyer refusing to verify because our own session is still
live. Three of the observed submissions failed this way. The predecessor's `log_out()` was
never merely a way to mark stock as spent — **it is what makes the buyer pay**. See **B7b**.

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

**Still two stages (D20).** v1 mirrors prices, orders and balances and produces a work list the
operator completes in the app; `supports_automated_settlement = 0`. Automation waits for one
capture session (**[Q13]**), because an undocumented API driven blind next to a `log_out()` is
exactly the combination this design exists to prevent.

---

## 5. Dialogue — one sale, described rather than coded

The two chat buyers need genuinely different scripts, which is the point of expressing them as
data:

```jsonc
// TG GET — no command; the account is submitted and the bot narrates
[
  { "step": "submit_account" },
  { "step": "await",     "kind": "received",  "timeout_s": 60 },
  { "step": "capture",   "field": "quoted_price" },
  { "step": "capture",   "field": "verification_deadline" },
  { "step": "sign_out_required" },        // (c) above — the buyer will not verify otherwise
  { "step": "await_final", "timeout_s": 3600 },
  { "step": "classify" }
]

// TG-Lion — an inline button, then unprompted per-account confirmations
[
  { "step": "press",       "button": "Sell Account" },
  { "step": "submit_account" },
  { "step": "await_final", "timeout_s": 600 },
  { "step": "classify" }                  // Congrats … Add x$  |  Freeze … No Add
]
```

Rules that hold for **every** buyer:

- Only `classify` yields a verdict, in the fixed kind order (**B10**).
- **The interpreter has no sign-out verb.** `sign_out_required` is a *flag on the offer*, not an
  action: settlement still happens outside the dialogue, behind the confirmation token.
- Every step is transcribed as it happens; a crash never loses the evidence.
- An unknown step, a timeout or an unmatched reply → `unknown`, account untouched.

**[Q6] is now answered for both chat buyers** — the wordings, the price positions and the
failure modes are captured. What remains is *how* an account is submitted (a file, a string,
an app upload). One observed submission settles it.

---

## 6. The price engine

Same stock, two buyers, prices captured the same afternoon:

| Country | Held | TG-Lion | TG GET | Best | Spread |
|---------|-----:|--------:|-------:|------|-------:|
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
|:--:|--------|---------|-------|
| 1 | **Channel post** | seconds — a Telegram update | `@TGLion_API`; NewOne's once joined |
| 2 | **Chat command** | on demand, and before every run | `/list → Sell`, `/cap` |
| 3 | **Mini app** | on refresh | NewOne's own list |
| 4 | **Manual** | never expires | Operator override, visibly flagged |

All normalise to `(buyer, country_iso, dial_code, price_cents, capacity, source, raw_line,
observed_at)`.

### Parsing

Three formats, each a pure function with a captured fixture:

```
🇺🇿+998–UZ: 0.40$          → uz  +998  40   open      (TG-Lion /list)
🇰🇬+996–KG: 0.80$ → Full   → kg  +996  80   FULL      (TG-Lion /list)
🇽🇰XK +383 → $1            → xk  +383  100  unknown   (TG GET /cap)
+7 | 🇷🇺 | Russia | 1.4$   → ru  +7    140  unknown   (TG-Lion channel)
```

Non-negotiables:

- The country must agree between the **dial code and the ISO letters**; disagreement rejects the
  line rather than guessing. (`+7` appears as both RU and KZ; `+1` as a dozen territories; `+599`
  as BQ and CW.)
- Prices parse to **integer cents** — `1.2$` is 120, `$0.0` is 0, never a float.
- **`→ Full` sets capacity, not price.** A country marked Full keeps its price and stops being
  offerable.
- A line that does not parse **never overwrites** a good price (**B29**).

### Routing

`best_buyer(country)` = highest `price_cents` among buyers that are active, priced fresh, not
Full, not already offered this account (**B6**), and whose policy the account satisfies. Ties
break toward the better historical sold-rate. It recommends; the operator decides; the
confirmation token records the decision (**B30**).

**A price list never sets a recorded sale price.** The books take the credited figure from the
buyer's own confirmation, and a gap beyond tolerance is an alert — which is how underpayment
gets noticed instead of absorbed.

---

## 7. Balances, orders and reconciliation

| Mirror | Source | Answers |
|--------|--------|---------|
| `Balance sell` · rank | TG-Lion `/settings` | "Is the money real? What tier are we on?" |
| Verified / unverified / balance | TG GET `/account` | An independent check on our own sold count (**N12**) |
| Balance / Pending / Income | NewOne mini app | "Is any of it stuck in pending?" |

At capture: TG-Lion held **$14.90** across **24 sold**; TG GET held **$16.93** across **27
verified**. Neither figure exists anywhere in the inherited ledgers — which is precisely the
gap reconciliation closes (**D24**).

## 8. Adding a buyer

1. Create it: name, handle, transport, entry mechanism.
2. **Pin the peer** — resolve once, store the id (**B13**).
3. Attach a price source and verify a few countries by hand.
4. Import or write markers; the tester replays them against the captured corpus.
5. Write the dialogue, or copy one and adjust.
6. **Dry run 3–5 accounts and read every transcript.**
7. Enable live runs. Any later marker or dialogue change turns that off again.

## 9. Per-buyer facts, as they are learned

| Field | TG-Lion | TG GET | Prevents |
|-------|---------|--------|----------|
| Asks for the login code? | unknown | unknown | OTP timeouts (**R3**) |
| Asks for the 2FA password? | unknown | unknown | The recorded TG-Lion failures (**R2**) |
| Requires our session signed out? | unknown | **yes** | Unpaid, unverified sales |
| Verification delay | immediate | 3600 s, 21600 s for `+44` | Counting money as final too early |
| Capacity behaviour | `→ Full` in the list | refuses at submission | Runs that die halfway |
| Rejection wording | `Freeze … No Add` | `Cannot verify …` | Verdicts falling through to `unknown` |
