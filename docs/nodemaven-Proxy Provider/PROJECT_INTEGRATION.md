# How NodeMaven would be wired into saba-mobela

The registry was built for this moment. `src/proxy/__init__.py:9-11` says "Adding Nodemaven or
Oxylabs is a module in this package and a line in `load_builtins`". `app.py:6381-6383` calls that
"the test of the seam". This document states what that line gets you, and what it does not. Every
file:line below was read on 2026-09-18 [P].

## The short version

| Layer | Ready for a second vendor? |
|---|---|
| `src/proxy/` registry: `Cap`, `ProxySpec`, `_audit`, `catalogue()` | **Yes.** A module plus one line in `load_builtins` puts NodeMaven on the Providers screen, with its own dialog boxes |
| Connect / Balance buttons, stocking, minting, importing, reopening | **No.** They call `proxy_providers.*` directly, and that module speaks only Kookeey |
| `settings/geo-proxy.db` | Takes NodeMaven rows unchanged, but has **no vendor column** |
| Account sidecars | `_sidecar_proxy` would write NodeMaven's password **in clear** |
| Exit verification | Would report an exhausted NodeMaven account as endless "unreachable" exits |

So the registry line is step one of about seven. The order below keeps each step small and
verifiable, as the repo's workflow asks.

## 1. The adapter

A module `src/proxy/nodemaven.py` and one line in `load_builtins` (`src/proxy/__init__.py:166-169`).

### What it declares

