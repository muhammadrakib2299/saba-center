# NodeMaven integration in saba-mobela

> **Provenance (noted 2026-11-09).** This document describes the **registrator** — the
> `saba-mobela` codebase with its `src/proxy/` registry and `settings/geo-proxy.db` — not this
> repository. It was carried over with the rest of the vendor folder because the accounts this
> app imports arrive from that registrator, so how it mints NodeMaven exits is still worth
> knowing. **In this repository** NodeMaven lives in `app/server/services/proxy_provider.py`
> (connect, test, disconnect, the sealed key), `services/provider_exits.py` (one exit per
> account from the connected provider), `services/proxies.py` and `domain/proxy_kind.py` (the
> port rule: 8080 HTTP, 1080 SOCKS5, every protocol declared and never guessed), and the
> routes `POST|DELETE /api/v1/proxy-provider/nodemaven` and `POST …/nodemaven/test`
> (`docs/API.md`, *Operations*). Nothing below names a file that exists here.

The provider is registered in `src/proxy/` and is wired through the account, pool, run, import,
and sidecar paths described below. NodeMaven remains the single active proxy vendor for a run:
having multiple accounts does not imply per-country vendor failover.

## The short version

| Layer | Integration status |
|---|---|
| `src/proxy/` registry and Providers screen | **Integrated.** Adapter declarations provide the NodeMaven credential and setting fields |
| Connect, traffic, pool minting and provider import | **Integrated.** Existing proxy-provider entry points dispatch to the adapter |
| `settings/geo-proxy.db` | Stores generated rows using the existing schema; the gateway host identifies the vendor because there is no vendor column |
| Account sidecars and reconnect | **Integrated.** The shared NodeMaven password is replaced by a placeholder; its country and session remain in the username |
| Required-proxy run preflight | Stops before rental when NodeMaven explicitly reports `traffic_allowed: false`; transient API failures do not stop a run |

The implementation deliberately does not add per-country vendor failover or static ISP-line
listing. The public v2 API does not expose the latter.
Focused offline tests cover the adapter and registry. A live API/gateway connection and real
registration have not been verified.

## 1. The adapter

Implemented by `src/proxy/nodemaven.py` and the built-in entry in `src/proxy/__init__.py`.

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
| `aliases` | API/dashboard names and the declared NodeMaven gateway hosts | declared, never inferred (`base.py:112-115`) |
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
                    hint="Fetched with the key from GET /users/me automatically.",
                    placeholder="Auto-fetched"),
    CredentialField("proxy_password", "Proxy password", secret=True, required=False,
                    hint="Fetched with the key from GET /users/me automatically.",
                    placeholder="Auto-fetched"),
),
```

### UI Modal Controls (Updated 2026-10-19)
In the Connect modal (`app/web/src/features/profile/ProxyModals.tsx`), the NodeMaven provider panel exposes:
1. **NodeMaven API Key (x-api-key Token)**: The required JWT authentication token.
2. **Proxy Username**: Editable text field (e.g., `your_proxy_user`). The masked `provider.providers[].proxy_username_hint` is shown as the placeholder only — never put in the field, where Connect would seal the mask as the username. Left blank, it is read via `GET /users/me`.
3. **Proxy Password**: Password-masked `SecretInput` field with show/hide toggle.
4. **Gateway Protocol & Port Selector**:
   - `SOCKS5 Protocol`: `gate.nodemaven.com:1080` (port range 1080–2080).
   - `HTTP Protocol`: `gate.nodemaven.com:8080` (port range 8080–9080).

When submitted:
1. The backend tests the key against `https://api.nodemaven.com/api/v2/base/account/` with header `Authorization: x-api-key <token>`.
2. If `proxy_username` or `proxy_password` are not supplied, it auto-retrieves defaults from `GET /users/me`.
3. If traffic is allowed, the backend asks one of Telegram's data centres a question through `gate.nodemaven.com`, on both ports, with the user's credentials, before sealing (until 2026-12-23: a connection to `api.telegram.org:443`).
4. If traffic is exhausted (`traffic_allowed: false`), it reports `code='quota_exhausted'` with the remaining balance, allowing the connection to complete while displaying guidance to top up data.
5. All credentials are encrypted and sealed in the application vault (`secret_box`).
6. Since 2026-11-09 the card re-reads `/account/` every two minutes (`GET /proxy-provider/accounts`)
   and shows the traffic left in GB or MB — negative when overdrawn — with the plan and whether
   traffic is allowed; *Check gateway* (`POST /proxy-provider/nodemaven/check`) dials once more.
   A connect test whose gateway dial fails for a reason other than a refused login answers
   `api_only` — the key is proven, the gateway is not — rather than a pass
   (`tests/test_proxy_accounts_show_their_balance.py`).

