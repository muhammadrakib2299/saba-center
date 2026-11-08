# Pricing and billing

What NodeMaven sells, what it costs, and how traffic comes and goes. Prices were read from
`GET /products` on **2026-09-18** [V], in **USD**. They change; re-read before quoting them to anyone.

## Three ways to buy [K]

| Model | What you get | Expiry | If you stop paying |
|---|---|---|---|
| **Pay as you go** | a block of GB, bought once | **none**: "no expiration date … no automatic charges" | nothing happens; the traffic stays |
| **Subscription** (monthly) | GB added on every successful renewal | rolls over while renewed | **remaining traffic is frozen** until you renew or buy a new plan |
| **Pay per IP** (ISP static) | dedicated static IPs, **unlimited traffic** | 30 or 90 days | "renew now or the proxies will stop working" |

Residential and mobile draw on **one GB balance**. The pricing page sells a single ladder for
"30M+ Residential + 250K Mobile IPs" [K]. Whether mobile GB are metered at a different rate is not
stated [X].

Unused traffic carries over when one plan is swapped for another: "Any unused traffic will be
transferred and added to your new plan" [K]. The help centre (2026-10-19) states the rules
precisely [K]: **renew same plan** → carries forward; **upgrade / downgrade** → transfers (no
penalty); **let it lapse** → freezes, returns on renew; **cancel and switch to Pay-as-you-go** →
the remaining balance is **not** carried across. A **free trial** is 750 MB for $3.50 (Residential
+ Mobile).

## Pay-as-you-go traffic (`products.traffic`) [V]

`price` is the list price per GB. `reduced_price` is what is charged per GB. `reduced_total` is the
bill before VAT.

| id | Package | $/GB list | **$/GB now** | **Total** |
|---|---|---|---|---|
| 274 | 2 GB | 6.25 | **5.00** | **$10** |
| 275 | 8 GB | 6.09 | 4.88 | $39 |
| 276 | 20 GB | 5.63 | 4.50 | $90 |
| 277 | 40 GB | 5.13 | 4.10 | $164 |
| 278 | 55 GB | 4.66 | 3.73 | $205 |
| 279 | 100 GB | 4.31 | 3.45 | $345 |
| 280 | 200 GB | 4.06 | 3.25 | $650 |
| 281 | 450 GB | 3.65 | 2.92 | $1,315 |
| 282 | 1000 GB | 3.06 | 2.45 | $2,450 |

## Monthly subscriptions (`products.subscriptions`) [V]

All `type: regular`. `total` is the list price per month; `reduced_total` is what is charged.

| id | Plan | GB / month | List | **Charged** | **$/GB** |
|---|---|---|---|---|---|
| 259 | Start | 2 | 10.62 | **$8.50** | 4.25 |
| 260 | Light | 8 | 40.00 | $32 | 4.00 |
| 261 | Standard | 20 | 93.75 | $75 | 3.75 |
| 262 | Enhanced | 40 | 172.50 | $138 | 3.45 |
| 263 | Premium | 55 | 218.75 | $175 | 3.18 |
| 264 | Supreme | 100 | 375.00 | $300 | 3.00 |
| 265 | Business | 200 | 712.50 | $570 | 2.85 |
| 266 | Enterprise | 450 | 1,462.50 | $1,170 | 2.60 |
| 267 | Luxury | 1000 | 2,750.00 | $2,200 | 2.20 |

A subscription is about 15% cheaper per GB than the same amount pay-as-you-go ("Save 15%" on the
pricing page). The cost is the freeze if a renewal fails. Enterprise pricing is "custom … for
1000+ GB" [K].

## ISP static proxies

Static residential IPs, bought **per IP** with **unlimited traffic**, HTTP or SOCKS5 (ISP also does
UDP over SOCKS5 [K]). "Scamalytics quality check" and "Free swap included".

**2026-10-19** (`/isp-proxies` → Buy new) [V] — tiered per-IP pricing, cheaper than the Sept read:

| IPs | 3 | 10 | 25 | 50 | 100 | 250 | 500 |
|---|---|---|---|---|---|---|---|
| $/IP | **4.15** (most popular) | 4.05 | 3.90 | 3.75 | 3.65 | 3.50 | 3.40 |

