# Troubleshooting

Symptom → cause → fix. Entry 1 is the state the account is in **today**. Read it before assuming
anything else.

The three gateway failures look alike in logs and mean completely different things. Tell them apart
first:

| Transport | **Out of traffic** | **Credentials rejected** | **Nothing listening** |
|---|---|---|---|
| HTTP | `402 Payment Required` (empty body); `CONNECT` → "Tunnel connection failed: 402" | `407 Proxy Authentication Required`, `Proxy-Authenticate: Basic realm="Invalid credentials"` | connection refused / timeout |
| SOCKS5 | auth **succeeds**, then CONNECT reply `0x02` "Connection not allowed by ruleset" | RFC 1929 status 1: "SOCKS5 authentication failed" / curl "User was rejected … (1 1)" | connection refused / timeout |

All six were observed live on 2026-09-18 [V].

---

## 1. Every dial fails with 402 (HTTP) or `0x02` (SOCKS5)

**Cause.** The account has no traffic. On 2026-09-18 it sits at **−18,671,428 bytes** and
`GET /account/` answers `traffic_allowed: false`, `reason_code: "traffic_limit_reached"` [V].

The credentials are fine: authentication *passed*, and that is why the answer is 402 and not 407.

**Diagnose in one call:**

```bash
python - <<'PY'
import requests
key = open("key.txt").read().strip()          # never paste the key on a command line
r = requests.get("https://api.nodemaven.com/api/v2/base/account/",
                 headers={"Authorization": "x-api-key " + key}, timeout=20)
a = r.json()
print(r.status_code, a.get("traffic_allowed"), a.get("reason_code"),
      a.get("balance", {}).get("traffic_remaining"))
PY
```

**Fix.** Buy traffic (dashboard → Add traffic). The purchase must first cover the **negative
balance**. See [`PRICING_AND_BILLING.md`](PRICING_AND_BILLING.md). Nothing in the project needs to
change.

Other `reason_code`s from the same call [K]: `account_inactive`, `subscription_expired`,
`subscription_inactive`: renew in Billing.

---

## 2. A run keeps drawing new exits and calls them all "unreachable"

**Cause.** Entry 1, seen through `_verify_exit`. `_exit_report` turns the gateway's 402 or `0x02`
into "no reading". The direct call works, so the verdict is `EXIT_UNREACHABLE`. The exit gets a
strike, the next is drawn, and it fails the same way [P]. Every row burns its scan time and nothing
says "out of traffic".

**Fix.** Now: check `GET /account/` (entry 1) before a run. Properly: the pre-run gate and the
402 / `0x02` classification in [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md) sections 3 and 5.

---

## 3. Every exit fails with 407 / SOCKS5 authentication failed

Authentication itself failed. There are three causes, from most to least likely.

### a. The proxy password was changed

"Changing the proxy password will stop all proxies generated previously from working" [K]. This is
the NodeMaven version of the 2026-08-27 Kookeey outage. It is **total and sudden**: every stored
exit and every sidecar at once.

**Diagnose.** Fetch the live login with the key (`GET /users/me`). Compare the password's **length
and first/last character** with what is stored. Never print either password in full.

