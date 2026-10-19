# Account configuration

The real configuration of the operator's NodeMaven account, read from the live dashboard and API
on **2026-09-18**. **No secret value appears in this file, and none may be added.** That includes
the proxy username, which NodeMaven appears to derive from the login e-mail.

## Where things are

| Page | URL | What is there |
|---|---|---|
| Dashboard | `https://dashboard.nodemaven.com/dashboard` | Traffic and request charts, breakdown by domain, per-user filter |
| Rotating Residential Proxy | `https://dashboard.nodemaven.com/proxy/default` | **Proxy Setup**, with three tabs: *Authenticated* (the generator), *Users* (sub-users), *IP Whitelist* |
| ISP proxies | `https://dashboard.nodemaven.com/isp-proxies` | *Buy new* / *My proxies* (static ISP) |
| Billing | `https://dashboard.nodemaven.com/billing` | Subscription, ISP subscriptions, Payment method, Invoices |
| Pricing | `https://dashboard.nodemaven.com/pricing` | Pay as you go / Billed monthly / Pay per IP |
| Profile | `https://dashboard.nodemaven.com/profile` | *Account*, **API Key** (token, *Regenerate*, *API Documentation*), password change |
| Swagger | `https://dashboard.nodemaven.com/documentation/v2/swagger/` | Interactive API reference |
| OpenAPI JSON | `https://dashboard.nodemaven.com/documentation/v2/` | Machine-readable schema. **Public**, no login needed [V] |
| Help centre | `https://docs.nodemaven.com/` | Docs hub on **Mintlify** (migrated from the Intercom `/en/` site). Quick-starts, Proxy API, LLM API, Scraping Browser, locations, session types |
| Status | `https://status.nodemaven.com/` (JSON: `/api/v1/summary`) | Incidents and maintenance. Public [V] |

## Plan and traffic

