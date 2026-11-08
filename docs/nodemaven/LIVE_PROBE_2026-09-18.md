# Live probe, 2026-09-18

Everything tagged **[V]** in this folder traces back to a line here. Run from the operator's
Windows desktop (the one this repo was checked out on), in the operator's logged-in Chrome
("Work Profile"), and from the project's `.venv` (Python 3.11, `requests` 2.34.2, PySocks).

**Account state throughout:** traffic −18,671,428 bytes, no subscription. The account could not
carry a byte, so every dial was refused, and that is what made grammar probing free (§4).

**Secret handling:** the API key was read from `credentials.txt` inside the Python process, or from
the Profile page inside the browser, and never printed. All output passed through a scrubber. Fake
credentials were obvious fakes. No write endpoint was called.

## 1. Anonymous (no credentials)

| Probe | Result |
|---|---|
| `GET https://dashboard.nodemaven.com/documentation/v2/` | 200, `application/vnd.oai.openapi+json`, 260,762 bytes, saved as [`openapi-v2-2026-09-18.json`](openapi-v2-2026-09-18.json) |
| `GET https://api.nodemaven.com/v2/base/account/balance/` | **404**, nginx HTML (the URL the Swagger description gives) |
| `GET https://api.nodemaven.com/api/v2/base/account/balance/` | 401 `{"error":{"code":"authentication_required","message":"Authentication credentials were not provided.","retryable":false}}` |
| `GET https://dashboard.nodemaven.com/api/v2/base/account/balance/` | 401, identical |
| `GET https://api.nodemaven.com/api/v2/base/locations/all/` | 401 `authentication_required` |
| `GET https://status.nodemaven.com/api/v1/summary` | 200 `{"page_title":"NodeMaven",…,"ongoing_incidents":[],"in_progress_maintenances":[],"scheduled_maintenances":[]}` |

### Header forms, with a fake key

| Header | Result |
|---|---|
| `Authorization: x-api-key NOT_A_REAL…` | 401 `invalid_api_key` "The API key is invalid, expired, or revoked." |
| `Authorization: Bearer NOT_A_REAL…` | 401 `invalid_api_key` |
| `x-api-key: NOT_A_REAL…` | 401 `authentication_required` (header ignored) |
| `Authorization: NOT_A_REAL…` | 401 `authentication_required` (ignored) |
| `GET /api/v1/base/users/me` + `Authorization: x-api-key NOT_A_REAL…` | 403 `{"detail":"Invalid API Key","code":"authentication_failed"}` (legacy v1 exists) |

## 2. Browser session (dashboard cookie, no key)

