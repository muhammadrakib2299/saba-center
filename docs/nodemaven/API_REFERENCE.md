# NodeMaven HTTP API (v2)

Read from the OpenAPI 3.0.3 schema at `https://dashboard.nodemaven.com/documentation/v2/`
(title "NodeMaven API", version `v2`, **38 paths, 49 operations, 103 models**), saved verbatim as
[`openapi-v2-2026-09-18.json`](openapi-v2-2026-09-18.json). Every read-only operation that matters
to this project was then **called live on 2026-09-18** with the account's key [V]. Where the live
answer contradicts the schema, the live answer is what is written here. The contradictions are
listed in [Schema vs live](#schema-vs-live).

Nothing that creates, changes, charges or deletes was called. Those operations are documented from
the schema only [K].

## Does this project use it?

**The registrator (`src/`) does not yet** [P]. **TG Sell does, read-only:** `GET /account/` with
the sealed key — the connect dialog's test (2026-11-03) and, since 2026-11-09, the proxy account
card's balance (`balance.traffic_remaining`, the plan, `traffic_allowed` and its reason; kept two
minutes behind `GET /proxy-provider/accounts`, `services/provider_accounts.py`). *Check gateway*
dials once through `gate.nodemaven.com` with the stored login. With a `ProxySpec` adapter, three
operations would carry the registrator's whole integration too (see
[`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md)):

| Operation | Why |
|---|---|
| `GET /account/` | **The Connect button and the pre-run gate.** One call proves the key and answers "can this account send traffic right now?" |
| `GET /users/me` | Fetches the gateway login (username and password) with the key. It is the `RESAUTH` capability |
| `GET /locations/countries/` | The per-country catalogue (`COUNTRIES`) |

## Base URL [V]

```text
https://api.nodemaven.com/api/v2/base/<path>
```

| URL | Result |
|---|---|
| `https://api.nodemaven.com/api/v2/base/…` | ✅ works. This is the host the Postman article uses [K] |
| `https://dashboard.nodemaven.com/api/v2/base/…` | ✅ works; same backend, same answers |
| `https://api.nodemaven.com/v2/base/…` | ❌ **404 (nginx HTML)**. This is the URL the Swagger page's own description gives. It is wrong |
| `https://api.nodemaven.com/api/v1/base/…` | exists: the **legacy v1 API**, with a different error shape (`{"detail":"Invalid API Key","code":"authentication_failed"}`, HTTP 403) |

All paths end in `/` where the schema says so. Keep the trailing slash exactly as listed; the
schema is inconsistent (`/api-keys` has none, `/account/` has one).

## Authentication [V]

```http
Authorization: x-api-key <API token>
```

| Header sent | Result with a fake key |
|---|---|
| `Authorization: x-api-key <key>` | parsed → `401 invalid_api_key` ✅ the documented form |
| `Authorization: Bearer <key>` | parsed → `401 invalid_api_key` (the schema also declares a `JWT` scheme) |
| `x-api-key: <key>` (its own header) | **ignored** → `401 authentication_required` |
| `Authorization: <key>` (bare) | **ignored** → `401 authentication_required` |

- The key is the **API token** on Profile → API Key. It is a JWT, and its `exp` claim is **not
  enforced**: a token whose `exp` passed two months ago still authenticates. See
  [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md#the-api-key-v).
- **A logged-in dashboard session is not enough.** The schema lists `cookieAuth` on every
  operation, but a browser session got `403 permission_denied` on every v2 operation except
  `notifications/`. Use the key.
- **Sub-keys** (`/api-keys`) are additional keys with a name and an optional expiry. The schema
  gives them no scopes [K], so treat a sub-key as exactly as powerful as the main key [?]. Their
  value is that each can be revoked on its own. See [`SECURITY.md`](SECURITY.md).
- Content types accepted on writes: `application/json`, `application/x-www-form-urlencoded`,
  `multipart/form-data`.

## Responses and errors

Two generations of views coexist, and they fail differently [K][V]. A client has to read both.

### The unified envelope (newer views)

Used by Account, API Keys, Checkout, Proxy Capabilities, Proxy Checks, `users/me`, and Webhooks.

```json
{"error": {"code": "invalid_api_key", "message": "The API key is invalid, expired, or revoked.", "retryable": false}}
```

| Field | Type | Notes |
|---|---|---|
| `error.code` | string | one of the codes below |
| `error.message` | string | human-readable |
| `error.retryable` | bool | trust it |
| `error.retry_after` | int, optional | seconds; only on `rate_limited` |
| `error.details` | array, optional | `[{"field": "config.ttl_seconds", "issue": "Required when session_mode is 'sticky'."}]` on `validation_error` |

`error.code` values [K]: `authentication_required`, `checkout_failed`, `internal_error`,
`invalid_api_key`, `invalid_product`, `invalid_url`, `isp_proxy_not_found`,
`location_not_available`, `malformed_request`, `method_not_allowed`, `not_found`,
`permission_denied`, `proxy_credentials_forbidden`, `rate_limited`, `service_unavailable`,
`statistics_unavailable`, `sub_keys_limit_reached`, `subscription_inactive`,
`unknown_event_type`, `unsupported_configuration`, `validation_error`, `webhook_limit_reached`,
`webhook_not_found`.

Observed live:

| HTTP | `code` | When |
|---|---|---|
| 401 | `authentication_required` | no `Authorization` header, or a form the server does not parse |
| 401 | `invalid_api_key` | wrong, revoked or garbage key |
| 403 | `permission_denied` | dashboard cookie session instead of a key |
| 403 | `proxy_credentials_forbidden` | `proxy-checks/location` with credentials this key does not own |
| 422 | `validation_error` | e.g. `sticky` without `ttl_seconds` |

### The legacy shapes (older views)

Used by Sub-Users, Locations, Statistics, Whitelist, LLM, and the `v1` API.

| Shape | Seen on |
|---|---|
| `{"detail": "You do not have permission to perform this action."}` | 403 / 404 |
| `{"errors": {"country__code": "This field is required."}}` | 400 validation (locations, sub-users) |
| `{"error": "Difference between start and end dates should be 30 days max"}` | 400 (statistics, whitelist) and 500 |
| `{"success": true, "payload": …, "errors": {}, "description": "…"}` | the **success** wrapper of sub-users and notifications |

```python
def nodemaven_error(resp):
    """(code, message) from either envelope."""
    try:
        body = resp.json()
    except ValueError:
        return "http_%d" % resp.status_code, resp.text[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return err.get("code") or "error", err.get("message") or ""
    if isinstance(err, str):
        return "error", err
    if isinstance(body, dict) and "detail" in body:
        return body.get("code") or "detail", body["detail"]
    if isinstance(body, dict) and "errors" in body:
        return "validation_error", str(body["errors"])
    return "http_%d" % resp.status_code, str(body)[:200]
```

### Rate limits [X]

Unknown. The code `rate_limited` exists, with `retry_after` in seconds, but no figure is
published anywhere in the schema or help centre. No limit was hit at the ~60 calls made while
writing this document. Honour `retry_after` if it appears.

## Operation index

✅ = called live 2026-09-18. 📄 = schema only (writes are never called in an investigation).

| Tag | Method and path | Purpose | |
|---|---|---|---|
| Account | `GET /account/` | Can I send traffic right now? | ✅ |
| Account | `GET /account/balance/` | Traffic left, in bytes (cheap; "poll in a loop") | ✅ |
| Users | `GET /users/me` | Gateway login plus traffic and subscription | ✅ |
| Sub-Users | `GET /sub-users/` | List proxy users (main + sub) | ✅ |
| Sub-Users | `POST /sub-users/` | Create a sub-user | 📄 |
| Sub-Users | `PUT /sub-users/` | Update a sub-user | 📄 |
| Sub-Users | `DELETE /sub-users/?id=` | Delete a sub-user | 📄 |
| Sub-Users | `POST /sub-users/reset/usage` | Reset sub-users' traffic counters | 📄 |
| Proxy Capabilities | `GET /proxy-capabilities/?product=` | Valid configuration surface per product | ✅ |
| Proxy Checks | `POST /proxy-checks/location` | Dry-run a credential and verify its exit location | ✅ |
| Locations | `GET /locations/countries/` | Countries | ✅ |
| Locations | `GET /locations/regions/` | Regions of a country | ✅ |
| Locations | `GET /locations/cities/` | Cities | ✅ |
| Locations | `GET /locations/isps/` | ISPs | ✅ |
| Locations | `GET /locations/isps/regions/` · `/isps/cities/` | ISPs grouped by region / city | 📄 |
| Locations | `GET /locations/zipcodes/` | ZIP codes | ✅ |
| Locations | `GET /locations/zipcodes/regions/` · `/zipcodes/cities/` | ZIPs grouped | 📄 |
| Locations | `GET /locations/all/` | The whole tree, 4.6 MB (Swagger stub: `/locations/all-doc/`) | ✅ |
| Statistics | `GET /statistics/data/` | Bytes per interval | ✅ |
| Statistics | `GET /statistics/requests/` | Requests per interval | ✅ |
| Statistics | `GET /statistics/domains/` | Top domains | ✅ |
| Whitelist | `GET /whitelist/ips` | List whitelisted IPs | ✅ |
| Whitelist | `POST /whitelist/ip/upsert` | Create or update one | 📄 |
| Whitelist | `GET /whitelist/ip/{id}` · `DELETE /whitelist/ip/{id}` | Read / delete one | 📄 |
| API Keys | `GET /api-keys` | List sub-keys | ✅ |
| API Keys | `POST /api-keys` | Mint a sub-key (secret shown once) | 📄 |
| API Keys | `GET /api-keys/{id}` · `DELETE /api-keys/{id}` | Read / revoke one | 📄 |
| API Keys | `POST /api-keys/revoke-all` | Revoke every sub-key | 📄 |
| Webhooks | `GET /webhooks` | List | ✅ |
| Webhooks | `GET /webhooks/event-types` | Event catalogue | ✅ |
| Webhooks | `POST /webhooks` · `GET/PUT/DELETE /webhooks/{id}` · `POST /webhooks/{id}/rotate-secret` | Manage | 📄 |
| Checkout | `GET /products` | Purchasable catalogue with prices | ✅ |
| Checkout | `POST /checkout-sessions` · `GET /checkout-sessions/{id}` | Hosted checkout; poll it | 📄 |
| notifications | `GET /notifications/` · `DELETE /notifications/{id}` | Unread notifications / mark read | ✅ (GET) |
| LLM | `POST /llm/submit/` · `GET /llm/results/{id}/` · `GET /llm/balance/` | An unrelated product (ChatGPT/Gemini/Perplexity "GEO" queries) | — |

---

## Account

### `GET /account/` [V]

"Can I send traffic right now?" Returns `traffic_allowed` and the **first** failing reason, in the
priority order `account_inactive` → `subscription_expired` → `subscription_inactive` →
`traffic_limit_reached` → `ok` [K].

```json
{
  "traffic_allowed": false,
  "reason_code": "traffic_limit_reached",
  "reason": "Traffic limit reached. Top up or raise the limit.",
  "subscription": {"status": "unknown", "plan_name": "", "enabled": true, "valid_until": null},
  "restrictions": [],
  "balance": {"traffic_remaining": -18671428, "updated_at": "2026-07-23T09:02:27Z"}
}
```

That was the live answer on 2026-09-18, when this account had no subscription and was overdrawn;
since the **Start** subscription (2026-10-19) `traffic_allowed` is `true` and 3.14 GB remains
(see [`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md#1-account-and-subscription)).
The shape of the fields is unchanged — this is kept as an example of the `traffic_allowed: false`
case. `subscription.status` is `"unknown"` on a pay-as-you-go account. `restrictions` is
`[{code, detail}]`. The possible codes are not enumerated [X].

**This is the single most useful call for this project.** It is the Connect button (a 200 proves
the key) and the pre-run gate (`traffic_allowed`) in one.

### `GET /account/balance/` [V]

```json
{"traffic_remaining": -18671428, "updated_at": "2026-07-23T09:02:27Z"}
```

- `traffic_remaining` is in **bytes**: "`traffic_state.data + traffic_state.bonus_data`" [K].
  **It can be negative** [V].
- `updated_at` is when metering last moved, not when you asked.
- NodeMaven calls it "cheap, poll in a loop". The account endpoints answered in 380–1200 ms from
  this machine (`/account/` and `/users/me`, timed from the shell).

## Users

### `GET /users/me` [V]

```json
{
  "proxy_username": "<24 chars>",
  "proxy_password": "<10 chars>",
  "email": "<login e-mail>",
  "data": -18671428,
  "subscription_status": "None",
  "is_traffic_frozen": "No"
}
```

- **This is the gateway login.** It is the `RESAUTH` equivalent of Kookeey's `/resauth`: an
  account holding only the API key can build proxies.
- `data` is the same figure as `traffic_remaining`.
- `subscription_status` and `is_traffic_frozen` are **strings**: `"None"` and `"No"`, not
  `null` and `false`.

## Sub-users

A sub-user is an extra proxy **username + password** under the same account and traffic pool,
optionally capped [K].

### `GET /sub-users/` [V]

Query: `page`, `per_page` (optional; without them everything comes back), `id` (uuid).

```json
{
  "success": true,
  "payload": [
    {"id": "<uuid>", "proxy_username": "…", "proxy_password": "…", "is_default_user": true,
     "is_traffic_limited": false, "used_traffic": null, "traffic_limit": null}
  ],
  "errors": {},
  "description": "Get subuser"
}
```

The main user appears as `is_default_user: true`. `errors` is `{}` live; the schema says it is an
array.

### `POST /sub-users/` [K]

| Field | Rule |
|---|---|
| `proxy_username`* | 9–100 characters, `^[a-zA-Z0-9_]*$`, unique across NodeMaven ("Username already exists") |
| `proxy_password`* | 9–100 characters, `^[a-zA-Z0-9_]*$` |
| `is_traffic_limited` | bool, default false |
| `traffic_limit` | bytes. The dashboard asks in GB |

Returns `{"success", "payload": {…one sub-user…}, "errors", "description"}`. A 400 with
`"You don't have permission to create sub users"` means the feature is off. This account has it on.

### `PUT /sub-users/` [K]

Body: `id`* plus any of `proxy_username`, `proxy_password`, `is_traffic_limited`,
`traffic_limit`, `used_traffic`, or `traffic_limit_increment_bytes`. The last is a signed delta and
is mutually exclusive with `traffic_limit`. `used_traffic` can only be **reduced** ("SubUser usage
can be only reduced").

> Changing a user's `proxy_password` kills every proxy string built on it [K].

### `DELETE /sub-users/?id=<uuid>` · `POST /sub-users/reset/usage` [K]

`DELETE` returns 204. The main user cannot be deleted ("You can't delete your main user"). Reset
takes `{"ids": [uuid, …]}`; the default user cannot be reset.

## Proxy capabilities

### `GET /proxy-capabilities/?product=residential|mobile|isp` [V]

`residential` and `mobile` answer identically:

```json
{"product": "residential", "protocols": ["http", "socks5"],
 "session_modes": ["rotating", "sticky", "no_rotation"],
 "targeting_levels": ["country", "region", "city", "isp", "zipcode"],
 "ttl_seconds": {"min": 60, "max": 864000}}
```

> **`ttl_seconds.max` is wrong for the gateway.** The gateway rejects any `-ttl-` over 86400 s
> (24 h) [V]. See [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md#ttl-the-trap).

`isp`:

```json
{"product": "isp", "protocols": ["http", "socks5"],
 "plans": [{"id": "bd9151c0-4fee-45e1-ad86-129d025019fa", "duration_days": 30, "name": "30 Days", "description": ""},
           {"id": "42228889-498f-4367-a482-fe42c89f983c", "duration_days": 90, "name": "90 Days", "description": ""}],
 "locations": [{"name": "United States", "value": "us", "quantity": 6203}, "…9 countries…"]}
```

An unknown or missing `product` returns `422 invalid_product` [K].

## Proxy checks

### `POST /proxy-checks/location` [V]

NodeMaven dials the credential **from its side** and reports the exit.

```json
{
  "credentials": {"username": "<proxy_username>", "password": "<proxy_password>"},
  "config": {
    "proxy_type": "residential",
    "protocol": "http",
    "session_mode": "sticky",
    "ttl_seconds": 3600,
    "targeting": {"country": "us", "region": "", "city": "", "isp": "", "zipcode": ""}
  },
  "timeout_seconds": 20
}
```

- `proxy_type`* is `residential`, `mobile` or `isp`. `protocol` is `http` or `socks5`.
  `session_mode` is `rotating`, `sticky` or `no_rotation`.
- **`ttl_seconds` is required when `session_mode` is `sticky`** →
  `422 validation_error`, with `details: [{"field": "config.ttl_seconds", …}]` [V].
- `credentials.username` is the **base** username. The API builds the targeting from `config`.
- **Only credentials this key owns** (the main user or its sub-users). Anything else →
  `403 proxy_credentials_forbidden` [V].
- Targeting values are not validated here either: `region: "bavaria"` was accepted, although the
  German regions list has `bayern` [V].

Response. Every live call returned this, because the account has no traffic:

```json
{"status": "failed", "exit_ip": null, "observed": null, "location_match": false,
 "mismatched": [], "isp": null, "proxy_type": "residential", "latency_ms": null,
 "checked_at": "2026-09-18T12:00:16Z",
 "error_code": "upstream_error", "error_message": "Probe host returned HTTP 402"}
```

On success `status` is `ok` only when **every** supplied targeting level matches.
`observed` = `{country, region, city, zip, isp}`, and `mismatched` =
`[{level, expected, observed}]` [K]. Latency is 640–1350 ms per call.

**Why it matters:** this proves "credential + targeting → exit country" without spending a
Telegram attempt, and without the project's own two geolocation services. It is a candidate for a
NodeMaven `check()` once the account has traffic.

## Locations

Full treatment, including code formats and the characters that break parsers, is in
[`LOCATIONS.md`](LOCATIONS.md).

| Operation | Required | Optional | Rows (live) |
|---|---|---|---|
| `GET /locations/countries/` | — | `limit` (≤1000, default 50), `offset`, `name`, `code`, `connection_type` (`residential`\|`mobile`), `ipv4_only` | `{code, name, availability}` |
| `GET /locations/regions/` | `country__code` | `limit`, `offset`, `name`, `code`, `connection_type`, `ipv4_only` | `{code, name, availability, country}` |
| `GET /locations/cities/` | `country__code` | + `region__code` | `{code, name, availability, country, region}` |
| `GET /locations/isps/` | `country__code`, `limit` (1–1000), `offset` | `region__code`, `city__code`, `name`, `code`, … | `{country, region, city, isps: [{code, name, effective_availability}]}` |
| `GET /locations/zipcodes/` | `country__code` | `region__code`, `city__code`, `zip`, … | `{zip, availability, country, region, city}` |
| `GET /locations/isps/regions/` · `/isps/cities/` · `/zipcodes/regions/` · `/zipcodes/cities/` | `country__code` | `limit` (SQL window ≤1000), `offset`, `connection_type` | grouped (schema) |
| `GET /locations/all/` | — | — | `[{countryCode, regions: [{regionCode, cities: [{cityCode, isps: [{ispCode}]}]}]}]` |

- **Paginated lists return only `{"results": […]}`.** There is no `count`, `next` or `previous`.
  Page by `offset` until a short page comes back.
- **`availability`**, not the schema's `effective_availability`, on countries, regions, cities and
  zipcodes. The ISP endpoint does use `effective_availability`.
- Missing `country__code` → `400 {"errors": {"country__code": "This field is required."}}`.
- `/locations/all/` is 4,600,077 bytes, took 2.9–4.8 s, and **ignores `connection_type`**.

## Statistics

`GET /statistics/data/` · `/statistics/requests/` · `/statistics/domains/`

| Parameter | Notes |
|---|---|
| `proxy_username`* | the **base** proxy username (main or sub-user). Required, although the dashboard shows "All users" |
| `period` | `today` \| `hours24`. Alternative to `start`/`end` |
| `start`, `end` | **`dd-mm-yyyy`** (e.g. `01-07-2026`); at most **30 days** apart |
| `timezone` | default `UTC` |
| `request_source` | `proxy` \| `browser` (the Scraping Browser) |
| `granularity` | `hour` \| `day`. Hourly only within the recent retention window [K] |
| `limit` | *domains only.* Default **10**, max **100**. **Anything over 100 silently becomes 10** [V] |

Live shapes [V]:

```json
// data / requests, period=hours24: 24 points, newest first
{"labels": ["2026-09-18 12:00:00", "…", "2026-09-17 13:00:00"], "data": [0, "…"]}

// data / requests, start..end: one point per day, newest first, dots in the date
{"labels": ["2026.07.30", "…"], "data": [0, "…"]}

// domains: arrays, not objects; ascending by bytes
{"data": [["media.tenor.com", 4, 991631], "…", ["151.101.195.8", 4, 171930665]]}
```

`data` series are bytes and `requests` series are counts. A range over 30 days →
`400 {"error": "Difference between start and end dates should be 30 days max"}`.

## Whitelist

### `GET /whitelist/ips` [V]

Query: `page`, `page_size` (default 5, max 100) [K]. Live row, with the IP masked:

```json
{"results": [{
  "id": "<uuid>", "ip": "37.111.x.x", "name": "My",
  "ports": [{"port": 8082, "sid": ""}],
  "country_code": "de", "region_code": null, "city_code": null, "isp_code": null,
  "type": "mobile", "protocol": "http", "quality_filter_enabled": true,
  "sticky": false, "ttl": 0, "number_of_proxies": 1, "is_duplicated": false,
  "user_id": "<uuid>", "created": "2026-07-20T14:12:47Z", "updated": "2026-07-20T14:51:46Z"
}]}
```

### `POST /whitelist/ip/upsert` [K]

`ip`* and `ports_count`* are required. Optional: `id` (to update), `name`, `sticky`, `ttl`
(seconds), `protocol` (`HTTP` \| `SOCKS5`: **upper case here**, lower case in responses),
`type` (`residential` \| `mobile`), `quality_filter_enabled`, `country`, `region`, `city`, `isp`.
It returns 201 on create and 200 on update, with `{"message": "…"}`.

Errors are `400 {"error": …}`: "IP is already whitelisted.", "All ports of 1000 are used.",
"No available ports.", "Country must be specified if region is provided.", "Region must be
specified if city is provided.", and "Country/Region/City/ISP does not exist." The last shows that
this endpoint, unlike the gateway, **does** validate location codes.

`GET/DELETE /whitelist/ip/{id}`: read or delete one.

## API keys [K] (list [V])

| Operation | Body / result |
|---|---|
| `GET /api-keys` | live: a **bare array** (`[]` here). Schema: `{"results": [{id, name, enabled, expires_at, created_at}]}` |
| `POST /api-keys` | `{name*, expires_at?}` → 201 `{id, name, secret, enabled, expires_at, created_at}`. **`secret` is shown once.** 409 `sub_keys_limit_reached` |
| `GET /api-keys/{id}` | one sub-key, without its secret |
| `DELETE /api-keys/{id}` | 204. Soft delete |
| `POST /api-keys/revoke-all` | `{"revoked": n}` |

## Webhooks [K] (list and event types [V])

`POST /webhooks` takes `{url* (≤500), events* [..], description?, enabled?}` and returns
`secret`. `rotate-secret` issues a new one. `409 webhook_limit_reached`,
`422 invalid_url | unknown_event_type`. Each webhook reports
`last_delivery: {at, status: success|failed, response_code}`.

**Event types, live:**

| Type | Category | Description (NodeMaven's) |
|---|---|---|
| `traffic.low` | traffic | Remaining traffic is running low |
| `traffic.exhausted` | traffic | Remaining traffic has reached zero; proxy requests are rejected until topped up |
| `traffic.freeze_reminder` | traffic | The subscription will expire soon; traffic will be frozen unless renewed |
| `traffic.frozen` | traffic | The subscription has expired; traffic is frozen and proxy access is blocked |
| `isp.subscription_expiry_reminder` | isp | An ISP subscription expires soon |
| `isp.subscription_expired` | isp | An ISP subscription has expired |
| `payment.failed` | payment | A payment attempt failed |
| `subuser.traffic_exhausted` | subuser | A sub-user has used all of its allocated traffic |

The delivery payload format and the signature scheme are **not documented** [X]. A desktop app
behind NAT cannot receive webhooks anyway. Polling `GET /account/` is the equivalent here.

## Checkout [K] (products [V])

`GET /products` lists `traffic[]`, `subscriptions[]` and `isp{}` with prices. The full table is in
[`PRICING_AND_BILLING.md`](PRICING_AND_BILLING.md).

`POST /checkout-sessions` takes `{type: traffic|subscription|isp, id, config?, payment_method:
card|crypto|russia-card|yoomoney, coupon?, billing: {country*, account_type?}}` and returns
`{id, status, product, amount, currency, vat, total, payment_url, expires_at, created_at}`. It
**starts a payment**, and the submitted billing country is saved onto the profile [K]. For ISP,
`config = {country*, quantity* (1–100), duration_days*, protocol}`. Poll with
`GET /checkout-sessions/{id}`. **Never automate this without an explicit decision**: it spends money.

## Notifications [V]

`GET /notifications/` → `{"success": true, "payload": {"notifications": [], "total": 0}, "errors": {},
"description": "Found 0 unread notifications"}`. `DELETE /notifications/{id}` marks one read.

## Outside the v2 API

### Status page (public) [V]

```text
GET https://status.nodemaven.com/api/v1/summary
{"page_title":"NodeMaven","page_url":"https://status.nodemaven.com/",
 "ongoing_incidents":[],"in_progress_maintenances":[],"scheduled_maintenances":[]}
```

No auth. It is worth reading when every dial fails at once.

### Dashboard-internal endpoints (cookie session only; not for integration) [V]

The dashboard SPA calls its own `v1` endpoints. They are listed so nobody mistakes them for the API.

| Path | What it returns |
|---|---|
| `/api/v1/user/settings` | feature flags; see [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md#feature-flags-v) |
| `/api/v1/user/settings/proxy` | gateway domain, ports, session-lifetime bounds, filter levels |
| `/api/v1/user/sub-user` | proxy users (uses `allocated_traffic` where v2 says `traffic_limit`) |
| `/api/v1/user/plans-info`, `/plans-info/current` | plan info; `{"traffic": <bytes>}`, the header's "Traffic left" |
| `/api/v1/locations/dropdown/{country,region,city,isp}` | location pickers (`{name, value, availability}`) |
| `/api/v1/isp`, `/api/v1/isp/info`, `/api/v1/isp/prices` | **owned ISP proxies** (no v2 equivalent), stock, prices |
| `/api/v1/statistics/{data,requests,domains}`, `/api/v1/base/notifications/` | charts |
| `/api/v1/whitelist/ip/upsert` | whitelist writes |

Owned **static ISP proxies can only be listed through `/api/v1/isp`**, which needs the dashboard
session. v2 has no such endpoint, so a `LINES` capability is not available to an API-key client
[V][?].

## Schema vs live

Fourteen places where the published schema or description is wrong or silent. All [V] on
2026-09-18:

| # | Schema / docs say | Live |
|---|---|---|
| 1 | Base URL `https://api.nodemaven.com/v2/base/…` | 404. It is `…/api/v2/base/…` |
| 2 | `cookieAuth` accepted on every operation | a logged-in session gets 403 everywhere except `notifications/` |
| 3 | the API token is a JWT with a 30-minute `exp` | `exp` is ignored; a two-month-old token authenticates |
| 4 | `ttl_seconds.max = 864000` | the gateway rejects TTL > 86400 s |
| 5 | location rows carry `effective_availability` | countries, regions, cities and zipcodes carry `availability` (ISPs do use `effective_availability`) |
| 6 | location lists are paginated | only `{"results": […]}`; no `count` or `next` |
| 7 | `GET /api-keys` → `{"results": […]}` | a bare array |
| 8 | domains rows `{domain_name, requests, data}` | arrays `[domain, requests, bytes]`, ascending by bytes |
| 9 | domains `limit` unbounded | default 10, max 100; **>100 silently becomes 10** |
| 10 | one label format | hourly `YYYY-MM-DD HH:MM:SS`, daily `YYYY.MM.DD`; newest first |
| 11 | sub-users `errors` is an array | `{}` |
| 12 | `traffic_remaining` "in bytes" | can be **negative** |
| 13 | whitelist `ports` untyped | `[{"port": 8082, "sid": ""}]` |
| 14 | `locations/all/` honours `connection_type` | ignored: identical body for residential and mobile |

Also outside the schema: the account setting `https_port: 9443` points at a port no gateway
listens on.

## A minimal read-only client

For reference only; nothing in `src/` does this yet. Matches the calls verified above.

```python
import requests

BASE = "https://api.nodemaven.com/api/v2/base/"


class NodeMavenAPI:
    def __init__(self, api_key: str, timeout: float = 20.0):
        self._s = requests.Session()
        self._s.headers.update({"Authorization": "x-api-key " + api_key,
                                "Accept": "application/json"})
        self._timeout = timeout

    def _get(self, path: str, **params):
        r = self._s.get(BASE + path, params=params or None, timeout=self._timeout)
        if r.status_code != 200:
            code, msg = nodemaven_error(r)       # see "Responses and errors"
            raise RuntimeError("NodeMaven %s: %s (HTTP %d)" % (code, msg, r.status_code))
        return r.json()

    def account(self):                 # the Connect button and the pre-run gate
        return self._get("account/")

    def gateway_login(self):           # RESAUTH: (proxy_username, proxy_password)
        me = self._get("users/me")
        return me["proxy_username"], me["proxy_password"]

    def countries(self, connection_type: str = "residential"):
        return self._get("locations/countries/", limit=1000, offset=0,
                         connection_type=connection_type)["results"]
```

Never log `gateway_login()`'s return value, the key, or a composed proxy URL. See
[`SECURITY.md`](SECURITY.md).
