# Troubleshooting

Symptom → cause → fix. The first entry is the one that actually happened; read it before
assuming anything else.

---

## 1. Every exit reports `auth_failed` at once

**Symptom.** Every account fails to verify. `run.logs` fills with:

```text
Attempt 1 at connecting failed: ConnectionErrorExtra: Username and password authentication failure
{"phone": "…", "detail": "Could not connect as …: Connection to Telegram failed 5 time(s)", "event": "verify.unreachable"}
```

and a direct probe returns `auth_failed: the exit rejected the credentials`.

**The trap.** This reads as a password problem and usually is not. It is *total* and *sudden* —
every account at once, with configuration nobody touched.

**Most likely cause: the account-wide Security identity changed.** kookeey composes the
credential from a security **name** (in the username) and a security **pass** (in the password).
Both are one account-wide setting. Change it in the dashboard and every credential ever written
into a sidecar dies — **both halves**.

### Diagnose it in one minute

Compare the *live* values against the configured ones:

1. kookeey → **Residential → Proxy Generator → Security**. Note the two values.
2. Set **Protocol: Socks5**, **Quantity: 1**, click **Generate**. You get
   `gate.kookeey.info:1000:<devid>-<name>:<pass>-<iso>-<session>-<rotate>`.
3. Compare `<devid>-<name>` with what your sidecars carry:

```bash
python -c "import json,glob;
d=json.load(open(glob.glob('data/vault/accounts/*/*.json')[0],encoding='utf-8-sig'));
print('sidecar username:', d['proxy'][4])"
```

If the name after the developer id differs, that is your fault line.

### Prove it before changing anything

Dial the generated credential, then dial it again with the **old** username:

```bash
python - <<'PY'
import sys; sys.path.insert(0,'.')
from app.server.domain.sidecar import Proxy
from app.server.services.proxies import probe
def go(u, p, label):
    r = probe(Proxy(kind='socks5', host='gate.kookeey.info', port=1000,
                    rdns=True, username=u, password=p), timeout_s=12)
    print(f'{label}: {r.code}')
go('<devid>-<new-name>', '<generated-password>', 'fresh username')
go('<devid>-<old-name>', '<generated-password>', 'stale username')
PY
```

A **known-good password failing under the old username** is conclusive: the username is the
problem. That is exactly what was observed on 2026-08-28.

### Fix

```text
# .env  (gitignored)
TGSELL_KOOKEEY_MASTER_PASSWORD=<Security -> Proxy password>
TGSELL_KOOKEEY_SECURITY_NAME=<Security -> Proxy username>
```

Restart, then **Inventory → select all → Verify**. No re-import and no `proxy-refresh`: both
halves resolve at dial time. The changed username produces a new credential identity, so
accounts move to fresh proxy rows automatically.

**Setting only the password is not enough** — that was the three-session mistake.

---

## 2. `proxy.checked_unauthenticated` in the log, and health never updates

**Cause.** The vault was locked, so credentials could not be decrypted or tested. `check_one`
falls back to a bare TCP probe, returns `tcp_only`, and records `health = "unknown"`.

**This is correct behaviour**, not a bug — proving an exit is healthy on a test that cannot see
authentication is how a silent outage happens.

**Fix.** Unlock the app. Vault-dependent jobs (`check_proxies`, `backup`) are re-armed on unlock
and re-run for real.

If health stays `unknown` across an unlock, check that `jobs.rearm_vault_jobs` is still called
from `services/auth.unlock`.

---

## 3. Health says `ok` but accounts still cannot verify

Check whether the two fields agree:

```sql
select host, port, health, last_code, fail_count from proxies;
```

`health='ok'` with `last_code='tcp_only'` is a **contradiction** and used to be possible: the
locked-vault path left the previous verdict standing, so one stale `ok` outlived a total outage.
Fixed — `tcp_only` now writes `unknown`. If you see the contradiction, you are on old code.

---

## 4. An account reports "ready to sell" but nothing can dial

Readiness has two checks that must be honest:

- **Exit** passes only on `health == "ok"`. `unknown` must read *"not tested with its
  credentials"*.
- **Signs in** reads `liveness` **and** `verify_result`. `verify_result='unreachable'` must read
  *"the last dial never reached Telegram"*, not "verified".

An unreachable account is deliberately never demoted — a provider outage must not turn the whole
stock dead in one sweep (**R5**) — but the staleness must be visible.
**Unverified must never read as verified.**

---

## 5. Dials succeed but from the wrong country

The country lives in the **password**, as the segment after the security pass
(`<pass>-ES-09723548`). If it is wrong, the password was regenerated instead of resolved.

`resolve_password` replaces **only** the segment before the first `-`. Never rebuild the tail:
the iso code and session are per account, and regenerating them moves the account to another
country and another IP.

---

## 6. `refused`, `unreachable` or `dns_failed` rather than `auth_failed`

A transport failure, not a credential one. Different fix:

| Code | Meaning | Check |
|---|---|---|
| `dns_failed` | `gate.kookeey.info` did not resolve | Local DNS, VPN, hosts file |
| `unreachable` | Nothing accepted TCP on :1000 | Firewall, provider outage |
| `refused` | The SOCKS handshake failed for a non-auth reason | Protocol mismatch — is the sidecar's kind really SOCKS5? |
| `no_telegram` | The exit took the login and opened the connection, and Telegram's data centre did not answer through it | Try another exit (*Fresh exit*); if every exit says it, ask the provider whether it blocks Telegram |
| `unsupported` | Unknown proxy kind, or PySocks missing | `pip install -r requirements.txt` |

`probe()` maps each to a distinct code precisely so these are not confused with a bad password.

---

## 7. Everything dials direct, ignoring the proxy

**Telethon 1.43 silently ignores `proxy=` unless `python-socks` is installed.** For this stock
that leaks the operator's own IP on every account.

A guard refuses to dial rather than dial unproxied. If it trips:

```bash
pip install -r requirements.txt   # python-socks[asyncio] and PySocks are pinned
```

`start.bat` now checks the whole manifest on start, so a missing pin should not reach you.

---

## 8. Traffic or plan exhausted

The residential plan is metered and dated (**Residential → Proxy Generator**, top right):
traffic left, and an expiry. Dials fail once either runs out.

The application cannot see this — it has no API client — so it will report `auth_failed` or a
transport error with no explanation. **Check the dashboard before a long investigation.** Wiring
`/security` and `/resauth` in would remove this blind spot; see
[`API_REFERENCE.md`](API_REFERENCE.md#what-we-would-use-it-for).

---

## 9. Rate limited

`60001 Frequently Request` — the API allows 10 req/s per account. Applies to the HTTP API, not
to proxy dials. `probe_many` bounds itself to 8 concurrent probes and dials each distinct
credential once.

---

## Quick reference

| Symptom | Most likely cause | Document |
|---|---|---|
| All exits `auth_failed` at once | Security identity changed | §1 |
| `checked_unauthenticated` | Vault locked | §2 |
| `health=ok`, `last_code=tcp_only` | Old code | §3 |
| Ready but undialable | Readiness not reading `verify_result` | §4 |
| Wrong country | Password tail regenerated | §5 |
| `dns_failed` / `unreachable` | Transport, not credentials | §6 |
| Real IP leaking | `python-socks` missing | §7 |
| Sudden failure, config untouched | Traffic or plan expiry | §8 |