| `ProxySpec` field | Value | Why |
|---|---|---|
| `id` | `"nodemaven"` | |
| `label` | `"NodeMaven"` | matches the unused label already in `additives/web/language/{en,ru,cn}.json:604` |
| `base_url` | `"https://api.nodemaven.com/api/v2/base"` | **with `/api`.** The Swagger description's URL returns a 404 ([`API_REFERENCE.md`](API_REFERENCE.md#base-url-v)) |
| `currency` | `""` | NodeMaven has no money balance, only traffic. `BALANCE` is not declared, so nothing is summed |
| `caps` | `TRAFFIC, SECURITY, COUNTRIES, SYNTHESISE, GATEWAY, RESAUTH` | see the table below |
| `schemes` | `("http", "socks5")` | HTTPS-proxy port 9443 is advertised but dead [V] |
| `gateways` | `""` → `gate.nodemaven.com` (nearest), `eu`, `us`, `sg`, `ru` | [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md#the-gateway) |
| `gateway_port` | see [the port gap](#the-port-gap) | the port depends on the **scheme**, not the gateway |
| `aliases` | `("nodemaven.com", "api.nodemaven.com", "dashboard.nodemaven.com")` | declared, never inferred (`base.py:112-115`) |
| `doc` | `"API DOCS & Ref/nodemaven-Proxy Provider/README.md"` | |

### Capabilities → endpoints

| `Cap` | Method | NodeMaven call | Return, in the shape the Kookeey method already returns |
|---|---|---|---|
| *(required)* | `check(cred)` | `GET /account/` | `{"ok": True, "detail": "authenticated; …reason…", "traffic_allowed": bool}`. `ok` is False only on 401 or transport failure |
| `TRAFFIC` | `traffic(cred)` | `GET /account/` | `{"traffic_left": GB, "traffic_total": 0.0, "threads_left": 0, "threads_total": 0, "expire_time": <valid_until epoch or 0>, "package": plan_name}`. See [the units note](#the-units-note) |
| `SECURITY` | `security(cred)` | `GET /whitelist/ips` | `{"credentials": True, "whitelist": bool(results)}`. Credential auth cannot be switched off on NodeMaven [K] |
| `COUNTRIES` | `countries(cred, kind)` | `GET /locations/countries/?limit=1000&connection_type=residential\|mobile` | `[{"iso": "VE", "id": "ve", "name": …, "stock": True, "code": 58, "option": "58-VE"}]`, the `_flatten_stock` row shape (`proxy_providers.py:780-787`) |
| `SYNTHESISE` | `synthesise(cred, iso, count, region="", city="")` | none (the cached login) | geo-proxy.db rows; see [`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md#4-stock-the-pool-mint-exits-locally) |
| `GATEWAY` | `gateway_host(cred)` | none | the host for the configured gateway key |
| `RESAUTH` | `fetch_gateway_login(cred)` | `GET /users/me` | `{"proxy_username": …, "proxy_password": …}`, keyed by **this adapter's** credential names so the result can be cached onto the account |

**Not declared:**

- `BALANCE`: there is no money figure. Leaving it absent makes `NotCapable` refuse honestly, so no
  caller invents a `$0.00`.
- `LINES`: owned static ISP proxies can only be listed through the dashboard-internal
  `/api/v1/isp`. v2 has no such endpoint [V]. If ISP proxies are ever bought, import them as text
  lines.

### Credentials and config

```python
credentials=(
    CredentialField("api_key", "API key", secret=True, required=True,
                    hint="Profile -> API Key -> API token on dashboard.nodemaven.com.",
                    placeholder="eyJhbGciOi..."),
    CredentialField("proxy_username", "Proxy username", secret=True, required=False,
                    hint="Fetched with the key if left blank. Paste a sub-user's to use that instead.",
                    placeholder="leave blank - the vendor sends it"),
    CredentialField("proxy_password", "Proxy password", secret=True, required=False,
                    hint="Fetched with the key if left blank.",
                    placeholder="leave blank - the vendor sends it"),
),
```

`proxy_username` is `secret=True` for the same reason Kookeey's `authname` is: it is half of a
working login. It also appears to be derived from the operator's e-mail.

Config fields, namespaced per vendor as `vendor_fields.py:19-22` intends. The key names are
suggestions:

| Key | Type | Options | Default | Why the default |
|---|---|---|---|---|
| `nodemaven_type` | select | `http`, `socks5` | `http` | ISPs block SOCKS5 ports more often than 8080 [K]. Telethon tunnels MTProto through HTTP `CONNECT` |
| `nodemaven_gateway` | select | `""`, `eu`, `us`, `sg`, `ru` | `""` | nearest node by GeoDNS; latency only |
| `nodemaven_session` | select | `sticky`, `norotate` | `sticky` | a dead IP is replaced within the same targeting; `norotate` strands the account instead |
| `nodemaven_filter` | select | `""`, `low`, `medium`, `high` | `medium` | the dashboard default; `high` is the vendor's advice for strict sites |
| `nodemaven_speed` | bool | | false | adds `-speed-fast` |
| `nodemaven_connection` | select | `residential`, `mobile` | `residential` | mobile: 150 countries vs 194 |
| `nodemaven_ipv4` | bool | | false | `-ipv4-true` shrinks the pool; only if IPv6 exits cause trouble |

**Do not add a TTL field.** A TTL rotates the account's IP on a clock, which is the opposite of what
a registered account needs. It is also the easiest segment to get wrong: a malformed TTL fails as
if the password were wrong ([`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md#ttl-the-trap)).

`proxy_api_auto` and `proxy_api_first` stay install-wide policy, as `kookeey.py:26-33` says.

### The port gap

`ProxySpec` has one `gateway_port`, and `Gateway` one `port` (`base.py:78-110`). NodeMaven's port
follows the **scheme**: 8080 for HTTP and 1080 for SOCKS5, on every gateway. `catalogue()` renders
`g.port or spec.gateway_port` (`__init__.py:145-147`). The honest options are:

- declare `gateway_port=8080` and let `synthesise` switch to 1080 for socks5 (smallest change); or
- add `scheme_ports: Mapping[str, int]` to `ProxySpec`, so the screen can show both.

The second is the fix. The first is fine until a screen needs to display the port.

### The units note

`Cap.TRAFFIC`'s comment says "residential allowance left, in bytes" (`base.py:70`), but Kookeey's
`traffic()` returns `traffic_left` in **GB** (`proxy_providers.py:704`, "GB left"). The registry
contradicts itself. For callers to stay uniform, return GB, using `traffic_remaining / 1e9` (decimal,
as NodeMaven's own dashboard does: −18,671,428 B shows as "−19 MB"). Also expose the raw bytes. Fix
the comment in `base.py` in the same commit.

### A skeleton (documentation only; not in the tree)

```python
class Nodemaven:
    spec = ProxySpec(id="nodemaven", label="NodeMaven",
                     base_url="https://api.nodemaven.com/api/v2/base", currency="",
                     caps=frozenset({Cap.TRAFFIC, Cap.SECURITY, Cap.COUNTRIES,
                                     Cap.SYNTHESISE, Cap.GATEWAY, Cap.RESAUTH}),
                     credentials=CREDENTIALS, config=CONFIG, gateways=GATEWAYS,
                     gateway_port=8080, schemes=("http", "socks5"),
                     aliases=("nodemaven.com", "api.nodemaven.com", "dashboard.nodemaven.com"),
                     doc="API DOCS & Ref/nodemaven-Proxy Provider/README.md")

    def check(self, cred):                       # never raises
        try:
            acct = _api(cred, "account/")
        except NodeMavenError as exc:
            return {"ok": False, "detail": str(exc)[:300]}
        detail = "authenticated"
        if not acct.get("traffic_allowed"):
            detail += "; cannot dial: " + str(acct.get("reason") or acct.get("reason_code"))
        return {"ok": True, "detail": detail, "traffic_allowed": bool(acct.get("traffic_allowed"))}

    def synthesise(self, cred, iso, count=1, region="", city="", rng=None):
        user, pwd = _login(cred)                  # cached; fetched from /users/me if blank
        cc = "any" if iso.lower() in ("", "global", "any", "all") else iso.lower()
        kind = _type(cred)                        # "http" | "socks5"
        port = 1080 if kind == "socks5" else 8080
        rows, seen = [], set()
        for _ in range(count):                    # 1..100, like Kookeey's ceiling
            sid = _new_sid(rng, seen)             # 13 hex, drawn without replacement
            login = f"{user}-country-{cc}{_opt('region', region)}{_opt('city', city)}" \
                    f"{_mobile(cred)}{_ipv4(cred)}-sid-{sid}{_filter(cred)}{_norotate(cred)}"
            rows.append({"country": "" if cc == "any" else iso.upper(),
                         "code": dial_code(iso), "host": self.gateway_host(cred),
                         "port": str(port), "login": login, "password": pwd,
                         "type": kind, "version": "ipv4", "response": "", "status": 0})
        return rows
```

Region and city are accepted only as codes read from `/locations/*`. Never pass an ISP code
([`LOCATIONS.md`](LOCATIONS.md#codes-that-break-parsers)).

## 2. The run path is still Kookeey's

Registering the adapter changes none of these. Each is a direct `proxy_providers.*` call or a
Kookeey-only assumption:

| Where | What it does | What NodeMaven needs |
|---|---|---|
| `proxy_providers.py:52` `PROVIDERS = {"": "", "kookeey": "Kookeey"}`, read at `:268`, `:295`, `:1122`, `:1157` | turns any vendor it does not list into `""`, so `configured()` is False | resolve the adapter via `proxy.for_id(vendor)` instead of this dict |
| `app.py:6178-6192` `_proxy_live` (Connect, Balance) | refuses vendors not in `PROVIDERS`, then calls `proxy_providers.balance` | call `adapter.check(cred)`; show traffic when `BALANCE` is absent |
| `app.py:2249-2250` (providerCentre), `:6289` (`_provider_info`), `:6442-6456` (`migrate_config`) | `PROVIDERS` lookups and `settings()` | registry lookups |
| `provider_profiles.py:225-231`, `livestats.py:197-231` | `configured` / `traffic` / `balance` / `PROVIDERS.get` for the title-bar tiles | per-adapter, and only for declared caps |
| `local/proxy_stock.py:188-197` `ensure` | `settings()` → `configured()` → `synthesise(iso, batch, cfg)` | the active proxy account's adapter `.synthesise(cred, iso, batch)` |
| `local/registrator.py:6011-6014` `_provider_ready`, `:6169-6178` `_proxy_from_api` | the same, for the on-demand path | the same |
| `local/registrator.py:14160` `_announce_proxy_rotation` | reads Kookeey's `rotate` | NodeMaven has no rotate setting; say nothing |
| `proxies.py:344` (`api_countries`), `:422` / `:427` (`api_import`), `:464` (`api_refresh`) | Proxy page import buttons, with Kookeey product ids 1/2/4 | registry lookups; `lines` only where declared |
| `local/accountswork.py:919`, `:964` `_live_gateway_*` | reopen: restore the secret when host == Kookeey gateway | see [section 4](#4-sidecars-and-reopening) |

`proxy_providers.settings()` resolves **one** proxy login for the whole install (`_resolve_account`).
With both vendors connected, one of them serves every exit. Mixing them per country, or failing over
from one to the other, is a new feature, not a side effect.

## 3. Gate the run on `GET /account/`

The Launchpad's `_prepare_job` and `registrator` should ask `adapter.check()` (or a dedicated
`ready()`) before stocking. `traffic_allowed: false` → refuse to start, quoting `reason`. It costs
one call. See [`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md#3-gate-the-run-can-this-account-dial-at-all).

## 4. Sidecars and reopening

| Function | Today | For NodeMaven |
|---|---|---|
| `registrator._sidecar_proxy` (`:6376-6429`) | replaces a leading Kookeey `authpwd` with `KOOKEEY_AUTHPWD`; returns other passwords unchanged | for a `*.nodemaven.com` host, replace the **whole** password with a placeholder (e.g. `NODEMAVEN_PROXYPWD`) and keep the login, which holds country and `sid`. **Without this the real password lands in every sidecar** |
| `registrator._proxy_session` (`:6432`) | reads the session from the password | read `-sid-<id>` from the login |
| `accountswork._live_gateway_credential` (`:933`) / `_live_gateway_kind` (`:891`) | restore config's secret when the stored host equals `gateway_host(cfg)` | match any `*.nodemaven.com` host, restore the vendor account's `proxy_password` |
| `tools/scrub_sidecar_proxies.py`, `tools/verify_credential_scrub.py` | Kookeey rules | teach them the NodeMaven rule, or they will call a NodeMaven sidecar clean |

Six values, not five (`_sidecar_proxy` docstring): keep the list shape.

## 5. Classify 402 and `0x02`

`_exit_report` (`registrator.py:6668-6707`) returns `None` for any non-200 or exception, and
`_verify_exit` then calls the exit `EXIT_UNREACHABLE` if the direct call works [P]. A NodeMaven 402
(HTTP) or SOCKS5 reply `0x02` means **the account is out of traffic**, not that the exit is dead
[V]. Either:

- detect them (HTTP status 402; `python_socks` / PySocks error code 2 "Connection not allowed by
  ruleset") and re-check `GET /account/` before striking; or
- rely on section 3 alone and accept that a mid-run exhaustion sweeps until the scan deadline.

407 / SOCKS5 "authentication failed" is also distinct. It means the password changed or a username
segment is malformed. It is fatal for the run, not for the exit.

## 6. The pool has no vendor column

`PROXY(ID, COUNTRY, CODE, HOST, PORT, LOGIN, PASSWORD, TYPE, VERSION, RESPONSE, STATUS)`
(`database.py:110-116`). `proxy_stock.have()` counts by country. With two vendors, a `VE` bucket
holds both vendors' rows, and "stock 500 VE" can be met by the wrong vendor. The vendor is
recoverable from `HOST` (`*.nodemaven.com` vs `gate*.kookeey.info`), which is enough for deleting
and counting, but it is a string match. A `VENDOR` column is the durable fix (schema kind `"proxy"`
version 3).

On 2026-09-18 the pool held 10,500 rows, **all Kookeey**, in 12 countries [P].

## 7. Tests that will change

| File:line | Why |
|---|---|
| `tests/test_proxy_registry.py:75` | `names == ["kookeey"]` |
| `tests/test_proxy_registry.py:83-89` | asserts `get("nodemaven")` raises and `for_id("nodemaven") is None` |
| `tests/test_proxy_registry.py:206-208` | couples the adapter to `pp.PROVIDERS` / `pp.ENDPOINTS`, which a NodeMaven adapter is not in |
| `tests/test_proxy_registry.py:276` | `known() == ["kookeey"]` after `load_builtins()` |

New tests worth writing: username composition (country, `any`, `sid` uniqueness, no TTL, filter
values limited to the accepted set); the sidecar scrub round trip for a NodeMaven row; `check()` on
401 vs 200 with `traffic_allowed: false`; and `_audit` passing.

## Suggested order

1. Adapter module + `load_builtins` line + registry tests (sections 1 and 7). Verifiable offline.
2. Connect / Balance through the adapter (section 2, `app.py:6178`). Verifiable with the key, read-only.
3. Pre-run gate (section 3). Verifiable now: the account is out of traffic, so the gate must refuse.
4. Sidecar scrub and reopen (section 4).
5. Stocking and minting through the adapter (section 2, `proxy_stock.py:197`).
6. 402 / `0x02` classification (section 5).
7. **After a top-up:** one real registration through NodeMaven, then
   `statistics/data` for the bytes it cost.

Steps 1–3 need no traffic, and step 3 is best proven while the account is exhausted.
