# Dashboard review — 2026-10-19

A second live read of the operator's NodeMaven account, from the logged-in dashboard
(`dashboard.nodemaven.com`), its own backend API (`/api/v1/…`, read with the session cookie),
and its rendered pages. Companion to [`LIVE_PROBE_2026-09-18.md`](LIVE_PROBE_2026-09-18.md); where
the two disagree, the later reading is the current one — a proxy pool and a billing state both move.

**No secrets are recorded here.** The API key is the JWT on Profile; the proxy password is the
sub-user's. Both were seen and left out — the browser extension additionally blocked the proxy
password from the API response (`"[BLOCKED: Sensitive key]"`). The docs use placeholders, as ever.

Tags as in [`README.md`](README.md): **[V]** verified live today, **[K]** stated by NodeMaven,
**[P]** confirmed in this project's code.

## 1. Account and subscription [V]

| | |
|---|---|
| Plan | **Start**, **Active** |
| Allowance | **2 GB / month** |
| Price shown | **$10.6 / mo**, **$5.3 / GB** (the billing page's list figure; the 2026-09-18 `/products` read had Start charged $8.50 / $4.25 per GB after the 15% subscription discount — re-read `/products` before quoting) |
| Started | May 8, 2026 23:18 UTC · **Next billing Nov 18, 2026 13:43 UTC** |
| Traffic left | **3.14 GB** (more than the 2 GB plan — unused traffic rolls over while the plan renews) |
| Last 24 h | **2.07 GB**, **149,313 requests** |
| Billing tabs | Subscription · ISP subscriptions · Payment method · Invoices |

This reverses the 2026-09-18 state (no subscription, −18.67 MB balance): there is now a live
residential subscription with a positive balance, so the account **can dial** — which the batch
import probe on the same day confirmed (31/33 exits reachable).

**Default sub-user** (`GET /api/v1/user/sub-user`) [V]:

```jsonc
{ "id": "1218f5e2-… (the account user_id, == the JWT's user_id)",
  "proxy_username": "<proxy_username>",   // derived from the login e-mail; not recorded
  "proxy_password": "[BLOCKED]",
  "is_default_user": true, "is_traffic_limited": false,
  "allocated_traffic": null, "used_traffic": null }
```

The base `proxy_username` is the whole credential's root; targeting and session are appended to it
(§3). The project seals this username and the shared password in the vault (**[P]**
`proxy_provider.connect_nodemaven`).

## 2. Gateway settings — `GET /api/v1/user/settings/proxy` [V]

The authoritative source for the gateway, and it matches the project's constants exactly:

```jsonc
{ "domain": "gate.nodemaven.com",
  "http_port": 8080, "socks5_port": 1080, "https_port": 9443,
  "max_proxies": 20000,
  "session_lifetime": 604800,        // 7 days, the default sticky hold
  "min_session_lifetime": 60,        // 60 s
  "max_session_lifetime": 864000,    // 10 days
  "filter_level": "medium",          // default IP quality filter
  "speed_level": "fast" }
```

- Port **8080 is HTTP**, **1080 is SOCKS5**, 9443 is the (still-advertised) HTTPS proxy. The
  project dials HTTP :8080; `domain/proxy_kind.py` decides the protocol by this port range.
- `max_session_lifetime` is **864000 s (10 days)** here, not the 86400 the `proxy-capabilities`
  schema showed — the discrepancy in OPEN_QUESTIONS **D6** is still live.

## 3. Proxy Setup (Rotating Residential Proxy) [V]

`dashboard.nodemaven.com/proxy/default`. Tabs: **Authenticated · Users · IP Whitelist**.

| Control | Options seen | Current |
|---|---|---|
| Connection type | **Residential** · Mobile | Residential |
| IP version | **Mixed IPv4 & IPv6** (default) · (IPv4-only via `-ipv4-true`) | Mixed |
| Country / Region / City | from the dropdown API (§4) | US · California · Random |
| Protocol | **HTTP** · (SOCKS5 · HTTPS) | HTTP |
| IP filter mode | **Quality (default)** | Quality |
| Location targeting | **ISP** · **ZIP** | — (Random) |
| Session type | **Sticky** · No rotating · Rotating | Sticky |
| Sticky duration | "Keep IP as long as possible (**Super sticky sessions**)" | super-sticky |

Proxy generator: **username** `<proxy_username>-country-us-region-california-sid-…`, **password**
(the shared secret), **format** `{host}:{port}:{username}:{password}`. This is NodeMaven's username
grammar — `-country-<cc>[-region-…][-city-…][-isp-…]-sid-<id>[-filter-…]` — and confirms the
password never carries a suffix. **The project does not build this string**: it dials each account
with the **sidecar's own NodeMaven username verbatim** (`resolve_username` rewrites only *kookeey*
usernames; `reproxy` rotates just the `-sid-` for a fresh IP). It appends **no `-ipv4-true` and no
`-filter-`**, so exits follow the account default — **Mixed IPv4 & IPv6**, filter *medium* (OPEN_QUESTIONS A6).

