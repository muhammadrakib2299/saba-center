# Buyers and the price engine

The most variable part of the system, and the part that decides both how much money arrives
and whether an account is destroyed. It gets its own specification.

> **Operator, 2026-08-24:** *"In my Telegram account 3 buyer bots are connected; in future
> we will add more. Each buyer bot has its own rules, its own buying process, its own
> features."* … *"So in our system we need real-time prices so that we will sell our
> accounts at the highest prices."*

Evidence used here: the operator's notes, the screenshot `ref image.PNG` (the NewOne mini
app, the bot list, the seller's own account), and the public @TGLion_API channel. Everything below is either observed or explicitly marked as
an assumption.

---

## 1. Why buyers are data, not code

Three connected buyers, three genuinely different machines:

| | TG-LioN \| API | TG GET | NewOne Receiver |
|---|---|---|---|
| Handle | `@TGLionAPI_bot` | `@tg_get2_bot` | `@Virtual_Nuumberr_bot` |
| Transport | bot chat | bot chat | **Telegram mini app** |
| Sell entry | `/sell` | `/accounts` (**[Q3]**) | "＋ Sell account" in the app |
| Price command | `/list` | `/cap` | in-app + channel |
| Price format | `[🇺🇿]+998–UZ: 0.40$` | `🇽🇰XK +383 → $1` | app list / channel post |
| Other menu | `/setting`, `/language` | `/start`, `/cancel`, `/setting` | Payment · Accounts · Orders · Home |
| Extras | 210K-sub price channel, VIP tiers | posts verified/unverified counts | balance, pending, income, levels |

A `if buyer == "tg_get2"` ladder inside the module that is allowed to destroy credentials is
how this ends badly. So a buyer is a **row plus a script**: transport, commands, a
declarative dialogue, markers, price source, capacity rule, policy flags, credentials. Adding
the fourth buyer is a form and a dry run — never a release (**D17**).

```
Buyer
├── identity      display name · @handle · PINNED PEER ID           (B13)
├── transport     bot_chat | mini_app  (+ channel feeds, read-only)
├── commands      start · sell · prices · cancel · settings · language
├── dialogue      the ordered steps of one sale, per buyer          (§5)
├── price sources ordered list: channel > command > manual          (§6)
├── capacity      country_full marker | none
├── markers       duplicate → failed → sold → country_full → …      (B10)
├── policy        expects_otp · requires_2fa · signout_on_duplicate ·
│                 verification_seconds · code_attempts · code_wait
└── credentials   none for chat buyers; mini-app session only        (§4)
```

---

## 2. TG-LioN | API — `@TGLionAPI_bot`

A chat bot backed by a large public price channel.

**Selling** is a chat conversation (`/sell`), as the audit describes and its ledger proves
(13 offers, 10 sold, $5.30). Menu: `/start`, `/sell`, `/list`, `/setting`, `/language`.

**Prices, two ways.**

