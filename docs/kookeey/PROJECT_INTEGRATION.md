# How kookeey is wired into TG Sell Automations

Everything in this codebase that knows kookeey exists. Kept short deliberately — the integration
*is* small, and a future reader should be able to hold all of it at once.

## The whole surface

| File | What it holds |
|---|---|
| `app/server/config.py` | `kookeey_master_password`, `kookeey_security_name` |
| `app/server/domain/sidecar.py` | `Proxy` value object, `fingerprint`, `identity`; parses the sidecar's `proxy` array |
| `app/server/services/proxies.py` | `resolve_username`, `resolve_password`, `resolved_value`, `is_kookeey`, `probe`, `probe_many`, `check_one`, `breaker_open`, `get_or_create` |
| `app/server/services/verification.py` | `build_credential` — resolves both halves at **dial** time |
| `app/server/services/importing.py` | `_attach_proxy_health` (preview probe), `_upsert_proxy` |
| `app/server/services/proxy_refresh.py` | `plan` / `apply` — repair a wrong account→exit association |
| `app/server/services/readiness.py` | the **Exit** and **Signs in** checks |
| `app/server/jobs.py` | the hourly `check_proxies` job (`needs_vault=True`) |
| `.env` / `.env.example` | the two secrets, gitignored |

There is **no HTTP client, no API key, and no provider SDK** — see
[`API_REFERENCE.md`](API_REFERENCE.md#does-this-project-use-the-api).

## Configuration

```text
TGSELL_KOOKEEY_MASTER_PASSWORD=<security-pass>   # first segment of the password
TGSELL_KOOKEEY_SECURITY_NAME=<security-name>     # segment after the developer id
```

Both are read through `get_settings()` (pydantic-settings, prefix `TGSELL_`, `.env` file). Both
are optional: unset, resolution is a no-op and sidecar values are dialled as written.

## Data flow

```
sidecar .json
    │  parse_sidecar()
    ▼
Proxy(kind, host, port, rdns, username, password)        ← raw, template password
    │  resolved_value()  ─┬─ resolve_username(host=)      ← security name
    │                     └─ resolve_password()           ← security pass
    ▼
Proxy(… username=<devid>-<name>, password=<pass>-<iso>-<session>)
    │  get_or_create()  → keyed on identity (incl. credential fingerprint)
    ▼
Proxy row   password_enc = AES-256-GCM(…, aad=("proxies","password","<host>:<port>"))
    │  Account.proxy_id
    ▼
build_credential()  → decrypt, resolve BOTH halves again, ProxySpec
    ▼
Telethon + python-socks  → SOCKS5 → Telegram
```

Resolution happens **twice on purpose**: at import so the stored row is right, and at dial so a
row stored under an older configuration still works. `resolve_*` are idempotent, so applying
them to an already-correct value is harmless.

## Job flow

`check_proxies` (hourly, `needs_vault=True`) → `proxies.check_all()` → `check_one()` per row.

It needs an unlocked vault to decrypt the password. The scheduler's tick also fires at startup,
when the vault is always locked, so the job is declared `needs_vault` and **re-armed on unlock**
(`jobs.rearm_vault_jobs`, called from `services/auth.unlock`). Without that, the only run it ever
got was the one guaranteed to prove nothing.

## Vault interaction

- Proxy passwords are sealed with the vault DEK, AAD-bound to `("proxies", "password",
  "<host>:<port>")` so a ciphertext cannot be moved between rows.
- **Locked vault ⇒ no credential test.** `check_one` falls back to a bare TCP probe, returns
  `tcp_only`, and records `health = "unknown"` — never `ok`.
- The API never returns a proxy password. `proxies.summary()` exposes `has_credentials: bool`
  and nothing more.

## Identity, and why the fix is safe

`Proxy.identity = (kind, host, port, username, fingerprint)`.

Changing the security name changes the **username**, therefore the identity, therefore
`get_or_create` creates a **new row** and re-associates the account. The old failing row is left
untouched for anything still pointing at it. Rotating a credential has always been modelled as a
new configuration rather than an in-place edit, and this fix inherits that for free.

## Failure semantics

| Layer | On failure |
|---|---|
| `probe` | Distinct codes: `auth_failed` vs `unreachable` vs `dns_failed` vs `no_telegram` (the exit connects, and Telegram does not answer through it) — "the password is wrong" and "the host is gone" need different fixes |
| `check_one` | `auth_failed` → `dead` at once; transport errors → `degraded` then `dead` at 3; `tcp_only` → `unknown` |
| `breaker_open` | All exits `dead` → refuse to start a run. All unproven → warn |
| `verify_account` | An unreachable account is **never demoted** — a proxy outage must not kill the stock (**R5**) |
| `readiness` | Shows the staleness that "never demote" leaves behind, so unverified never reads as verified |

## Tests

| File | Covers |
|---|---|
| `tests/test_kookeey_security_name.py` | `resolve_username`, scoping, idempotence, identity change |
| `tests/test_proxy_identity.py` | `resolve_password`, fingerprints, per-account identity |
| `tests/test_proxy_resolve_dialtime.py` | resolution at dial time, not only at import |
| `tests/test_proxy_support_guard.py` | refuses to dial direct when `python-socks` is absent |
| `tests/test_locked_vault_gaps.py` | `tcp_only` → `unknown`, readiness honesty, job re-arming |
| `tests/test_import_proxy_and_validation.py` | preview probing, post-import checks |

## Adding the API later

If `/resauth` and `/security` are ever wired in (see
[`API_REFERENCE.md`](API_REFERENCE.md#what-we-would-use-it-for)):

1. Add `kookeey_developer_id` and `kookeey_developer_token` to `config.py`.
2. Put the client in `app/server/infra/` — it is an outside-world adapter, not a service.
3. Call it from the existing `check_proxies` job; do not add a new one.
4. Keep it **read-only**. `/chgresauth` invalidates every sidecar in the stock.