## 4. The dashboard's own API — `/api/v1/…` [V]

Distinct from the public API the project uses (`api.nodemaven.com/api/v2/base/…`): this is the
dashboard's backend, authenticated by the session cookie, not the `x-api-key` JWT. Useful because
it returns **names and availability**, which the public `/locations/all/` does not.

| Endpoint | Returns |
|---|---|
| `GET /api/v1/user/settings/proxy` | the gateway block in §2 (`{success, payload:{settings}}`) |
| `GET /api/v1/user/sub-user` | `{success, payload:[{id, proxy_username, …}]}` (§1) |
| `GET /api/v1/locations/dropdown/country?connectionType=residential&includeRandomLocation=…&ipv4_only=…` | `{countries:[{name, value, availability}]}` |
| `GET /api/v1/locations/dropdown/region?country=<cc>&…` | `{country, regions:[{id, name, value, availability}]}` |
| `GET /api/v1/locations/dropdown/city?region=<r>&country=<cc>&…` | `{cities:[{id, name, value, availability}]}` |
| `GET /api/v1/locations/dropdown/isp?region=<r>&country=<cc>&city=<c>&…` | `{isps:[{id, name, value, availability}]}` |

`value` is the lowercase snake_case token the username takes; `availability` is `high` / `medium`
(`low` is known to the UI but unused today). The `region/city/isp` calls are the right source for
canonical tokens — hand-typing them is what OPEN_QUESTIONS **A3** warns against.

Non-API routes (`/api/v1/user`, `/billing/subscription`, …) return the SPA shell, not JSON; the
plan and traffic figures in §1 were read from the rendered Billing page.

## 5. Targeting hierarchy, with availability [V]

Residential, read today via the dropdown API:

| Level | Count | High | Medium |
|---|---|---|---|
| Countries | **197** | 142 | 55 |
| US regions | **51** (50 states + DC) | — | — |
| California cities | **195** | — | — |
| California ISPs | **28** | — | — |

**High-availability residential countries (142):** `al, dz, ao, ag, ar, am, au, at, az, bs, bh, bd,
bb, by, be, bz, bo, ba, bw, br, bg, bf, kh, cm, ca, cl, cn, co, cg, cd, cr, ci, hr, cy, cz, dk, do,
ec, eg, sv, ee, et, fi, fr, ga, ge, de, gh, gr, gd, gt, gy, hn, hk, hu, in, id, ir, iq, ie, il, it,
jm, jp, jo, kz, ke, kr, kw, kg, la, lv, lb, ly, lt, lu, mk, mg, my, mv, ml, mt, mu, mx, md, mn, ma,
mz, mm, na, np, nl, nz, ni, ng, no, om, pk, ps, pa, py, pe, ph, pl, pt, pr, qa, ro, ru, lc, sa, sn,
rs, sg, sk, si, za, es, lk, sr, se, ch, sy, tw, tj, tz, th, tg, tt, tn, tr, ug, ua, ae, gb, us, uy,
uz, ve, vn, zm, zw`.

**Medium (55):** `af, ad, ai, aw, bj, bm, bt, bq, bn, cv, ky, cu, cw, dj, dm, gq, fj, gf, pf, gm, gi,
gp, gn, ht, is, im, je, xk, ls, lr, mo, mw, mq, mr, yt, me, nc, ne, re, rw, kn, mf, vc, st, sc, sl,
sx, so, sz, tl, tm, tc, vg, vi, ye`.

For the countries in the current import batch (`AC files/Battch01`): **high** — `gb, es, fr, iq, ua,
ae, qa, gy, sy, nl`; **medium** — `cu, sz`. A medium country still targets and routes; its pool is
just smaller. (The 2026-09-18 read was 194 countries, 134 high / 60 medium — the pool moved.)