### Original integration sketch (superseded)

The following sketch predates the implementation. The source of truth is
`src/proxy/nodemaven.py` (in the registrator's repository, not this one); it includes validation and
credential-cache handling not represented by this draft.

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

## 2. Adapter-backed run path

The established call sites remain in place and `proxy_providers.py` dispatches the NodeMaven
operations to the registered adapter. Kookeey keeps using its existing signed transport.

| Where | What it does | What NodeMaven needs |
|---|---|---|
| Provider account Connect / Balance | Calls `adapter.check`; displays traffic allowance when no monetary balance is declared |
| `proxy_providers.settings()` and `configured()` | Resolve an enabled proxy account, its API key and the NodeMaven option settings |
| `local/proxy_stock.py` and registration fallback | Use the adapter's NodeMaven username grammar and HTTP/SOCKS5 gateway ports |
| Proxy page country/import/refresh actions | Use adapter country, synthesis and gateway-login operations; ISP-line requests are refused explicitly |
| Reopening an account sidecar | Resolve the gateway by its declared alias, restore the shared password and retain the original username session |

`proxy_providers.settings()` resolves **one** proxy login for the whole install (`_resolve_account`).
With both vendors connected, one of them serves every exit. Mixing them per country, or failing over
from one to the other, is a new feature, not a side effect.

## 3. Gate a required-proxy run on `GET /account/`

`registrator._proxy_package_preflight` reads `traffic_allowed` and `reason` through the adapter.
For NodeMaven, an explicit `traffic_allowed: false` stops a run that requires proxies before any
number is rented. An API/network failure remains transient rather than being treated as an
account refusal. See [`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md#3-gate-the-run-can-this-account-dial-at-all).

## 4. Sidecars and reopening

| Function | Behavior |
|---|---|---|
| `registrator._sidecar_proxy` | Replaces NodeMaven's whole shared password with `NODEMAVEN_PROXYPWD`; leaves the username, country and session intact |
| `registrator._proxy_session` | Extracts `-sid-<id>` from the username for NodeMaven, and retains the existing Kookeey password parser |
| `accountswork._live_gateway_credential` / `_live_gateway_kind` | Resolves any registered NodeMaven gateway alias and restores the current account password and transport |
| `tools/scrub_sidecar_proxies.py` / `tools/verify_credential_scrub.py` | Scrubs NodeMaven gateway passwords and scans provider-account credential values outside their live store |

Six values, not five (`_sidecar_proxy` docstring): keep the list shape.

## 5. Classify 402 and `0x02`

`_exit_report` (`registrator.py:6668-6707`) returns `None` for any non-200 or exception, and
`_verify_exit` then calls the exit `EXIT_UNREACHABLE` if the direct call works [P]. A NodeMaven 402
(HTTP) or SOCKS5 reply `0x02` means **the account is out of traffic**, not that the exit is dead
[V]. The required-proxy preflight checks `/account/` before a run, but an account that runs out
mid-run can still reach this classification path. Future improvement: detect HTTP 402 and SOCKS5
reply `0x02` ("Connection not allowed by ruleset"), then re-check `/account/` before striking.

407 / SOCKS5 "authentication failed" is also distinct. It means the password changed or a username
segment is malformed. It is fatal for the run, not for the exit.

## 6. The pool has no vendor column

`PROXY(ID, COUNTRY, CODE, HOST, PORT, LOGIN, PASSWORD, TYPE, VERSION, RESPONSE, STATUS)`
(`database.py:110-116`). `proxy_stock.have()` counts by country. With two vendors, a `VE` bucket
holds both vendors' rows, and "stock 500 VE" can be met by existing rows from either vendor. This
works because each row carries its own gateway and credentials and sidecar logic resolves the
adapter from `HOST`; the active account controls future synthesis and fallback. A vendor column
would make provider-specific counts and cleanup explicit, but is not required for current behavior.

On 2026-09-18 the pool held 10,500 rows, **all Kookeey**, in 12 countries [P].

## 7. Tests

| File:line | Why |
|---|---|
| `tests/test_proxy_registry.py` | Covers registration, aliases, capabilities and capability refusals |
| `tests/test_nodemaven_proxy.py` | Covers username grammar, synthesis, traffic status and API authentication offline |

Sidecar scrubbing and reconnect behavior also use the existing account-reconnect coverage.

## Remaining verification

1. **After a top-up:** one real registration through NodeMaven, then
   `statistics/data` for the bytes it cost.

API-backed behavior should be checked read-only before using a live account. Do not run a real
registration until the account has usable traffic.