**2026-10-19** [V] ([`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md#1-account-and-subscription)):

| | |
|---|---|
| Subscription | **Start — Active**, 2 GB / month |
| Traffic left | **3.14 GB** (rolls over while renewed) |
| Next billing | **Nov 18, 2026 13:43 UTC** (started May 8, 2026) |
| Can it dial? | **Yes** — funded; the batch probe reached 31 of 33 exits the same day |
| Last 24 h | 2.07 GB · 149,313 requests |
| Default sub-user | the e-mail-derived `<proxy_username>` (`is_default_user: true`, not traffic-limited); its id == the JWT `user_id` |
| ISP (static) proxies owned | None |

**2026-09-18** [V], for the record (now superseded): no subscription (pay-as-you-go), traffic
**−18,671,428 bytes** last moved `2026-07-23T09:02:27Z`, `traffic_allowed: false`
(`reason_code: "traffic_limit_reached"`), not frozen. The deficit has since been covered by the
Start subscription, so the account dials.

### Usage history [V]

`/statistics/*` for July 2026, the account's only active period:

| Day | Requests | Data |
|---|---|---|
| 2026-07-02 | 1,845 | 463.2 MB |
| 2026-07-03 | 3,424 | 505.2 MB |
| 2026-07-13 | 50 | 0.2 MB |
| 2026-07-18 | 802 | 5.1 MB |
| 2026-07-20 | 338 | 6.4 MB |
| 2026-07-23 | 24,418 | 181.8 MB |
| 2026-07-25 | 86 | **0 B**: requests refused after the balance went negative |

The busiest hosts by request count were Android/Google/WhatsApp endpoints, plus `smsbower.page`
(476) and `antisafety.net` (297), which are two of this project's own vendors. No Telegram data-centre
address appears in the top 100 by bytes. The July workload was not a Telegram registration run
through this account [?].

## Account-level proxy settings [V]

Read from the dashboard's `GET /api/v1/user/settings/proxy`, which is what the generator uses:

| Setting | Value | Notes |
|---|---|---|
| `domain` | `gate.nodemaven.com` | The default gateway; GeoDNS picks the nearest node |
| `http_port` | `8080` | HTTP accepts any port 8080–9080 [K][V] |
| `socks5_port` | `1080` | SOCKS5 accepts any port 1080–2080 [K][V] |
| `https_port` | `9443` | **Not listening** on any gateway (refused or timed out on all four) [V] |
| `max_proxies` | `20000` | Most strings the generator will produce at once |
| `session_lifetime` | `604800` (7 days) | Default lifetime of a sticky session with no `-ttl-` [?] |
| `min_session_lifetime` | `60` | Matches the gateway's minimum TTL [V] |
| `max_session_lifetime` | `864000` (10 days) | **The gateway rejects any TTL over 86400 s** [V] |
| `filter_level` | `medium` | What "Quality (default)" writes: `-filter-medium` |
| `speed_level` | `fast` | What "Speed" writes: `-speed-fast` |

## Feature flags [V]

From `GET /api/v1/user/settings` (dashboard-internal):

| Flag | Value | Meaning here |
|---|---|---|
| `feature_subuser_enabled` | true | Sub-users can be created; see [`SECURITY.md`](SECURITY.md#use-a-sub-user) |
| `feature_ip_whitelisting_enabled` | true | IP-auth mode available |
| `feature_norotate_enabled` | true | `-norotate-true` (session type "No rotating") available |
| `is_mobile_enabled` | true | `-type-mobile` available |
| `feature_zip_codes_enabled` | residential, mobile | ZIP targeting on both |
| `feature_ipv4_enabled` | residential, mobile | `-ipv4-true` on both |
| `feature_isp_proxy_enabled` | true | Static ISP purchasable; `isp_minimum_purchase_quantity: 1` |
| `feature_scraping_browser_enabled` | true | Not relevant here |
| `is_sub_account` | false | This is a main account |
| `email_verified` | true | |
| `user_ips_banned_until` | null | The account's source IPs are not banned |
| `bonus_percentage` / `cashback_percentage` | 0.5 / 0.05 | Referral bonus and GB cashback |

## Proxy users [V]

| | |
|---|---|
| Users | **1**, the main (default) user. `is_default_user: true`, `is_traffic_limited: false` |
| `proxy_username` | 24 characters, `[a-z0-9_]`. NodeMaven's own examples (`davi_silva_nodemaven_com`) suggest it is the e-mail with `@` and `.` replaced by `_` [?]. **Treat it as personal data** |
| `proxy_password` | 10 characters, alphanumeric. **Secret** |
| Where shown | Proxy Setup → *Users* tab, and `GET /users/me` / `GET /sub-users/` with the API key |

Sub-users can be created with their own username, password and traffic cap (see
[`API_REFERENCE.md`](API_REFERENCE.md#sub-users)). The main user's username cannot be chosen.

## IP whitelist [V]

One entry, created **2026-07-20**, name "My":

| Field | Value |
|---|---|
| Source IP | `37.111.x.x`. **Not this machine's current public IP** (checked 2026-09-18, not even the same /16) |
| Assigned port | `8082` on the gateway |
| Targeting | `country: de`, `type: mobile`, `protocol: http`, quality filter on, sticky off, `ttl: 0` |

Traffic from that source IP to `gate.nodemaven.com:8082` gets a German mobile exit **with no
password**. See [`SECURITY.md`](SECURITY.md#the-whitelist-entry).

## The API key [V]

| | |
|---|---|
| Where | Profile → **API Key** tab → "API token" (read-only field) with **Regenerate** and **API Documentation** buttons |
| Format | **A JWT**: 277 characters, three segments, `HS256`. Claims are `token_type: "access"`, `exp`, `iat`, `jti`, `user_id` |
| Issued | `iat` 2026-07-18 12:41:57 UTC |
| `exp` claim | 2026-07-18 13:11:57 UTC (30 minutes later) **but the key still authenticates on 2026-09-18**. NodeMaven does not enforce `exp` for API-key use, so it cannot be used to predict expiry |
| Header | `Authorization: x-api-key <token>` |
| In this repo | `API DOCS & Ref/credentials.txt` line 22, "nodemaven api key". Same format and length. It is gitignored (`.gitignore:46`) and it authenticated against `api.nodemaven.com` on 2026-09-18 |
| Sub-keys | None minted (`GET /api-keys` → `[]`) |
| Webhooks | None registered |

## Where each value comes from

| Value | Where to find it | Secret? |
|---|---|---|
| API key | Profile → API Key → API token | **Yes**, the highest-value secret. See [`SECURITY.md`](SECURITY.md) |
| Proxy username (main) | Proxy Setup → Users; or `GET /users/me` | Personal data; treat as **yes** |
| Proxy password (main) | Proxy Setup → Users; or `GET /users/me` | **Yes** |
| Sub-user credentials | Proxy Setup → Users; or `GET /sub-users/` | **Yes** |
| Gateway host and ports | This file; `GET /api/v1/user/settings/proxy` | No |
| Whitelist source IP | Proxy Setup → IP Whitelist; `GET /whitelist/ips` | The operator's network address; do not publish |
| Location codes | `GET /locations/*`; [`LOCATIONS.md`](LOCATIONS.md) | No |

## Configuration this project would carry

There is **no NodeMaven configuration in this project yet** [P]. The proposed shape follows the
Kookeey account model: a `KIND_PROXY` row in `settings/providers.db`, with credential fields
declared by the adapter's `ProxySpec`. See
[`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md#1-the-adapter). In short:

| Field | Required | Secret | Why |
|---|---|---|---|
| `api_key` | yes | yes | `check`, traffic, countries, and fetching the gateway login |
| `proxy_username` | no | yes | Fetched with the key if blank, like Kookeey's `authname`. Set it to use a **sub-user** instead of the main user |
| `proxy_password` | no | yes | Fetched with the key if blank |
