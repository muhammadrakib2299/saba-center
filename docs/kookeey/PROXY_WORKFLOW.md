# The proxy lifecycle

How a kookeey exit travels from a registrator's sidecar to a green Inventory row. All **[P]**
(this codebase) unless marked.

```
  registrator            importer                 vault + db              worker
  ───────────            ────────                 ──────────              ──────
  .session + .json  ─▶  parse_sidecar()      ─▶  Proxy row           ─▶  check_proxies
   proxy: [...]          resolved_value()         (password sealed)       verify_account
                         probe()  (preview)       Account.proxy_id            │
                                                                              ▼
                                                                      readiness → UI
```

## 1. Origin — the registrator writes it

Proxies are **not** provisioned by this application. A separate registrator (SABA MoBeLa)
allocates them and writes one into each account's `.json` sidecar:

```json
"proxy": [2, "gate.kookeey.info", 1000, true, "<devid>-<security-name>", "KOOKEEY_AUTHPWD-CV-40343079"]
```

Positionally: kind (`2` = SOCKS5), host, port, rdns, username, password. The password is a
**template**, not a usable secret — see [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md#the-registrators-template).

## 2. Parse — `domain/sidecar.py`

`parse_sidecar()` turns that array into a frozen `Proxy` value object. Pure: no network, no
database, no secrets resolved yet.

Two derived properties matter downstream:

- `fingerprint` — `sha256(username \0 password)`, so a credential can be compared and indexed
  without ever storing or logging it.
- `identity` — `(kind, host, port, username, fingerprint)`. **The deduplication key.**

## 3. Resolve — `services/proxies.py`

`resolved_value()` substitutes the two account-wide security segments and nothing else:

| Function | Replaces | Leaves alone |
|---|---|---|
| `resolve_username(raw, host=)` | the segment **after** the developer id | the developer id |
| `resolve_password(raw)` | the segment **before** the first `-`, only when it is the literal `KOOKEEY_AUTHPWD` | the iso code, session, rotate time |

Both are idempotent, and `resolve_username` additionally applies only to kookeey hosts and is
inert when no security name is configured. The surgical scope is the point: the country and
session in the tail are **per account** and regenerating them would silently move an account to
another country and another IP.

**`resolve_password` never hands a placeholder back** (`bugs.md`, 2026-11-18). With no security
pass here — none connected on *Connects → Proxy*, none in the environment — `KOOKEEY_AUTHPWD-…`
cannot be filled in, and it raises `ProxyAccountMissing` (*"This account's proxy is Kookeey, and
no Kookeey account is connected here. Connect it on Connects → Proxy and it is checked again."*)
instead of returning the template to be dialled. It used to return it "so the failure stays
visible", and the failure was a failed login at the provider for every dial. NodeMaven's
`NODEMAVEN_PROXYPWD` is refused the same way. A verification files the account *unreachable* in
those words and spends no attempt; the proxy check reports `not_connected` without dialling;
every other dial refuses before connecting. Keeping is not dialling: the importer stores the
placeholder as it stands (`proxies.storable_value`).

## 4. Preview — before anything is copied

`importing._attach_proxy_health()` resolves every candidate and calls `probe_many()`, which
dials each **distinct** credential once, concurrently. The operator sees `auth_failed` for a bad
exit *before* the import writes anything — and `not_connected`, undialled, for a placeholder no
account here can fill in.

A failing exit is **reported, never blocking** — an expired proxy subscription is a fact about
the provider, not a reason to refuse a file.

## 5. Store — `get_or_create()`

Keyed on the full `identity`. Because the fingerprint includes the credential:

- Same endpoint, same credential → the existing row is reused.
- Same endpoint, **different** credential → a **new row**, and the account is re-associated.
  Nothing is overwritten in place, so rows other accounts still use are untouched.

This is why fixing the security name is safe: the resolved username changes the identity, so the
account moves to a fresh row instead of mutating the one that was failing.

The password is sealed with `secret_box.encrypt(...)` under AAD `("proxies", "password",
"<host>:<port>")`. Only the ciphertext reaches the database.

## 6. Dial — `verification.build_credential()`

The service layer decrypts and resolves; the Telegram adapter never touches the database or the
secret box. **Both** halves are resolved here, not just at import — so an account imported before
the security identity changed recovers on a plain re-verify, with no re-import and no
`proxy-refresh`.

Telethon then dials through `python-socks`. That dependency is not optional: **Telethon 1.43
silently ignores `proxy=` without it and dials direct**, which for this stock would leak the
operator's own IP. A guard refuses to dial rather than dial unproxied.

## 7. Health — `check_one()`

A full SOCKS5 handshake **and** an answer from a Telegram data centre out the far side, not a bare
TCP connect. Reaching `example.com` would prove the exit is up, which is not the question; the
question is whether this exit can reach Telegram.

| Verdict | Meaning | Effect on `health` |
|---|---|---|
| `reachable` | authenticated, and Telegram's data centre answered | `ok` |
| `no_telegram` | the exit opens a connection, and Telegram did not answer through it (2026-12-23) | `degraded`, then `dead` after 3 |
| `auth_failed` | the exit rejected the credentials | `dead` **immediately** — one clear answer is enough |
| `refused` / `unreachable` / `dns_failed` | transport failure | `degraded`, then `dead` after 3 |
| `tcp_only` | vault locked, so credentials were untestable | **`unknown`** |
| `no_proxy` / `unsupported` | nothing to test | — |

`tcp_only` → `unknown` is deliberate and was a bug fix: leaving the previous verdict standing
let a stale `ok` outlive a total outage.

## 8. Readiness — what the operator sees

`readiness.for_account()` runs six checks in the order worth fixing them. Two are about the exit:

- **Exit** passes only on `health == "ok"`. `unknown` reports *"not tested with its
  credentials"* — never "reachable".
- **Signs in** reads `liveness` **and** `verify_result`. An account whose last dial never
  arrived reports *"the last dial never reached Telegram"* rather than "verified".

The stored verdict is never demoted by an unreachable dial — a provider outage must not turn the
whole stock dead in one sweep — but the staleness is shown. **Unverified must never read as
verified.**

## 9. Rotation and retirement

Neither exists, by design. One credential per account, held permanently, so each account keeps a
stable private exit. Credentials do not expire; the **plan** does (2026-09-23). See
[`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md#sticky-sessions-and-rotation).

## Repair paths

| Situation | Fix |
|---|---|
| Security identity changed at kookeey | Update `.env`, restart, re-verify. Dial-time resolution handles the rest |
| An account points at the wrong exit row | `python -m app.server.cli proxy-refresh <folder>` — dry run, then `--apply` |
| Vault locked when the scheduled check ran | Unlock; vault-dependent jobs are re-armed on unlock |