- `/list` in chat → `[🇺🇿]+998–UZ: 0.40$`
- The channel **[@TGLion_API](https://t.me/TGLion_API)** — "TG-Lion: We buy from you",
  ~210,000 subscribers — posts per-country prices as `+7 | 🇷🇺 | Russia | 1.4$`,
  `+968 | 🇴🇲 | Oman | 1$`, `+39 | 🇮🇹 | Italy | 0.70$`. This is the **real-time** source: a
  channel post arrives as a Telegram update the moment it is published.

**Their HTTP API is out of the plan** (**D25**). The operator reports it does not work
properly, and the published documentation only ever offered supply-side actions — buy a
number, fetch its code, check a balance — with **no sell endpoint**. Nothing in this system
calls it, stores a key for it, or depends on it. Capacity for TG-Lion therefore comes from the
`country_full` marker like any other chat buyer (**B27**), and its balance is not mirrored.

**The key that leaked.** The bot issued an API key in chat and it was pasted into a plaintext
note in this repository. The app never uses it, but it is still the operator's credential:
**rotate it** and treat the note as compromised (**N8**).

**VIP tiers.** The channel runs a leaderboard with gift distributions by sales rank. Tiers
plausibly move prices, so the app records observed tier and price history — as information
for the operator, never as an automated strategy.

---

## 3. TG GET — `@tg_get2_bot`

The highest-volume buyer historically: 90 offers, 62 sold, ~$39.72.

Menu: `/start`, `/cancel`, `/accounts`, `/cap`, `/setting`. Prices via **`/cap`**, formatted
`🇽🇰XK +383 → $1` — a third format, parsed by a third rule.

**[Q3] The sell command is not in this menu.** The audit's `sell_command` lived in the old
`config.json`, which is not on this machine. `/accounts` may open a submission flow, or the
bot may accept a bare number. **Export the old `config.json` before that machine is
decommissioned** — those command strings and marker lists exist nowhere else (**M4**).

**A free reconciliation feed.** TG GET posts status lines to the seller:

```
ID: 1425822773 ✅- Verified accounts: 27 ❌- Un…
```

That is the seller's own Telegram id with the buyer's count of verified and unverified
accounts. Parsing it gives an **independent check on our own books** — the first
cross-verification this operation has ever had — and an early warning when accounts we
recorded as sold are being rejected downstream. Cheap to build, disproportionate value.

---

## 4. NewOne Receiver — `@Virtual_Nuumberr_bot`

*"This buyer bot is a little different"* — correct, and it is the most consequential
difference in this rewrite.

Observed in `ref image.PNG`: a **Telegram mini app** titled *"Newone Receiver — Trusted buyer
of social media accounts"*, 21,158 monthly users, support `@NewoneSupport`, opened from a
menu button rather than a chat command. Inside:

- **Identity card** — `Md. Rakib · 1425822773 · Level 0 · Joined 23 Aug 2026`
- **Payments overview** — **Balance** (withdrawable) · **Pending** (money waiting for
  processing) · **Income** (total earned) · **Today** · **Week**
- A primary **“＋ Sell account”** action
- Bottom navigation — **Payment · Accounts · Orders · Home**
- The bot chat offers **📢 Channel** and **🌐 Website** buttons

Three things follow.

**(a) It answers a question the audit could not.** "How does money arrive?" — it accrues
inside the buyer's platform, moves *pending → balance* after processing, and is withdrawn.
So the app mirrors `balance / pending / income` per buyer and reconciles them against our
own sales (**M2**, **[Q2]** now largely answered).

**(b) Selling is an app flow, not a chat flow.** A mini app is a web page loaded with signed
`initData` obtained through `messages.requestWebView`; the page then talks to its own
undocumented HTTP backend. Automating it is possible and is **not guesswork-safe**.

**Decision (D20) — two stages:**

| Stage | What ships | Why |
|-------|-----------|-----|
| **v1 (P2)** | *Read + assist.* Mirror prices, orders, balances where they can be read; the app tells the operator exactly which accounts to sell here and at what price; the operator completes the sale in the mini app; the result is recorded against the offer. **No automated sign-out for this buyer.** | Immediate value, zero risk, no reverse-engineering required |
| **v2 (P3+)** | *Automate*, after a one-session capture of the mini app's real requests (`requestWebView` → observe the calls the page makes) | An undocumented API driven blind, next to a `log_out()`, is exactly the combination this whole design exists to prevent |

**(c) Its channel is not the one in the notes.** The link supplied for NewOne's prices —
`https://t.me/TGLion_API` — is **TG-Lion's** channel, and those two are rivals (TG-Lion's
latest post threatens to shut a competitor down). NewOne's own channel is the **📢 Channel**
button in its bot, invite `https://t.me/+MiVkVkSFEgxiZjlk`. **[Q5]** — confirm, then the
channel listener treats it like any other feed.

---

## 5. Dialogue — one sale, described rather than coded

```jsonc
// TG-Lion: the classic chat flow
[
  { "step": "send",        "text": "/sell +{phone}" },
  { "step": "await",       "timeout_s": 60 },
  { "step": "on_match",    "kind": "asks_code",
    "then": [ { "step": "read_otp", "attempts": 3, "wait_s": 40 },
              { "step": "send", "text": "{otp}" } ] },
  { "step": "on_match",    "kind": "asks_password",
    "then": [ { "step": "send_secret", "field": "twofa", "or_verdict": "needs_2fa" } ] },
  { "step": "await_final", "timeout_s": 120 },
  { "step": "classify" }
]
```

Rules that hold for **every** buyer, whatever its dialogue:

- Only `classify` yields a verdict, and only in the fixed kind order (**B10**).
- `send_secret` never improvises: no stored password → verdict `needs_2fa`, nothing sent.
- Every step is transcribed as it happens; a crash never loses the evidence.
- **The interpreter has no sign-out verb.** Settlement lives outside the dialogue, behind
  the confirmation token ([`WORKFLOWS.md`](WORKFLOWS.md#6-the-one-way-door)).
- An unknown step, a timeout, or an unmatched reply → `unknown`, account untouched.

Dialogues are versioned like markers: replaced rather than edited, hashed into
`rules_version`, and any change resets `live_runs_enabled` for that buyer.

---

## 6. The price engine

The operator's requirement — *real-time prices, sell at the highest price* — is a
first-class component, not a nice-to-have. Here is the arithmetic that justifies it:

| | |
|---|---|
| Historical average sale | **$0.63** (72 sales, $45.02) |
| Observed published prices | **$0.40** (UZ, TG-Lion `/list`) → **$1.40** (RU, TG-Lion channel) |
| Same-country spread across buyers | unknown today, because nobody has ever compared |

If routing lifts the average from $0.63 to $0.90, that is **+43% revenue on identical
stock** — more than every other improvement in this design combined, and it costs a parser
and a channel listener.

### Sources, in priority order

| Priority | Source | Latency | Notes |
|:--:|--------|---------|-------|
| 1 | **Channel post** | seconds — a Telegram update | The real-time feed. TG-Lion's channel; NewOne's once confirmed |
| 2 | **Chat command** | on demand, and before every run | `/list`, `/cap` — sent by the seller client to the pinned peer |
| 3 | **Mini app** | on refresh | The price list NewOne's own app displays |
| 4 | **Manual** | never expires | Operator override, visibly flagged |

All of them normalise into one row: `(buyer, country_iso, dial_code, price_cents, qty, source,
raw_line, observed_at)`.

### Parsing

Three observed formats, each a **pure function with fixture tests**:

```
[🇺🇿]+998–UZ: 0.40$          → uz  +998  40    (TG-Lion /list)
🇽🇰XK +383 → $1               → xk  +383  100   (TG GET /cap)
+7 | 🇷🇺 | Russia | 1.4$      → ru  +7    140   (TG-Lion channel)
```

Non-negotiables, because a mis-parsed price silently mis-routes every account:

- The country is resolved from the **dial code and the ISO letters together**; if they
  disagree, the line is rejected, not guessed.
- Prices are parsed to **integer cents**; `1.4$` is 140, never 14 and never a float.
- A line that does not parse **does not overwrite** the previous price. It is kept stale,
  flagged, and its raw text goes to the review queue.
- A price that moves more than a threshold (default 30%) raises an alert before it is used.

### Routing

`best_buyer(country)` = highest `price_cents` among buyers that (a) are active, (b) still
have capacity for that country, (c) have not already been offered this account (**B6**),
(d) have a price fresher than the staleness window, and (e) whose policy the account
satisfies (2FA, etc.). Ties break toward the buyer with the better historical `sold` rate —
the highest advertised price is worthless if that buyer refuses half of what it is sent.

The operator always sees the ranking and can always override. The engine recommends; the
human decides; the confirmation token records what was decided.

### What prices are never used for

**A price list never sets a recorded sale price.** The books take the figure from the
buyer's own confirmation (**B12**). If the confirmed price differs from the advertised one
beyond a tolerance, that is an alert — which is exactly how underpayment gets noticed
instead of absorbed.

---

## 7. Balances, orders and reconciliation

Each buyer platform keeps its own ledger of what it owes. Mirror it:

| Mirror | Source | Used for |
|--------|--------|----------|
| `balance / pending / income` | NewOne mini app | "Is the money real, and is any of it stuck in pending?" |
| Orders / account lists | NewOne **Orders** and **Accounts** tabs | Per-sale status downstream of our verdict |
| Verified/unverified counts | TG GET status messages | Independent check on our own sold count |

Reconciliation runs nightly and reports two directions: **sales we recorded that the buyer
does not acknowledge**, and **buyer income we cannot attribute to a sale**. The audit's
unresolved 72-vs-29 puzzle is the reason this is a job and not a paragraph.

---

## 8. Adding a buyer

1. Create it: name, handle, transport, commands.
2. **Pin the peer** — resolve the handle once, store the id. A handle that later resolves
   elsewhere aborts every run (**B13**): deleted bots' handles can be re-registered, and this
   system hands out login codes.
3. Attach a price source: a channel (pinned by id), a chat command, or manual entry.
4. Import or write markers; the tester replays them against the stored transcript corpus and
   shows the danger report.
5. Write the dialogue, or copy one and adjust.
6. Verify a few countries by hand against what the bot actually says.
7. **Dry run 3–5 accounts and read every transcript.**
8. Enable live runs. Any later marker or dialogue change turns that off again.

No deployment, no code change, no restart.

## 9. Per-buyer facts worth recording as they are learned

| Field | Prevents |
|-------|----------|
| Does it ask for the login code? | OTP timeouts that spend an account for nothing (**R3**) |
| Does it ask for the 2FA password? | The two recorded TG-Lion failures (**R2**) |
| Does it sign out numbers it already holds? | Losing an account to a `duplicate` |
| Verification / pending delay | Counting money as final too early (**B18**) |
| Capacity behaviour | Runs that die halfway (**B11**) |
| Typical payout per country | Selling to the wrong buyer |
| Wording changes seen | The classifier drifting silently (**R1**) |
| Rejection rate after sale | Advertised prices that never actually pay |