| Call | Result |
|---|---|
| `GET /api/v2/base/account/`, `/account/balance/`, `/users/me`, `/proxy-capabilities/`, `/api-keys`, `/webhooks`, `/webhooks/event-types`, `/products` | 403 `{"error":{"code":"permission_denied",…}}` |
| `GET /api/v2/base/sub-users/`, `/locations/countries/`, `/whitelist/ips`, `/llm/balance/` | 403 `{"detail":"You do not have permission to perform this action."}` |
| `GET /api/v2/base/notifications/` | 200 `{"success":true,"payload":{"notifications":[],"total":0},…}` |
| `GET /api/v1/user/settings/proxy` | `domain gate.nodemaven.com`, `http_port 8080`, `socks5_port 1080`, `https_port 9443`, `max_proxies 20000`, `session_lifetime 604800`, `min 60`, `max 864000`, `filter_level medium`, `speed_level fast` |
| `GET /api/v1/user/settings` | feature flags; see [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md#feature-flags-v) |
| `GET /api/v1/user/plans-info/current` | `{"payload":{"traffic":-18671428}}` |
| `GET /api/v1/isp?page=1&page_size=10` | `{"payload":{"orders":[],…}}`: no ISP proxies |
| `GET /api/v1/isp/info` | 9 countries in stock; quantities 1–25, 30, 50, 75, 100, 150, 200, 250, 300, 500, 750, 800, 1000 |
| Profile → API Key → token field | 277 chars, JWT `HS256`, `token_type: access`, `iat` 2026-07-18T12:41:57Z, `exp` 2026-07-18T13:11:57Z |

The dashboard's generator source (`/assets/index-BLGdSEqV.js`, function `ct`; `sid` from
`crypto.randomUUID()…slice(0,13)` in `/assets/index-DP2E3Kul.js`) was read for the grammar. See
[`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md).

## 3. The API, with the key

In the browser (the key from the Profile field, `credentials: 'omit'`) and from the shell (the key
from `credentials.txt`). Times are round trips from this machine.

| Call | Status | Time | Result |
|---|---|---|---|
| `GET /account/balance/` | 200 | — | `{"traffic_remaining":-18671428,"updated_at":"2026-07-23T09:02:27Z"}` |
| `GET /account/` (dashboard host, browser) | 200 | — | `traffic_allowed false`, `reason_code traffic_limit_reached`, `subscription.status "unknown"` |
| `GET /account/` (**api.nodemaven.com**, shell) | 200 | 1194 / 416 ms | identical: the documented host works with the key |
| `GET /users/me` | 200 | 919 / 376 ms | keys `data, email, is_traffic_frozen, proxy_password, proxy_username, subscription_status`; `"None"`, `"No"` |
| `GET /sub-users/` | 200 | — | 1 user, `is_default_user true`; `errors {}` |
| `GET /proxy-capabilities/?product=residential` | 200 | — | `protocols [http, socks5]`, `session_modes [rotating, sticky, no_rotation]`, `targeting_levels [country, region, city, isp, zipcode]`, `ttl_seconds {60, 864000}` |
| `…?product=mobile` | 200 | — | identical to residential |
| `…?product=isp` | 200 | — | plans 30 / 90 days; 9 locations |
| `GET /locations/countries/?limit=1000&connection_type=residential` | 200 | — | 194 rows `{code, name, availability}`; high 134, medium 60 |
| `…connection_type=mobile` | 200 | — | 150 rows; high 49, medium 101 |
| `GET /locations/regions/?country__code=us&limit=5` | 200 | — | `alabama, alaska, arizona, arkansas, california`; row keys `code, name, availability, country` |
| `GET /locations/cities/?country__code=us&region__code=california&limit=4` | 200 | — | `adelanto, alameda, alhambra, aliso_viejo` |
| `GET /locations/isps/?country__code=us&limit=4` | 200 | — | `{country, region, city, isps:[{code, name, effective_availability}]}` |
| `GET /locations/regions/?country__code=ve&limit=1000` | 200 | — | 26 regions |
| `GET /locations/cities/?country__code=ve&limit=1000` | 200 | — | 33 cities |
| `GET /locations/zipcodes/?country__code=us&limit=2` | 200 | — | `{zip, availability, country, region, city}` |
| `GET /locations/regions/?limit=5` (no country) | 400 | — | `{"errors":{"country__code":"This field is required."}}` |
| `GET /locations/all/` | 200 | 2947 ms | 4,600,077 bytes; 194 countries → 2,276 regions → 8,557 cities → 130,521 ISP links |
| `…?connection_type=residential` / `mobile` | 200 | 4838 / 3787 ms | **the same 4,600,077 bytes**: parameter ignored |
| `GET /statistics/data/?period=hours24` | 200 | 404 ms | 24 labels `2026-09-18 12:00:00` … `2026-09-17 13:00:00`; sum 0 |
| `GET /statistics/requests/?start=01-07-2026&end=30-07-2026` | 200 | 588 ms | 30 labels `YYYY.MM.DD`; non-zero: 07-02 1845, 07-03 3424, 07-13 50, 07-18 802, 07-20 338, 07-23 24418, 07-25 86 |
| `GET /statistics/data/?start=01-07-2026&end=30-07-2026` | 200 | 937 ms | 07-02 463,192,898; 07-03 505,168,844; 07-13 204,341; 07-18 5,140,145; 07-20 6,432,251; 07-23 181,751,355 bytes |
| `GET /statistics/data/?start=01-05-2026&end=30-07-2026` | 400 | — | `{"error":"Difference between start and end dates should be 30 days max"}` |
| `GET /statistics/domains/` `limit` = none / 12 / 20 / 50 / 100 / 101 / 500 / 1000 | 200 | ~400 ms | rows 10 / 12 / 20 / 50 / 100 / **10** / **10** / **10**; rows are `[domain, requests, bytes]`, ascending by bytes |
| `GET /whitelist/ips` | 200 | 463 ms | 1 entry: port 8082, `de`, mobile, http, quality on |
| `GET /api-keys` | 200 | 359 ms | `[]`: a bare array |
| `GET /webhooks` | 200 | 1074 ms | `{"results":[]}` |
| `GET /webhooks/event-types` | 200 | 380 ms | 8 types |
| `GET /products` | 200 | 369 ms | 9 traffic, 9 subscription, ISP from $4.99 |
| `POST /proxy-checks/location` sticky, **no** `ttl_seconds` | 422 | — | `validation_error`, `details [{"field":"config.ttl_seconds","issue":"Required when session_mode is 'sticky'."}]` |
| `…` residential / http / sticky / ttl 3600 / `us` | 200 | 1352 ms | `status failed`, `error_code upstream_error`, `error_message "Probe host returned HTTP 402"` |
| `…` residential / socks5 / rotating / `ve` | 200 | 676 ms | same |
| `…` mobile / http / no_rotation / `de` + region `bavaria` | 200 | 643 ms | same (the invalid region was not rejected) |
| `…` with foreign credentials | 403 | 419 ms | `proxy_credentials_forbidden` "Proxy credentials are not allowed for this account" |

## 4. The grammar at the gateway

### DNS and TCP

| Host | A records | :8080 | :1080 | :9443 |
|---|---|---|---|---|
| `gate.nodemaven.com` | 1 (`51.79.180.101`) | open 67 ms | open 51 ms | **timeout** |
| `gate-eu.nodemaven.com` | 12 | open 193 ms | open 195 ms | **refused** |
| `gate-us.nodemaven.com` | 10 | open 283 ms | open 284 ms | **timeout** |
| `gate-sg.nodemaven.com` | 4 (includes `51.79.180.101`) | open 62 ms | open 51 ms | **refused** |
| `gate-ru.nodemaven.com` | 4 | open 267 ms | open 278 ms | **refused** |
| `gate-as`, `gate-uk` | NXDOMAIN | | | |

On `gate.nodemaven.com`: 8081, 8082 and 9080 open, 9081 timed out; 1081 and 2080 open, 2081 timed
out.

### Fake credentials

| Dial | Result |
|---|---|
| HTTP, plain `http://api.ipify.org`, fake user and password | `407 Proxy Authentication Required`, `Proxy-Authenticate: Basic realm="Invalid credentials"`, `Connection: close` |
| HTTP, `CONNECT` to `https://api.ipify.org`, fake | "CONNECT tunnel failed, response 407" |
| HTTP, no credentials | 407, same realm |
| SOCKS5, fake | curl: "User was rejected by the SOCKS5 server (1 1)" |
| SOCKS5, no credentials | curl: "No authentication method was acceptable" |

### The real login, out of traffic

| Dial | Result |
|---|---|
| HTTP :8080, `http://api.ipify.org` | **402**, empty body, 160 ms |
| HTTP :8080, `https://api.ipify.org` (`CONNECT`) | "Tunnel connection failed: 402 Payment Required", 105 ms |
| SOCKS5 :1080, `http://` and `https://` | auth OK, then "**0x02: Connection not allowed by ruleset**", ~445 ms |

### Username variants: 402 = the gateway accepted the login, 407 = it rejected it

Always the real password, except the row marked. `<sid13>` = 13 fresh hex characters.

| Username | HTTP |
|---|---|
| `<user>` | 402 |
| `<user>-country-us` / `-country-any` / `-country-US` / `-country-uk` / `-country-xx` | 402 / 402 / 402 / 402 / 402 |
| `<user>-country-ve-region-zulia` | 402 |
| `<user>-country-us-region-california-city-los_angeles` | 402 |
| `<user>-country-us-region-nowhere_land` | 402 |
| `<user>-country-us-city-los_angeles` (no region) | 402 |
| `<user>-country-us-isp-verizon` | 402 |
| `<user>-country-us-zip-10001` | 402 |
| `<user>-zip-10001` (no country) | **407** |
| `<user>-country-us-sid-<sid13>` / `-sid-x` / `-sid-abc_DEF` / `-sid-` + 64×`a` / `-sid-` (empty) | 402 each |
| `<user>-sid-<sid13>-country-us` (reordered) | 402 |
| `<user>--country-us` (double dash) | 402 |
| `<user>-country-us-bogus-key` | 402 |
| `<user>-country-us-type-mobile` / `-type-residential` / `-type-isp` | 402 / 402 / **407** |
| `<user>-country-us-ipv4-true` / `-ipv4-false` | 402 / 402 |
| `<user>-country-us-sid-<sid13>-norotate-true` / `-norotate-false` / `-norotate-1` | 402 / 402 / 402 |
| `…-filter-low` / `-filter-medium` / `-filter-high` / `-filter-none` / `-filter-extreme` | 402 / 402 / 402 / **407** / **407** |
| `…-speed-fast` / `-speed-slow` / `-speed-medium` / `-speed-xyz` | 402 / 402 / **407** / **407** |
| `…-sid-<sid13>-filter-high-speed-fast` | 402 |
| `<user>X` (wrong base username) | **407** |
| `<user>-country-us` with a wrong password | **407** |

### TTL

| `-ttl-` value | HTTP |
|---|---|
| `60s`, `90s`, `1m`, `30m`, `1h`, `1h30m`, `2h0m5s`, `24h`, `86400s` | 402 |
| `90`, `59s`, `0s`, `25h`, `48h`, `240h`, `241h`, `86401s`, `864000s`, `864001s`, `1d`, `10d`, `1H`, `90S`, `1m30`, `m1` | **407** |

### SOCKS5 with the same variants

| Username | Result |
|---|---|
| `<user>-country-us-sid-<sid13>` | auth OK → `0x02` (out of traffic) |
| `<user>-country-us-sid-<sid13>-ttl-90` | "SOCKS5 authentication failed" |
| `<user>X-country-us` | "SOCKS5 authentication failed" |

## 5. Other checks

| Check | Result |
|---|---|
| Whitelisted source IP vs this machine's public IP (compared in-process) | **different**, not the same /24, not the same /16 |
| `settings/geo-proxy.db`, opened read-only (`immutable=1`) | 10,500 rows, all `gate.kookeey.info:1000` `http`; DE 2000, ES 1500, VE 1500, RU 1000, UA 1000, DO/EE/GB/IT/MX/MY/PT 500 each; **0** NodeMaven rows |

## 6. The country CSV

[`countries-2026-09-18.csv`](countries-2026-09-18.csv) was built from three calls plus the tree:

```python
res  = GET("locations/countries/", limit=1000, offset=0, connection_type="residential")["results"]
mob  = GET("locations/countries/", limit=1000, offset=0, connection_type="mobile")["results"]
isp  = GET("proxy-capabilities/", product="isp")["locations"]      # [{name, value, quantity}]
tree = GET("locations/all/")                                         # 4.6 MB; kept out of git
# one row per code in res ∪ mob:
#   code, name, residential (availability), mobile (availability),
#   regions, cities (counted in tree), isps (distinct ispCode in tree), isp_static_stock
```

The 4.6 MB tree itself is not committed. Re-fetch it when needed.

## Not done, on purpose

- **No write endpoint** was called: no sub-user, key, webhook, whitelist entry or checkout was
  created, changed or deleted, and no password was regenerated.
- **No traffic was bought**, so nothing was proven about routing: whether bad targeting is refused
  or ignored, what a sticky session does after its lifetime, and how much a Telegram registration
  costs. Those are in [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md).
- **No MTProto dial to Telegram** was made through NodeMaven, for the same reason.
