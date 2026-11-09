# kookeey HTTP API

Read from the developer documentation at `https://www.kookeey.net/apidoc` (version
**v2023.12.01**) on 2026-08-28. All **[K]** unless noted.

## Does this project use the API?

**Yes — read-only, for the balance, since 2026-11-09.** `services/provider_accounts.py` calls
two methods with the developer ID and token the operator enters in the connect dialog (sealed
in the vault): `GET /package?t=2` for the residential traffic left and bought, the plan and its
expiry, and `GET /info` for the money on the account (both under *Endpoints* below). They feed
the proxy account card on Connects → Proxy (`GET /proxy-provider/accounts`, kept two minutes).
Without the developer token the card says so and nothing is called. Nothing is provisioned or
changed through the API.

Dialling never needed it, and still does not. Proxies arrive **already composed inside each
account's sidecar**, written by the registrator; the application substitutes the two
account-wide security segments and dials. See [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md). The two
endpoints that would let the application **detect** a credential drift, and the one that would
let it **repair** itself, are still unused — see
[*What we would use it for*](#what-we-would-use-it-for).

## Request format

```text
https://kookeey.com/<method>?accessid=<developer id>&signature=<signature>&ts=<unix seconds>[&…]
```

- **Base URL** — the English documentation says `https://kookeey.com/`, the Chinese
  `https://www.kookeey.com/clientapi/`, and the examples use a third spelling; none is the
  `www.kookeey.net` client area. The app tries `https://www.kookeey.com/clientapi/`,
  `https://kookeey.com/clientapi/` and `https://kookeey.com/` in that order and keeps, for the
  process, the first that answers with kookeey's envelope (`provider_accounts.KOOKEEY_BASES`).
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

That form reproduces the documentation's own worked example — key `1234567ABCDEFG` over
`g=433&ts=1609430400` gives `ZDQyNmExY2FiOWZhNDdiMjAzNTYyYmFhZDZmMWIyNzM4N2FjM2JmMA==` — so the
hex-digest reading is the right one (`provider_accounts.sign`, pinned by
`tests/test_proxy_accounts_show_their_balance.py`). The app signs the method's own parameters in
URL order with `ts` last, then appends `accessid` and `signature` to the query — which are not
part of the signed string.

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

The two balance reads the app makes, then the security/credential surface; the full doc also
covers orders, lines and static products, which this project does not use.

### `GET /package?t=2` — traffic left and the plan

`u=<developer id>&t=2` (residential). Read for the card every two minutes. The fields it uses:

| Field | Meaning | On the card |
|---|---|---|
| `traffic_left` | GB left on the package (decimal; the app keeps bytes × 10⁹) | the figure — `1.58 GB`; red at zero, amber under 200 MB |
| `traffic_total` | GB bought | *of 2.00 GB*, and the bar under the figure |
| `expire_time` | Unix seconds | *21 days left* · *expired* in the plan chip |
| `package.name` | the plan | the plan chip |

Zero left, or an expired package, reads as *Traffic blocked*. A refusal — a non-zero `code`,
`10059 Signature error` or `40034 UserID and Developer-Token do not match` — is shown on the card
as kookeey's own message; nothing is guessed from it.

### `GET /info` — the balance

`u=<developer id>`. `balance` is in **fen** (hundredths of a yuan; shown as `¥1.76`), `uncount`
the amount not yet billed. The card's *Funds* chip — and its headline when `/package` gives no
traffic figure.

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
3. ~~**Traffic and expiry**, so the plan running out is visible before it bites~~ — **done
   2026-11-09**: `/package?t=2` and `/info`, on the proxy account card.

The first two are **read-only** as well and would sit beside the balance read. The developer ID
and token are no longer a setting to add: the connect dialog takes them (*Edit* on the card)
and seals them in the vault.

## Not verified [X]

The first live read happened on **2026-11-09 at 01:27 UTC**, from the app on the operator's
machine with the sealed developer token (`provider_accounts.read` logged for kookeey, no
`read_failed`). It settled what two sessions had only read about:

- **`https://www.kookeey.com/clientapi/` is the live host** — the first spelling the app
  tries; the other two were never needed;
- `/package?t=2` and `/info` both answered HTTP 200 with kookeey's envelope on this account,
  so the signature over the **hex digest** is right against the real API, not only against
  the documentation's worked example (see *Signing*);
- the field names the card reads are the ones kookeey sends.

Still open: the actual `data` shape of `/resauth` on this account (unused), and whether the
other two base spellings answer at all. A host or signing fault would show on the card as
kookeey's own message — `10059 Signature error` and the like — never as a blank.
