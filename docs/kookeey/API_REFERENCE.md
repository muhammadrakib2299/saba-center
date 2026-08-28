# kookeey HTTP API

Read from the developer documentation at `https://www.kookeey.net/apidoc` (version
**v2023.12.01**) on 2026-08-28. All **[K]** unless noted.

## Does this project use the API?

**No.** Not one line of this codebase calls kookeey over HTTP. Verified: no HTTP client
anywhere in `app/` targets a proxy provider, and there is no developer-token setting.

That is a deliberate fit, not an oversight. Proxies arrive **already composed inside each
account's sidecar**, written by the registrator; the application's whole job is to substitute
the two account-wide security segments and dial. Nothing needs provisioning, so nothing needs
an API call. See [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md).

This document exists because two endpoints would let the application **detect** the failure
class that broke it, and one would let it **repair** itself. See
[*What we would use it for*](#what-we-would-use-it-for).

## Request format

```text
https://kookeey.com/<method>?accessid=<developer id>&signature=<signature>&ts=<unix seconds>[&…]
```

- **Base URL `https://kookeey.com/`** — note this is *not* the `www.kookeey.net` client area.
- **All methods are HTTP GET.**
- Three parameters are always required: `accessid`, `signature`, `ts`.
- **Rate limit: 10 requests/second per account.**

### Signing

> Concatenate all request parameters, calculate HMAC-SHA1 using the developer token, then
> base64-encode.

- `accessid` = **Developer ID** (account page)
- signing key = **Developer Token** (account page) — secret
- signed string = the request's own parameters **in the same order as the URL**, e.g.
  `u=8851089&ts=1609430400`
- `ts` is Unix seconds; stale timestamps are rejected (`10015`, `10059`, `10045`)

The documented Python form base64-encodes the **hex digest**, not the raw digest — an easy
detail to get wrong:

```python
base64.b64encode(
    hmac.new(token.encode(), params.encode(), hashlib.sha1).hexdigest().encode()
)
```

## Response format

```json
{"success": true, "data": {}, "msg": "Operation successful", "code": 0}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | request status |
| `data` | object | payload |
| `msg` | string | status message |
| `code` | int | result code, `0` = success |

## Endpoints relevant to this integration

Only the security/credential surface is listed; the full doc also covers orders, lines and
static products, which this project does not use.

### `GET /security` — read the security policy

| Parameter | Type | Description |
|---|---|---|
| `u` | int | Developer ID |

```json
{"success":true,"data":{"openauth":1,"openwhiteip":1},"msg":"Operation successful","code":0}
```

| Field | Meaning |
|---|---|
| `openauth` | Credential authentication — `1` enabled, `2` disabled |
| `openwhiteip` | IP-whitelist authentication — `1` enabled, `2` disabled |

**The single most useful call for this project.** `openauth = 2` would reject every dial with
exactly the symptom of a wrong password.

### `GET /resauth` — read the dynamic-extraction credentials

No parameters beyond the mandatory three.

```json
{"success":true,"data":{"authname":"<name>","authpwd":"<pass>"},"msg":"Operation successful","code":0}
```

**Returns the account's current security name and pass** — the two values whose drift caused the
outage. This endpoint could have diagnosed it in one call.

### `GET /chgresauth` — change those credentials

| Parameter | Type | Description |
|---|---|---|
| `n` | string | username, 6–16 alphanumeric |
| `p` | string | password, 8–24 alphanumeric |

Takes effect within 3 minutes. **Destructive**: it invalidates every credential in every
sidecar. Never call it without a plan to re-resolve the whole inventory.

### Others, for completeness

| Endpoint | Purpose |
|---|---|
| `GET /mod?i=<openauth\|openwhiteip>&t=<1\|2>` | Enable/disable an auth mode. Effective within 3 min |
| `GET /auth?n=&p=` | Change the **global line** username/password (distinct from `/chgresauth`) |
| `GET /addwhite?ip=` · `/delwhite?ip=` | Manage the IP whitelist |
| `GET /addreswip?ip=&slock=` | Add a dynamic-extraction whitelist IP |
| `GET /authreswiplink?ip=` | Get a 15-minute IP-verification link |
| `GET /addpacb` · `/delpacb` · `/pacb` | PAC blacklist by domain |

## Error codes worth recognising

The full table has ~70 entries. These are the ones that would explain a failing dial:

| Code | Message | Why it matters here |
|---|---|---|
| `40010` | User/password auth is closed | Credential auth disabled — every dial fails, looks like a bad password |
| `30055` | Authentication Fail. Open the IP Authentication Link under the correct IP | Whitelist mode, unverified source IP |
| `30056` | No available whitelist IP, need to auth your white IP first | Whitelist empty |
| `40019` | IP whitelist cannot be empty | As above |
| `40005` | Insufficient Balance | Account out of funds |
| `40012` / `40041` | No Enough Traffic | Residential allowance exhausted |
| `40034` | UserID and Developer-Token do not match | Wrong `accessid`/token pairing |
| `30054` | Risk IP, rejected by system | Source IP blocked |
| `10059` / `10015` / `10045` | Signature error or timeout / Signature Timeout / Wrong Time | Clock skew or mis-ordered signing string |
| `30063` / `30064` | 6–16 digit account / 8–24 alphanumeric password | Constraints on the security identity |
| `60001` | Frequently Request | Over 10 qps |

Note these are **API** codes. A failing SOCKS5 dial returns none of them — it returns a SOCKS5
authentication failure and nothing else, which is precisely why the outage was so hard to
attribute. The API is the only place kookeey will *say why*.

## What we would use it for

Not implemented, in rough order of value:

1. **`/resauth` as a health check.** Compare kookeey's current security name and pass against
   the configured ones; when they drift, say so in plain words instead of reporting
   `auth_failed` on every account. This turns a three-session investigation into one line.
2. **`/security` in the same check.** Distinguish "credentials are wrong" from
   "credential auth is switched off".
3. **Traffic and expiry**, so the plan running out is visible before it bites [X — the
   endpoint for this was not located; it is likely under *Order*].

All three are **read-only** and would fit behind the existing `check_proxies` job. Adding them
means adding `TGSELL_KOOKEEY_DEVELOPER_ID` and `TGSELL_KOOKEEY_DEVELOPER_TOKEN` — see
[`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md#environment-variables).

## Not verified [X]

The API was **not called** during this investigation — an in-browser signed request was blocked
by tooling policy, and signing from the shell would have put the developer token on a command
line. Everything above is from the documentation, not from observed traffic. Before relying on
it, confirm with one `/security` call:

- whether `https://kookeey.com/` or `https://www.kookeey.com/` is the live host
- whether the signature is over the hex digest (as the Python sample shows) or raw bytes
- the actual `data` shape of `/resauth` on this account
