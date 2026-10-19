# The dynamic proxy credential

NodeMaven's rotating residential and mobile products have **no per-proxy provisioning**. There is
no object to create, no port to allocate and no id to store. **The credential is the proxy**
[K][V]. Change the username and you get a different exit.

The grammar below comes from four independent sources that agree:

1. The dashboard's own generator. Function `ct` in `dashboard.nodemaven.com/assets/index-BLGdSEqV.js`,
   read 2026-09-18, is the code that builds every string the dashboard hands out [K].
2. The help-centre articles *How to manipulate a proxy string*, *Session control* and *IP quality
   and speed filters* [K].
3. `GET /proxy-capabilities/` [V].
4. **The gateway itself.** Because the account is out of traffic, the gateway answers **402** for a
   username it accepts and **407** for one it rejects. That turned each grammar question into a
   free yes/no dial [V]. Full table: [`LIVE_PROBE_2026-09-18.md`](LIVE_PROBE_2026-09-18.md#4-the-grammar-at-the-gateway).

## The gateway

| Host | Resolves to (from this machine, 2026-09-18) | TCP to :8080 | Use |
|---|---|---|---|
| **`gate.nodemaven.com`** | 1 address, `51.79.180.101`: a Singapore node (it is in `gate-sg`'s set) | ~65 ms | **Default.** GeoDNS sends each client to its nearest node [K][V] |
| `gate-eu.nodemaven.com` | 12 addresses | ~195 ms | European entry [K] |
| `gate-us.nodemaven.com` | 10 addresses | ~285 ms | American entry [K] |
| `gate-sg.nodemaven.com` | 4 addresses | ~60 ms | Singapore entry [K] |
| `gate-ru.nodemaven.com` | 4 addresses | ~270 ms | "Russian server", for clients whose own government blocks sites [K] |

`gate-as` and `gate-uk` do not exist (NXDOMAIN) [V].

**The entry point is a latency choice only.** The exit country comes from the username, exactly as
Kookeey's comes from the password [K]. `""` = `gate.nodemaven.com` is always a correct answer.

### Ports [K][V]

| Protocol | Documented range | Verified open | Verified closed |
|---|---|---|---|
| HTTP (incl. `CONNECT`) | **8080–9080** | 8080, 8081, 8082, 9080 | 9081 |
| SOCKS5 | **1080–2080** | 1080, 1081, 2080 | 2081 |
| HTTPS proxy | `9443` per account settings | — | **9443 on all four gates** (refused or timed out) |

Any port in the range behaves the same for credential auth. NodeMaven suggests switching to another
SOCKS5 port (1081, 1082, …) or HTTP port when an ISP or firewall blocks 1080 or 8080 [K].

> [!NOTE]
> **Port Rotation vs Exit IP Rotation**: Changing the port number connects to the same gateway cluster across alternate ports. It **does NOT** change or rotate the exit IP. True residential IP rotation is controlled strictly by changing the `-sid-<hex13>` parameter in the username (or omitting `-sid-` for rotating per-request IPs).

**IP-whitelist entries are also given
ports from the HTTP range** (this account's entry is on 8082; see
[Authentication modes](#authentication-modes-kv)).

The dashboard's protocol list offers only HTTP and SOCKS5. Its code knows an `https` value but
never offers it [K]. Treat HTTPS-to-proxy as unavailable.

## The two output formats [K]

The generator's *Host:Port / Protocol* switch picks one of these templates. The template box is
editable.

```text
Host:Port   {host}:{port}:{username}:{password}
Protocol    {protocol}://{username}:{password}@{host}:{port}
```

For example, with placeholders and not a real credential:

```text
gate.nodemaven.com:8080:<user>-country-ve-sid-3f9a1c2b7d4e0-filter-medium:<password>
socks5://<user>-country-ve-sid-3f9a1c2b7d4e0-filter-medium:<password>@gate.nodemaven.com:1080
```

Export gives `.csv` or `.txt`. At most 20,000 strings per generation (`max_proxies`) [K].

## The username grammar

```
<proxy_username>
  -country-<cc|any>
  [-region-<code>] [-city-<code>] [-isp-<code>] [-zip-<code>]
  [-type-mobile]
  [-ipv4-true]
  [-sid-<session id>]
  [-ttl-<XhYmZs>]
  [-filter-<low|medium|high>] [-speed-fast]
  [-norotate-true]
```

That is the order the dashboard writes. **The gateway does not care about order**:
`<user>-sid-…-country-us` was accepted [V].

**The password is always the proxy user's password, verbatim.** It carries nothing else, and
NodeMaven says so: "You cannot change it directly in the proxy string" [K].

### Every segment

| Segment | Values | When the dashboard writes it [K] | What the gateway checks at auth [V] |
|---|---|---|---|
| base | the proxy user's username (main or sub-user) | always | **Checked.** Wrong → 407 |
| `-country-` | lowercase ISO-2 from `/locations/countries/`, or **`any`** | **always**; "Random" becomes `country-any` | **Not checked.** `xx`, `uk` and `US` all passed. Use lowercase codes from the API |
| `-region-` | region code (`california`, `zulia`, …) | country set, region not Random, no ZIP chosen | Not checked (`nowhere_land` passed) |
| `-city-` | city code (`aliso_viejo`, …) | as region | Not checked |
| `-isp-` | ISP code (`verizon`, `starlink`, …) | as region | Not checked |
| `-zip-` | ZIP code (`10001`, …) | country and ZIP set; **replaces** region, city and ISP | **Needs a country.** `<user>-zip-10001` alone → 407 |
| `-type-` | `mobile` (residential is the default) | connection type Mobile | **Checked.** `mobile` and `residential` pass; `isp` → 407 |
| `-ipv4-` | `true` | IP version "IPV4 only" | `true` and `false` pass |
| `-sid-` | session id | every session type except Rotating | **Free-form.** 13 hex, `x`, `abc_DEF`, 64 characters, even empty all passed |
| `-ttl-` | duration, lowercase `h`/`m`/`s` | Sticky + "Custom, sec" only | **Checked.** See [TTL](#ttl-the-trap) |
| `-filter-` | `low`, `medium`, `high` | IP filter mode Quality, or Quality + Speed | **Checked.** `none` and `extreme` → 407 |
| `-speed-` | `fast` | Quality + Speed, or Speed | **Checked.** `fast` and `slow` pass; `medium` and `xyz` → 407 |
| `-norotate-` | `true` | session type "No rotating" | `true`, `false` and `1` pass |
| unknown key | anything | never | **Not checked** (`-bogus-key` passed) |

### What "not checked" means

**The gateway only proves the credential at auth time. It does not prove the targeting.** A
username with `country-xx` authenticates. What it does once traffic flows (refuse, fall back to
random, or error) could not be observed on an account with no traffic [X]. Validate targeting
before dialling, with `/locations/*` or `POST /proxy-checks/location`, rather than trusting the
dial.

### What "checked" means, and the trap in it

A rejected segment returns **exactly the failure a wrong password returns**:

| Transport | Wrong password | Malformed `ttl` / `type` / `filter` / `speed` | Out of traffic |
|---|---|---|---|
| HTTP | `407 Proxy Authentication Required`, `Proxy-Authenticate: Basic realm="Invalid credentials"` | **identical 407** | `402 Payment Required` |
| SOCKS5 | RFC 1929 status 1 ("SOCKS5 authentication failed") | **identical** (verified for `-ttl-90`; the other segments were only probed over HTTP) | auth succeeds, then CONNECT reply **`0x02` "Connection not allowed by ruleset"** |

Nobody will guess that `-ttl-90` is the fault when the error says the credentials are invalid.
Compose usernames in one place and test that function.

## Sessions

| Dashboard name | API `session_mode` | Username | Behaviour, in NodeMaven's words [K] |
|---|---|---|---|
| **Sticky**, "Keep IP as long as possible (Super sticky sessions)" | `sticky` | `-sid-<id>`, no `-ttl-` | "If IP goes offline, it is replaced with one matching the same targeting" |
| **Sticky**, "Custom, sec" | `sticky` | `-sid-<id>-ttl-<d>` | As above, held for at most `<d>` (60 s – 24 h) |
| **No rotating** | `no_rotation` | `-sid-<id>-norotate-true` | "The IP never changes, even if it goes offline. To get a new IP, create a new proxy string with a new SID" |
| **Rotating** | `rotating` | no `-sid-` | "IP changes automatically with every new request" |

- **Same `sid` → same exit**, for as long as the session lives. A new `sid` draws a new exit [K].
- The dashboard mints `sid` as `crypto.randomUUID()` with the dashes removed, **first 13 characters**,
  giving 13 lowercase hex digits (e.g. `3f9a1c2b7d4e0`). It caches one per row, and the ⟳ button
  re-mints them [K].
- A Super-sticky session without `-ttl-` probably lives for the account's `session_lifetime`
  (604800 s = 7 days) [?]. What the same `sid` gets after that (the old IP or a new one) is
  unknown [X].
- "No rotating" needs the `feature_norotate_enabled` flag, which this account has.

### TTL, the trap

| Accepted (402) | Rejected (407) |
|---|---|
| `60s` `90s` `1m` `30m` `1h` `1h30m` `2h0m5s` `24h` `86400s` | `90` (no unit), `59s`, `0s`, `25h`, `48h`, `240h`, `86401s`, `864000s`, `1d`, `10d`, `1H`, `90S`, `1m30`, `m1` |

- Units are **lowercase `h`, `m`, `s` only**, combined in that order. There is no `d`.
- Bounds are **60 s to 86400 s (24 h) inclusive**.
- `GET /proxy-capabilities/` says `ttl_seconds.max = 864000`, and the account settings say
  `max_session_lifetime: 864000`. **The gateway rejects anything over 86400 s** [V]. The dashboard
  clamps its custom field to 60–86400 and formats with `h`/`m`/`s`, dropping zero parts: 5400 s
  becomes `1h30m` [K].

## Filters [K]

| Dashboard mode | Username | NodeMaven's recommendation |
|---|---|---|
| Quality (default) | `-filter-medium` | "managing social media accounts" |
| Quality + Speed | `-filter-medium-speed-fast` | affiliate, social, developers |
| Speed | `-speed-fast` | smooth browsing |
| Max pool size | *(nothing)* | high-scale scraping |
| *(manual)* | `-filter-low` / `-filter-high` | `high`: "websites with advanced detection mechanisms" |

The filter checks "quality and speed of the IP address … before assigning it to you". It shrinks
the pool [K]. For Telegram sign-ups, `filter-high` is NodeMaven's own advice for strict targets.
It is worth a trial, not proven here [?].

## Authentication modes [K][V]

| Mode | How | Here |
|---|---|---|
| **Username + password** | as above, on any gateway port in range | the mode this project would use |
| **IP whitelist** | Proxy Setup → IP Whitelist → Add IP; or `POST /whitelist/ip/upsert`. Each entry is assigned **ports**. Traffic from the whitelisted IP to such a port needs no credential, and the targeting is fixed on the entry | one entry exists (port 8082, DE mobile). See [`SECURITY.md`](SECURITY.md#the-whitelist-entry) |

Without credentials and from a non-whitelisted IP, the gateway answers HTTP `407` and SOCKS5
"No authentication method was acceptable" [V].

## Recommended credential for a Telegram registration [?]

This is an engineering recommendation, not a vendor statement:

```text
host      gate.nodemaven.com
port      8080 (http)   or  1080 (socks5)
username  <user>-country-<iso lower>-sid-<13 hex, one per account, stored>-filter-medium
password  <proxy_password>
```

- **One `sid` per account, minted once and stored with the account.** That matches the Kookeey model
  in [`../kookeey - Proxy Provider/DYNAMIC_PROXY.md`](../kookeey%20-%20Proxy%20Provider/DYNAMIC_PROXY.md)
  and keeps each account on a stable, private exit.
- **Sticky without `-ttl-`**, not "No rotating". Sticky replaces a dead IP with another in the same
  targeting, so the account survives. No-rotating would strand the account until a new `sid` is
  minted. The registration window (code request → submit) is minutes. Either mode holds that long.
- **Country only.** Region and city narrow the pool, and some region, city and ISP codes contain
  characters that break the proxy-string parsers ([`LOCATIONS.md`](LOCATIONS.md#codes-that-break-parsers)).
- `-type-mobile` is available and may carry more trust with Telegram, at the cost of a smaller pool
  (150 countries vs 194) [?].

## Not needed, and needed

| Not needed | Why |
|---|---|
| A provisioning call | The credential is composed, not requested [K] |
| A proxy id | There is no proxy object [K] |
| Teardown | Nothing was allocated [K] |

| Needed, and easy to get wrong | Why |
|---|---|
| The proxy password must be current | Changing it kills every string ever generated [K]. See [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#3-every-exit-fails-with-407--socks5-authentication-failed) |
| The username tail must be preserved per account | Country and `sid` are the account's identity. Regenerating the `sid` moves the account to another IP |
| TTL, type, filter and speed must be well-formed | Otherwise the failure looks like a wrong password (above) |
| Traffic must be positive | Otherwise every dial fails with 402 or `0x02` |
