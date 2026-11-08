# The proxy lifecycle

> **Provenance (noted 2026-11-09).** The run below is the **registrator's** (`saba-mobela`): a
> registration rents an exit, dials, and writes the sidecar this app later imports. This app
> never registers. Its own NodeMaven lifecycle — connect the account on *Connects → Proxy*, mint
> one exit per imported account (*Change proxy → From a proxy account*, or *Fresh exit* for an
> unreachable one), dial every verify, sale and TG Lab session through it — is in
> `docs/WORKFLOWS.md` and `docs/API.md`, with the code in `app/server/services/provider_exits.py`.

How one NodeMaven exit would travel through a registration run, step by step. Each step shows the
code that does it for Kookeey today [P] and what NodeMaven needs instead. None of the NodeMaven half
exists yet. The code changes are itemised in [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md).

```
 operator            vendor API               pool (geo-proxy.db)        registration            account files
 ────────            ──────────               ───────────────────        ────────────            ─────────────
 API key  ──▶ 1 check      GET /account/
          ──▶ 2 login      GET /users/me  ──▶ 4 synthesise ──▶ rows ──▶ 5 lease ──▶ 6 verify exit
            3 gate         GET /account/                                  7 Telethon dial
                           (traffic_allowed)                               8 consume row ──▶ 9 sidecar
                                                                                         10 reopen
```

## 1. Connect: prove the key

| | |
|---|---|
| Kookeey today | `app._proxy_live` → `proxy_providers.balance(cfg)`: a signed `/info` read [P] |
| NodeMaven | `GET /account/`. A 200 proves the key. The body says whether the account can send traffic |

`check()` should return `ok: true` for a valid key even when `traffic_allowed` is false. The button
answers "does this login work", and it does. It should add the reason in the detail, e.g.
"authenticated; cannot dial: Traffic limit reached. Top up or raise the limit." A 401
`invalid_api_key` is the only "no" [V].

## 2. Gateway login: fetch it once, cache it

| | |
|---|---|
| Kookeey today | `proxy_providers.credentials()` → `/clientapi/resauth` → `(authname, authpwd)`, cached on the account (`provider_accounts.update`) [P] |
| NodeMaven | `GET /users/me` → `(proxy_username, proxy_password)` [V]. Or the operator types a **sub-user's** pair, and the key is then only used for reads |