**Fix.** Update the stored password on the provider account (or leave it blank so it is re-fetched).
Existing pool rows carry the old password in `PASSWORD`: delete and re-stock them. Sidecars keep
only a placeholder once the scrub in [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md#4-sidecars-and-reopening)
exists. Until then they carry the dead password, and reopen needs the fix too.

### b. The username was malformed

The gateway checks some segments at auth time and rejects a bad one **exactly like a wrong
password** [V]:

| Segment | Rejected examples | Accepted |
|---|---|---|
| `-ttl-` | `90` (no unit), `59s`, `0s`, `25h`, `86401s`, `864000s`, `1d`, `90S` | `60s` … `86400s`, `1m`, `30m`, `1h30m`, `24h` |
| `-type-` | `isp` | `mobile`, `residential` |
| `-filter-` | `none`, `extreme` | `low`, `medium`, `high` |
| `-speed-` | `medium`, `xyz` | `fast` (and `slow`) |
| `-zip-` | a ZIP with no `-country-` | `-country-us-zip-10001` |

**Diagnose.** Dial the **bare** username (no segments) with the same password. If that gives 402 or
connects, the password is fine and a segment is the fault. Add segments back one at a time.

### c. The username itself is wrong

The base username was mistyped, a sub-user was deleted or renamed, or the account's main username
changed (it appears to be derived from the login e-mail [?]).

**Diagnose.** `GET /sub-users/` lists every valid base username for this key.

---

## 4. It dials, but from the wrong country (or not the region asked for)

| Cause | Check |
|---|---|
| The **country code** is not one NodeMaven routes (`uk` instead of `gb`, upper case, a typo). The gateway does **not** validate targeting at auth, so a bad code authenticates fine [V]. What it does with traffic is unknown [X] | use codes from `GET /locations/countries/` only, lowercase |
| A **region** code that exists in another spelling (`bavaria` vs `bayern`) | read codes from `GET /locations/regions/`, never hand-type them ([`LOCATIONS.md`](LOCATIONS.md#region-codes-are-geoip-names-with-duplicates)) |
| **Geolocation databases disagree.** NodeMaven targets by **MaxMind** [K]; `_verify_exit` asks ipwho.is and ip-api.com [P] | `POST /proxy-checks/location` reports what NodeMaven sees; a disagreement is `EXIT_AMBIGUOUS` territory, not a fault |
| `-country-any` was used | intended: that is "Random" |

---

## 5. SOCKS5 fails but HTTP works

**Cause.** The local network or ISP blocks port 1080 [K].

**Fix.** Any port in **1080–2080** is the same SOCKS5 gateway. 1081 and 2080 were verified open
[V]. Or use HTTP on 8080–9080.

---

## 6. The HTTPS proxy port (9443) never connects

**Cause.** The account settings advertise `https_port: 9443`, but no gateway listens on it (refused
or timed out on `gate`, `gate-eu`, `gate-us`, `gate-sg` and `gate-ru`) [V]. The dashboard never offers
HTTPS either [K].

**Fix.** Use HTTP (8080) or SOCKS5 (1080). HTTP `CONNECT` already encrypts end to end for `https://`
targets.

---

## 7. API: 404 with an nginx HTML page

**Cause.** The base URL lacks `/api`. The Swagger page's own description gives
`https://api.nodemaven.com/v2/base/…`, which is wrong [V].

**Fix.** `https://api.nodemaven.com/api/v2/base/…`

---

## 8. API: 401 `authentication_required` although a key was sent

**Cause.** The key was sent in a header the server does not read. `x-api-key: <key>` on its own and
a bare `Authorization: <key>` are both **ignored** [V].

**Fix.** `Authorization: x-api-key <key>`: the literal words `x-api-key`, a space, then the key.

`401 invalid_api_key` is different: the key itself is wrong, revoked, or was regenerated in the
dashboard (Profile → API Key → Regenerate).

---

## 9. API: 403

| Body | Cause |
|---|---|
| `{"error": {"code": "permission_denied", …}}` or `{"detail": "You do not have permission to perform this action."}` | called with a **dashboard session** instead of the key. Most v2 endpoints refuse it [V] |
| `{"error": {"code": "proxy_credentials_forbidden", …}}` | `proxy-checks/location` with credentials this key does not own [V] |
| `{"errors": "You don't have permission to create sub users"}` (400) | sub-users feature off. This account has it on |

---

## 10. API: other client errors worth recognising

| Call | Error | Fix |
|---|---|---|
| `POST /proxy-checks/location` | `422 validation_error`, `config.ttl_seconds` "Required when session_mode is 'sticky'" | send `ttl_seconds` with `sticky`, or use `no_rotation` / `rotating` |
| `GET /locations/regions/` etc. | `400 {"errors": {"country__code": "This field is required."}}` | pass `country__code` |
| `GET /statistics/*` | `400 {"error": "Difference between start and end dates should be 30 days max"}` | windows of ≤ 30 days; dates as `dd-mm-yyyy` |
| `GET /statistics/domains/?limit=500` | no error, but only **10** rows | `limit` ≤ 100 |
| any | `rate_limited` with `retry_after` | wait `retry_after` seconds; no published limit [X] |

---

## 11. Traffic shows as frozen

**Cause.** A **subscription** renewal failed or was cancelled. Remaining traffic freezes until renewal
[K]. Pay-as-you-go traffic never freezes. `users/me` → `is_traffic_frozen` becomes something other
than `"No"`, and `/account/` reports `subscription_expired` or `subscription_inactive`.

**Fix.** Billing → Subscription → Reactivate, or buy any plan. Frozen traffic returns [K].

---

## 12. One particular website does not load through the proxy

NodeMaven blocks some categories on purpose: "EDU, GOV, and payment services are restricted due to
legal reasons" [K]. Some sites also refuse certain countries (many crypto sites refuse US exits).
This does not affect Telegram, which is reachable through NodeMaven in principle. A real MTProto dial
has **not** been made yet, because the account has no traffic [X].

If the **operator's own network** is in Russia and the gateway itself is blocked, use
`gate-ru.nodemaven.com` [K].

---

## 13. A stored proxy string will not parse

**Cause.** A region, city or (most often) ISP code contains `:`, `@`, `/`, `#`, `%` or `+`. For
example, the ISP `j:com` breaks `host:port:user:pass` and `pro@inove` breaks `user:pass@host` [V].

**Fix.** Do not target ISPs in stored strings. See
[`LOCATIONS.md`](LOCATIONS.md#codes-that-break-parsers).

---

## 14. An account's exit IP changed after some days

**Cause (probable).** A sticky session without `-ttl-` lives for the account's `session_lifetime`
(604800 s = 7 days). After that the same `sid` may be served by another IP in the same targeting [?].
Also by design, "Sticky" replaces an IP that goes offline [K].

**Fix.** Nothing to fix if the country held. If a fixed IP matters more than availability, use
`-norotate-true`. Then the IP never changes, but an offline IP strands the account until a new `sid`
is minted [K].

---

## 15. Everything fails at once, with no config change

1. `GET https://status.nodemaven.com/api/v1/summary`: check `ongoing_incidents` (public, no key) [V].
2. `GET /account/`: traffic and subscription (entry 1, entry 11).
3. `GET /users/me`: has the password changed (entry 3a)?
4. `nslookup gate.nodemaven.com` and TCP to :8080 / :1080 (entries 5 and 6).

---

## 16. Every account reads *"no NodeMaven account is connected here"*

**Symptom.** Imported NodeMaven accounts are *unreachable* with *"This account's proxy is
NodeMaven, and no NodeMaven account is connected here. Connect it on Connects → Proxy and it is
checked again."*; their exits read `not_connected` on *Connects → Proxy*; the bell says *Exits
wait for a NodeMaven account*.

**Cause.** The registrator writes `NODEMAVEN_PROXYPWD` where the password goes, for the app to
fill in from the NodeMaven account connected here, and none is. **Nothing was dialled** — the
placeholder is never sent (`bugs.md`, 2026-11-18). Until that day it was: NodeMaven answered
`407 Proxy Authentication Required` to every verification, retry and probe, and the exits were
called dead.

**Fix.** *Connects → Proxy → Connect NodeMaven*. A connect whose gateway carries a dial checks
those accounts again by itself; when it did not (the doors were shut, or refused the password),
*Verify them now* on the dialog's last step asks for NodeMaven's once it can. An account
connected without a proxy password says so in its own words — connect it again with the
password.

---

## Quick reference

| Symptom | Most likely cause | Entry |
|---|---|---|
| *no NodeMaven account is connected here* | NodeMaven not connected; nothing was dialled | 16 |
| HTTP 402 / SOCKS5 `0x02` everywhere | out of traffic | 1 |
| endless "unreachable" exits in a run | 402 misread by `_verify_exit` | 2 |
| 407 / SOCKS5 auth failed everywhere, suddenly | proxy password changed | 3a |
| 407 on some usernames only | malformed `ttl` / `type` / `filter` / `speed` / `zip` | 3b |
| wrong exit country | bad code, duplicate region spelling, or a geo-DB disagreement | 4 |
| SOCKS5 dead, HTTP fine | port 1080 blocked locally | 5 |
| port 9443 dead | HTTPS proxy not served | 6 |
| API 404 HTML | base URL without `/api` | 7 |
| API 401 with a key | wrong header form | 8 |
| API 403 | session instead of key, or foreign credentials | 9 |
| traffic frozen | subscription unpaid | 11 |
| unparseable proxy string | ISP/region/city code with `:` or `@` | 13 |