## 6. The other pages, one by one [V]

Reviewed 2026-10-19; none is used by this project, but recorded so the account is fully mapped.

**Profile → API Key** (`/user-profile?tab=API_KEY`). The API token is a **JWT** (HS256,
`token_type: access`), shown in **plaintext** in a copyable field, with **Regenerate** and **API
Documentation** buttons. The value is a secret and is not recorded here; whether *Regenerate*
invalidates the old token at once is still OPEN_QUESTIONS **C2**.

**Rotating Residential Proxy → Users** (`/proxy/default?tab=USER`). Sub-user management. The account
has one, the default (§1): sub-users carry `allocated_traffic` / `is_traffic_limited` / `used_traffic`,
so a dedicated, traffic-capped sub-user for this app is possible (SECURITY.md's recommendation).

**ISP proxies** (`/isp-proxies`). Static residential, per-IP, unlimited traffic, "Scamalytics quality
check", "Free swap included". Tiered: **3 IPs $4.15/IP** (most popular) · 10 $4.05 · 25 $3.90 · 50
$3.75 · 100 $3.65 · 250 $3.50 · 500 $3.40 · Custom. Protocol HTTP or SOCKS; plan **30 / 90 days**.
Locations: **US, HK, DE, FR, GB, RO, AU, IT** (8 — Australia added, Brazil/Turkey dropped since
2026-09-18). Example: 3 IPs × $4.15 = **$12.45 / 30 days** (was $4.99/IP in the Sept read). The
account owns none.

**GEO API** (`/geo`, marked *New*) is **Generative Engine Optimization — an LLM product, not
geolocation**: it asks ChatGPT / Gemini / Perplexity how they describe a brand or niche in a chosen
market (Niche Monitoring, Solution Selection, Competitor Comparison), priced in **LLM credits**
(2 on the account). Unrelated to proxying; do not confuse "GEO" here with GeoDNS or geo-targeting.

**Scraping Browser** (`/scraping-browser`) launches cloud Chrome browsers on NodeMaven with
built-in anti-detection and CAPTCHA solving, **billed from the same GB balance**. Unrelated to this
project, which dials Telethon directly through the exit.

**Dashboard domain breakdown**: the top row this period is Telegram's data centre
**`149.154.167.51` — 8 MB, 1,590 requests** — this app's own traffic through the exits.

## 7. Help centre — `docs.nodemaven.com` [K]

Migrated to a **Mintlify** hub (was Intercom at `/en/`). Facts worth pinning:

- **Products:** Rotating Residential, Mobile, ISP. Residential + Mobile **share one balance and one
  set of endpoints**; ISP is per-IP, unlimited, separate. Residential/Mobile are in every plan
  including Trial — no separate Mobile balance.
- **Protocols:** every proxy is HTTP **or** SOCKS5. **Residential and Mobile have no UDP**; only ISP
  offers UDP, over SOCKS5. (So the project's HTTP :8080 and the SOCKS5 fallback are the only two.)
- **Coverage:** "190+ countries" with city / ZIP / ISP targeting in most — consistent with the 197
  read in §5.
- **Traffic rollover:** renew → carries forward; upgrade/downgrade → transfers; let it lapse →
  **freezes, returns on renew**; **cancel to Pay-as-you-go → the balance is NOT carried across**.
- **Free trial:** 750 MB for $3.50 (Residential + Mobile).
- **APIs documented:** Proxy API (proxies, **sub-users**, locations, traffic), Scraping Browser,
  LLM API. Support: live chat in the dashboard, or `support@nodemaven.com`.

## What this settles or refreshes

- The gateway block in §2 is re-verified and still exactly what `app/server/services/proxies.py`
  and `app/server/config`-adjacent constants assume. **HTTP :8080 is correct for this account.**
- The location tokens and availability are now readable with names (the dropdown API), a better
  source than `/locations/all/` for anything hand-checked (OPEN_QUESTIONS A3).
- The account is **funded and dialable** now, unlike 2026-09-18 — the piece that blocked a paid run.
- Still open, unchanged by a dashboard read: D6 (`864000` vs `86400`), the per-registration byte
  cost (A4), and the IPv6/route questions (A2, A6).