Cache both on the provider account, as Kookeey does. Re-fetch when a dial returns 407 / SOCKS5
"authentication failed", because the password may have been changed in the dashboard
([`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#3-every-exit-fails-with-407--socks5-authentication-failed)).

## 3. Gate the run: can this account dial at all?

| | |
|---|---|
| Kookeey today | nothing. A dead plan shows up as failing exits [P] |
| NodeMaven | `GET /account/` before stocking. `traffic_allowed: false` → **refuse to start**, quoting `reason` |

This is the step Kookeey never had, and it matters more here. Without it an exhausted account turns
into an endless sweep of "unreachable" exits (step 6). One call, before anything is rented, costs
nothing.

## 4. Stock the pool: mint exits locally

| | |
|---|---|
| Kookeey today | `proxy_stock.ensure(iso)` → `proxy_providers.synthesise(iso, ≤100)` → `database.proxy_add` [P] |
| NodeMaven | the same loop, calling the NodeMaven adapter's `synthesise` |

One row per exit, in the geo-proxy.db shape (`synthesise()` keys at `proxy_providers.py:916-927` [P]):

```python
{"country": "VE",                      # ISO upper, as the pool stores it
 "code": 58,                           # dial code
 "host": "gate.nodemaven.com",
 "port": "8080",                       # "1080" for socks5; derived from type, not fixed
 "login": "<user>-country-ve-sid-3f9a1c2b7d4e0-filter-medium",
 "password": "<proxy_password>",       # the same for every row
 "type": "http",                       # or "socks5"
 "version": "ipv4",
 "response": "", "status": 0}
```

- **A unique `sid` per row, drawn without replacement.** That is what makes 100 rows 100 exits.
  Kookeey's `synthesise` already dedupes its 8-digit sessions [P]. Use 13 hex characters, as the
  dashboard does [K].
- Country → `-country-<iso lower>`. `global` → `-country-any`.
- No API call per row. The only call is the cached login from step 2.

## 5. Choose and lease an exit

Unchanged: `_resolve_proxy` → `_find_proxy` → `_proxy_from_pool` / `_proxy_from_api`, with the
900-second lease [P]. The rows are vendor-agnostic strings.

One catch: the pool has **no vendor column** [P]. With both vendors connected, a `VE` row may come
from either. That is harmless for dialling, since each row is self-contained, but it matters for
counting and deleting. See [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md#6-the-pool-has-no-vendor-column).

## 6. Verify the exit

| | |
|---|---|
| Today | `_verify_exit` fetches `ipwho.is` and `ip-api.com` through the exit and compares countries [P] |
| NodeMaven, healthy | works as is. NodeMaven geolocates with **MaxMind** [K], so disagreements between databases stay possible, which is what `EXIT_AMBIGUOUS` exists for |
| NodeMaven, out of traffic | **misread.** The exit answers `402` (HTTP) or SOCKS5 `0x02` [V]. `_exit_report` treats any non-200 or exception as "no reading" [P]. The direct call works, so the verdict is `EXIT_UNREACHABLE`: strike, draw another, repeat |

The fix belongs in step 3 (gate before the run). A second line of defence: when a NodeMaven exit
fails with 402 / `0x02`, re-check `GET /account/`. If `traffic_allowed` is false, stop the run
with the reason instead of sweeping.

`POST /proxy-checks/location` is an alternative: NodeMaven dials from its own side and reports
exit country, city and ISP. It costs traffic and is slower (0.6–1.4 s) [V].

## 7. Dial Telegram

Unchanged in shape [P]:

```python
{"proxy_type": "http" | "socks5",
 "addr": proxy_dns.address_for("gate.nodemaven.com"),   # an IP; cached 300 s
 "port": 8080 | 1080,
 "username": "<user>-country-ve-sid-…-filter-medium",
 "password": "<proxy_password>"}
```

- `gate.nodemaven.com` is GeoDNS. Resolving it once and dialling the IP (what `proxy_dns` does to
  work around gevent) pins the nearest node for the cache lifetime. That is fine: the exit depends
  on the username, not on the entry node.
- **HTTP proxies reach Telegram through `CONNECT`.** NodeMaven's HTTP gateway supports `CONNECT`: an
  `https://` fetch was tunnelled and refused only for traffic (402) [V].
- `python-socks` must be installed, or Telethon silently dials direct. The guard already exists [P].

## 8. Consume the row

Unchanged: `proxy_stock.consume(meta_proxy)` deletes the pool row by host, port, login and password,
so no second account uses that `sid` [P].

## 9. Write the account's sidecar

| | |
|---|---|
| Kookeey today | `_sidecar_proxy` replaces the leading `authpwd` with `KOOKEEY_AUTHPWD` and keeps the `-<GEO>-<session>` tail [P] |
| NodeMaven | the shared secret is the **whole password**, and the per-account identity (country, `sid`) is in the **login**. Keep the login verbatim; replace the password with a placeholder (e.g. `NODEMAVEN_PROXYPWD`) |

Without that change, `_sidecar_proxy` finds no Kookeey prefix and writes **NodeMaven's password
verbatim into every sidecar** [P]. That is the leak the Kookeey scrub was built to stop.

`_proxy_session` reads the sticky session from the password [P]. For NodeMaven it must read `-sid-`
from the login.

## 10. Reopen the account later

| | |
|---|---|
| Kookeey today | `accountswork._live_gateway_credential` / `_live_gateway_kind` put back config's secret when the stored host equals `gateway_host(cfg)` [P] |
| NodeMaven | match any `*.nodemaven.com` host (all five gates) and put back the vendor account's current `proxy_password` |

The stored login still carries the account's country and `sid`, so a reopened account asks for its
own session again. **Whether it gets the same IP depends on the session still being alive.** A
sticky session without `-ttl-` is probably held for the account's `session_lifetime` (7 days), and
what happens after that is unknown [X]. Plan for an account's exit IP to change over weeks, within
its country.

## 11. Rotation and retirement

Neither is scheduled, by design, as with Kookeey. One `sid` per account, held for good. Nothing
expires on the vendor side except the session (see step 10) and the traffic balance.

A dead exit is handled two ways:

- **During a run**, the pool's existing mechanism covers it: `note_proxy_failure` strikes the row,
  and after `proxy_change` strikes (default 3) `_take_pool_row` stops handing it out [P].
- **For an existing account**, the repair is to mint a new `sid` in the same country. The account
  moves to a new IP, not a new country.
