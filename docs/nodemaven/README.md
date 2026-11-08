# NodeMaven

The second proxy vendor, after Kookeey. This folder is the vendor reference — the gateway, the
credential grammar, the API, the locations, the prices, the account's live state — and it is
what both halves of the operation rely on. **Two of its documents describe the registrator, not
this app:** [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md) and
[`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md) were written for `saba-mobela` (its `src/proxy/`
registry), and each now says so at the top. In **this** repository NodeMaven is connected on
*Connects → Proxy* and lives in `app/server/services/proxy_provider.py`, `provider_exits.py`,
`proxies.py` and `domain/proxy_kind.py`; the routes are under *Operations* in
[`../API.md`](../API.md). Connected and dialable since 2026-10-19 (the *Start* subscription);
the 2026-10-21 "dead accounts" after moving stock from kookeey were a port rule, not the vendor
(`SESSION.md`, *Session 2026-10-21 (cont.)*). The folder was renamed from
`nodemaven-Proxy Provider` to `nodemaven` on 2026-11-09 to match `kookeey/`.

Written **2026-09-18** from the operator's live account. Sources were the dashboard and its own
JavaScript, the help centre, the OpenAPI schema, and calls and dials made that day. **A second
reading on 2026-10-19** — [`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md) — adds
the current plan and traffic, re-verifies the gateway settings, and records the dashboard's
`/api/v1/locations/dropdown/*` endpoints (locations **with names and availability**). The account
is now on an active **Start** subscription and **dialable**, reversing the 2026-09-18 deficit.
Every claim is tagged:

| Tag | Meaning |
|---|---|
| **[K]** | Stated by NodeMaven: dashboard UI, dashboard JavaScript, help centre, or OpenAPI schema |
| **[V]** | Verified live on 2026-09-18: a real API call or gateway dial, recorded in [`LIVE_PROBE_2026-09-18.md`](LIVE_PROBE_2026-09-18.md) |
| **[P]** | Confirmed in this project's code |
| **[?]** | Inferred, not confirmed. Treat as a hypothesis |
| **[X]** | Still unknown. Needs the vendor or an experiment (see [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md)) |

Where NodeMaven's documentation and the live service disagree, the live result wins and the gap
is recorded. There are fourteen such gaps; see [`API_REFERENCE.md`](API_REFERENCE.md#schema-vs-live).

## The one thing to understand

Like Kookeey, NodeMaven residential has **no per-proxy provisioning**. The credential *is* the
proxy [K][V]. The halves are swapped, though:

```
host      gate.nodemaven.com            (GeoDNS; or gate-eu / gate-us / gate-sg / gate-ru)
port      8080 (HTTP)  |  1080 (SOCKS5)
username  <proxy_username>-country-<cc>[-region-…][-city-…][-isp-…][-zip-…][-type-mobile]
                          [-ipv4-true][-sid-<id>][-ttl-<XhYmZs>][-filter-<low|medium|high>][-speed-fast][-norotate-true]
password  <proxy_password>              (unchanged: no suffixes, ever)
```

| | Kookeey | NodeMaven |
|---|---|---|
| Targeting and session live in | the **password** tail | the **username** tail |
| The shared secret is | the password's **first segment** | the **whole password** |
| One credential per account means | a unique password per account | a unique **username** per account, with the same password for all |

The consequence for this codebase: every place that treats "the password carries the country and
session" as universal is Kookeey-specific. That includes `synthesise`, `_sidecar_proxy`,
`_proxy_session` and `session_of`. See [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md).

## The account, in one table (2026-09-18) [V]

| | |
|---|---|
| Plan | **None.** Pay-as-you-go history, no subscription |
| Traffic left | **−18,671,428 bytes (−18.67 MB)**. The dashboard shows "−19 MB" |
| `GET /account/` | `traffic_allowed: false`, `reason_code: "traffic_limit_reached"` |
| Last traffic | 2026-07-23 (the day the balance went negative) |
| Proxy users | 1: the main user. No sub-users |
| IP whitelist | 1 entry (2026-07-20). It does **not** match this machine's public IP. See [`SECURITY.md`](SECURITY.md) |
| API key | Present (Profile → API Key); it works. See [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md) |

**Nothing can be dialled until traffic is bought.** Every dial currently returns HTTP `402` or
SOCKS5 reply `0x02`. That is a billing state, not a fault in the credentials.

## Documents

| # | Document | What it answers |
|---|---|---|
| 1 | [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md) | The account's real state, where every value lives in the dashboard, and the feature flags. No secrets |
| 2 | [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md) | The gateway and the username grammar: every segment, its accepted values, and which malformed values the gateway rejects as if the password were wrong |
| 3 | [`API_REFERENCE.md`](API_REFERENCE.md) | The v2 REST API: base URL, auth, both error envelopes, all 49 operations, and the schema-vs-live gaps |
| 4 | [`LOCATIONS.md`](LOCATIONS.md) + [`countries-2026-09-18.csv`](countries-2026-09-18.csv) | What can be targeted, the code format, and the codes that break proxy-string parsers |
| 5 | [`PRICING_AND_BILLING.md`](PRICING_AND_BILLING.md) | Products, prices, pay-as-you-go vs subscription, freezing, ISP static, webhooks for traffic |
| 6 | [`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md) | The lifecycle of one NodeMaven exit in a registration run, end to end |
| 7 | [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md) | How NodeMaven maps onto `src/proxy/`, and every place the run path is still hard-wired to Kookeey |
| 8 | [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Symptom → cause → fix, starting with the one this account is in now |
| 9 | [`SECURITY.md`](SECURITY.md) | What is secret, the blast radius of each value, rotation, and the whitelist entry |
| 10 | [`LIVE_PROBE_2026-09-18.md`](LIVE_PROBE_2026-09-18.md) | The verification log: every call and dial, with its result |
| 11 | [`OPEN_QUESTIONS.md`](OPEN_QUESTIONS.md) | What is still unknown and how to settle each item |
| — | [`openapi-v2-2026-09-18.json`](openapi-v2-2026-09-18.json) | The vendor's OpenAPI 3.0.3 schema, verbatim (public, no auth needed) |

## Five things that will bite if nobody reads further

1. **The Swagger page gives the wrong base URL.** `https://api.nodemaven.com/v2/base/…` returns a
   404. The working base is **`https://api.nodemaven.com/api/v2/base/`** [V].
2. **Out-of-traffic is not an auth failure, but the project would call it "unreachable".** The
   gateway answers `402` on HTTP and `0x02 Connection not allowed by ruleset` on SOCKS5 [V].
   `_verify_exit` turns both into `EXIT_UNREACHABLE` and keeps drawing new exits [P]. Gate the
   run on `GET /account/` instead.
3. **A malformed username is indistinguishable from a wrong password.** `-ttl-90` (no unit),
   `-ttl-25h`, `-type-isp` and `-filter-none` all return `407`. On SOCKS5, `-ttl-90` gives the
   same "authentication failed" as a wrong username [V]. The TTL ceiling is **24 h at the
   gateway**, even though the API advertises 10 days.
4. **Changing the proxy password kills every proxy string ever generated** [K]. It is the NodeMaven
   version of the 2026-08-27 Kookeey outage.
5. **Some location codes contain `:`, `@`, `/`, `#`, `%`**, for example ISP `j:com` and ISP
   `pro@inove` [V]. They break `host:port:user:pass` and `user:pass@host`. Target by country
   (and region at most) for registrations.
