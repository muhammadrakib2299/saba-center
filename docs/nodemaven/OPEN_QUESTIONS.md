# Open questions

Everything tagged **[X]** in this folder, grouped by what it would take to settle. Nothing here blocks
writing the adapter. Group A blocks trusting it in a paid run.

## A. Settle after the first top-up (costs a few MB)

| # | Question | Why it matters | How to settle |
|---|---|---|---|
| A1 | ~~**Does Telethon reach Telegram through NodeMaven?**~~ **Settled 2026-10-19: yes, both.** An empty `MemorySession` (no account) through the app's own `_proxy_tuple`, one `sid`, `-country-us`: SOCKS5 :1080 handshake in 5,688 ms and 4,891 ms, HTTP :8080 in 4,733 ms. The bare TCP probe: SOCKS5 686–1,781 ms over 10 fresh sessions, HTTP 360–985 ms; one SOCKS5 probe in four timed out at the 4 s the probe then allowed | the whole point | — |
| A2 | What does an **invalid country** do once traffic flows (`country-xx`, `country-uk`, `country-US`)? Refuse, fall back to random, or error? | the gateway accepts them at auth, so a typo would not fail loudly | dial each; read the exit country with ipwho.is; compare with `POST /proxy-checks/location` |
| A3 | Do duplicate region spellings (`andalucia` / `andalusia`, `sachsen` / `saxony`) share one pool? | a region filter could silently halve the pool | `proxy-checks/location` with each; compare exit ISP/city spread over ~10 `sid`s |
| A4 | **How many bytes does one Telegram registration cost?** | budgeting; the guess is "well under 1 MB" | a dedicated sub-user → one run → `GET /statistics/data/?proxy_username=<sub-user>&period=today` ÷ accounts |
| A5 | Does `POST /proxy-checks/location` consume account traffic? | whether it is safe as a pre-flight | `GET /account/balance/` before and after 10 checks |
| A6 | Do **IPv6 exits** (the default "Mixed IPv4 & IPv6") work with Telethon and with `_verify_exit`'s two geo services? | whether `-ipv4-true` should be the default | 20 dials without `-ipv4-true`; log exit address families and verdicts |
| A7 | Is Telegram's view of the exit consistent with MaxMind (NodeMaven's) and with ipwho.is / ip-api.com? | `EXIT_AMBIGUOUS` rate on this vendor | count verdicts over one run |

## B. Settle over days (slow, free once dialled)

| # | Question | Why it matters | How to settle |
|---|---|---|---|
| B1 | How long does a sticky `sid` **without** `-ttl-` hold its IP? The account setting says `session_lifetime: 604800` (7 days) | a registered account's IP stability | dial one `sid` daily for 10 days; log the exit IP |
| B2 | After that lifetime, does the same `sid` get a new IP in the same targeting, or fail? | reopen behaviour of old accounts | same experiment, past day 7 |
| B3 | How often does a sticky IP "go offline" and get replaced? | how often an account's IP changes anyway | same log |
| B4 | With `-norotate-true`, how often does an account become unreachable because its IP went offline? | whether `norotate` is ever worth its fragility | same, on a second `sid` |

## C. Needs the operator (account changes; not done during the investigation)

| # | Question | How to settle |
|---|---|---|
| C1 | **Whose is the whitelisted source IP (`37.111.x.x`, port 8082)?** It is not this machine's. If it is not a static address the operator controls, it should be deleted | check the other machine's public IP; delete the entry if unknown ([`SECURITY.md`](SECURITY.md#the-whitelist-entry)) |
| C2 | Does **Regenerate** on Profile → API Key invalidate the old token immediately? | regenerate once, then call `GET /account/` with the old token |
| C3 | Is a **sub-key** (`POST /api-keys`) as powerful as the main key? The schema shows no scopes | mint one, try a harmless write (e.g. create and delete a webhook to a dead URL), revoke it |
| C4 | How was the July traffic bought (invoice amounts)? The Invoices tab did not render | Billing → Invoices |
| C5 | If the login e-mail changes, does the main **proxy username** change? It appears to be derived from it [?] | ask support before ever changing the e-mail. A change would break every string, like a password change |

## D. Needs NodeMaven (support chat / support@nodemaven.com)

| # | Question |
|---|---|
| D1 | **API rate limits.** `rate_limited` / `retry_after` exist; no figures are published |
| D2 | **Webhook delivery format and signature scheme.** A `secret` is issued, but nothing says how requests are signed |
| D3 | Is **port 9443 (HTTPS proxy)** retired, or served only on some gateways? The account settings still advertise it |
| D4 | Is **mobile** traffic metered at the same rate as residential against the one GB balance? |
| D5 | What does `-speed-slow` do? The gateway accepts it; no document mentions it |
| D6 | The `ttl_seconds.max = 864000` in `proxy-capabilities` versus the gateway's 86400: which is intended? |
| D7 | What are the possible `restrictions[].code` values in `GET /account/`? |
| D8 | Are there **concurrency** limits per proxy user (simultaneous connections), as Kookeey has "threads"? |
| D9 | Bonus and cashback rules (`bonus_percentage 0.5`, `cashback_percentage 0.05`): how are they credited to `bonus_data`? |

## Already settled here (not open)

Added **2026-10-19** ([`DASHBOARD_REVIEW_2026-10-19.md`](DASHBOARD_REVIEW_2026-10-19.md)):

- The account is now on an **active Start subscription** with **3.14 GB** left — **funded and
  dialable**. The 2026-09-18 deficit that blocked a paid run is gone; the batch probe reached
  31 of 33 exits the same day.
- The gateway block (`gate.nodemaven.com`, http 8080 / socks5 1080 / https 9443, `filter medium`,
  `session_lifetime 604800`, min 60 / max 864000) is **re-verified** against
  `GET /api/v1/user/settings/proxy`, and still matches the project's constants.
- Location `value` tokens and their `availability` are now readable **with names** from the
  dashboard's `GET /api/v1/locations/dropdown/{country,region,city,isp}` (cookie-auth). This is the
  canonical-token source A3 asked for; whether duplicate region spellings share a pool is still open.
- **D6 stands:** settings still report `max_session_lifetime 864000` (10 days) against the
  `proxy-capabilities` schema's `86400`.

For the record, so nobody re-asks:

- The working API base is `https://api.nodemaven.com/api/v2/base/`, not the Swagger text's [V].
- Header `Authorization: x-api-key <key>`; the JWT `exp` is ignored [V].
- Out of traffic = HTTP 402 / SOCKS5 `0x02`; bad credentials = 407 / SOCKS5 auth failure [V].
- The TTL grammar and bounds (60 s – 24 h, lowercase `h`/`m`/`s`) [V].
- Which `type` / `filter` / `speed` values the gateway accepts [V].
- The gateway does not validate targeting at auth time [V].
- `sid` is free-form at the gateway; the dashboard uses 13 hex [K][V].