Plan 30 or 90 days; example 3 IPs × $4.15 = **$12.45 / 30 days**. Locations: **US, HK, DE, FR, GB,
RO, AU, IT** (8 — Australia added, Brazil and Turkey dropped since 2026-09-18; see
[`LOCATIONS.md`](LOCATIONS.md#isp-static-locations-v)). The account owns none.

**2026-09-18** [V], for the record: `products.isp` `from_price_per_ip: "4.99"`, 9 countries,
`quantity` 1–100, `duration_days` 30|90, `protocol` default `socks5`; example 3 IPs × $4.99 = $14.97.

ISP IPs are **static**: one fixed IP per proxy, not a gateway grammar. They are the only NodeMaven
product that would fit a `LINES` capability. v2 has no endpoint to list owned ISP proxies (the
dashboard uses `/api/v1/isp`), so an API-key client cannot enumerate them
[V][?]. The account owns none.

## How traffic is counted

- **In bytes**, both directions [?]. `traffic_remaining = traffic_state.data + traffic_state.bonus_data` [K].
- It **can go negative**: metering lags enforcement. This account was at −18,671,428 bytes on
  2026-09-18; on the Start subscription it now reads **+3.14 GB** (2026-10-19) [V].
- **Refused requests appear to cost nothing.** On 2026-07-25, after the balance went negative, 86
  requests were logged with **0 bytes** [V].
- `bonus_data` comes from promotions and referrals. The account's settings show
  `bonus_percentage: 0.5` and `cashback_percentage: 0.05` ("Cashback for used GBs") [V]. The exact
  cashback rules are not documented in the API [X].

### What a registration costs [?]

Not measured yet. The account is now funded (3.14 GB), so it **can** be measured on the next run.
The way to measure it:

1. Create a **sub-user** used only by this app ([`SECURITY.md`](SECURITY.md#use-a-sub-user)).
2. After a run: `GET /statistics/data/?proxy_username=<that sub-user>&period=today` gives bytes, and
   dividing by accounts registered gives bytes per account.

An MTProto sign-up is small (tens to hundreds of KB) next to the ~180 MB/day July workload. At
$5/GB even 1 MB per account is half a US cent. **Traffic is not the cost driver; SMS numbers are.**
Treat this estimate as a guess until step 2 has been done once.

## Buying

| Route | How |
|---|---|
| Dashboard | Pricing → pick GB → Buy now → payment page. Or the header's **Add traffic** |
| API | `POST /checkout-sessions` `{type: "traffic", id: "274", payment_method, billing: {country}}` → `payment_url` → pay in a browser → poll `GET /checkout-sessions/{id}` [K]. **Starts a real payment; never automate without an explicit decision** |

Payment methods: `card`, `crypto`, `russia-card`, `yoomoney` [K]. VAT is computed from the billing
country, which the checkout call also saves onto the profile [K].

## Traffic events

The webhook event types that matter for a registration fleet are `traffic.low`,
`traffic.exhausted`, `traffic.freeze_reminder` and `traffic.frozen` [V]. A desktop app behind NAT
cannot receive webhooks. The same facts come from polling:

| Event | Poll |
|---|---|
| `traffic.low` | `GET /account/balance/` → `traffic_remaining` below your threshold |
| `traffic.exhausted` | `GET /account/` → `reason_code: "traffic_limit_reached"` |
| `traffic.frozen` | `GET /account/` → `subscription_expired` / `subscription_inactive`; `users/me` → `is_traffic_frozen` |

## This account's billing state

**2026-10-19** [V] — see [`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md#1-account-and-subscription):

| | |
|---|---|
| Subscription | **Start — Active**, 2 GB/month |
| Price (billing page list) | $10.6/mo · $5.3/GB (re-read `/products` for the discounted charge) |
| Started / next billing | May 8, 2026 · **Nov 18, 2026 13:43 UTC** |
| Traffic left | **3.14 GB** (rolls over while renewed) |
| Last 24 h | 2.07 GB · 149,313 requests |

The account is **funded and dialable** — the batch probe on the same day reached 31 of 33 exits.

**2026-09-18** [V], for the record: no subscription, no ISP subscriptions, balance −18.67 MB
(had to be covered before anything dialed), Invoices tab did not render. The smallest useful
top-up then was 2 GB pay-as-you-go ($10).
