# Security — kookeey credentials

Scoped to the provider. The application's own threat model, vault design and audit trail are in
[`../SECURITY.md`](../SECURITY.md).

## What is secret

| Value | Secret? | Blast radius if leaked |
|---|---|---|
| **Developer Token** | **Yes** | Full API control of the account: read and **change** the security identity, whitelist, PAC list. Worst case here |
| **Security pass** (`TGSELL_KOOKEEY_MASTER_PASSWORD`) | **Yes** | Free use of the account's paid traffic; combined with the name, any exit in any country |
| **Security name** (`TGSELL_KOOKEEY_SECURITY_NAME`) | Treat as **yes** | Half of the credential; useless alone, but publishing it halves an attacker's work |
| Per-account proxy password (`<pass>-<iso>-<session>`) | **Yes** | As above, plus it identifies the exact exit an account uses |
| Developer ID (`8851089`) | No | An account identifier. Appears in every proxy username |
| Gateway host/port | No | Public product documentation |

## Rules

1. **Never commit a secret.** `.env` is gitignored (`.gitignore:34`). `.env.example` carries
   commented placeholders only.
2. **Never put a real value in Markdown**, this folder included. Document *where* a value is
   obtained and *which variable* carries it — never the value.
3. **Never log one.** Proxy passwords are never logged; `log.info("proxy.checked", host=…,
   port=…, ok=…)` carries endpoint and verdict only.
4. **Never return one from the API.** `proxies.summary()` exposes `has_credentials: bool`.
   `docs/PRODUCT.md` **I7**: the credentials exist; they are never displayed.
5. **Mask in reports.** `Developer Token: <prefix>…<suffix>`, `password: <prefix>…<suffix>`. Prefix and
   suffix only, never the middle.
6. **Never paste one into a terminal**, where it lands in shell history and process listings.

## Storage

| Where | How |
|---|---|
| `.env` | Plaintext on disk, gitignored, machine-local. **Does not travel with the code** — it must be placed by hand on every machine |
| `proxies.password_enc` | AES-256-GCM under the vault DEK, AAD `("proxies", "password", "<host>:<port>")` so a ciphertext cannot be moved between rows |
| The vault DEK | Wrapped by Argon2id(passphrase + DPAPI machine pepper); a copied `app.db` is undecryptable elsewhere |
| Sidecar `.json` | **Plaintext template**, not a usable password — the security pass is substituted at runtime and is never written back |

That last row is a quiet benefit of the template scheme: the registrator's files can move
between machines without carrying a working credential.

## Known exposure — action still owed

**The security pass was committed to git and pushed.** It was in `.env` in commit
`3de426f "workable logics"` (2026-08-27), an **ancestor of both `main` and `dev`**, so it is
reachable by hash on both branches, and it is in the GitHub Actions log of every push made
before `e4609a4`.

`e4609a4` ran `git rm --cached .env`. **That untracks the file; it does not remove the value
from history.**

The repository is private (returns 404 unauthenticated), which bounds this — but the value
should be considered compromised.

**Rotated on 2026-08-29.** The operator changed both halves of the security identity at
kookeey.net; the committed string is now worthless against the account. The new values live in
`.env` on the laptop (verified by dialling every sidecar exit: 5/5 reachable) and must be placed
by hand on the desktop. Two things remain: the history purge below, and the fact that the new
name and pass were set to the **same** string — it works, but one half reveals the other, so the
next rotation should use two. `D:\Projects\Kookey\kookey.txt` still carries the old identity.

### Rotating it

Rotation invalidates **every credential in every sidecar at once**, so do it deliberately:

1. kookeey → **Residential → Proxy Generator → Security → Change**. Set both values.
   Constraints: username 6–16 alphanumeric, password 8–24 alphanumeric.
2. Update `.env` **by hand on every machine** — it does not travel with the code:
   ```text
   TGSELL_KOOKEEY_MASTER_PASSWORD=<new security pass>
   TGSELL_KOOKEEY_SECURITY_NAME=<new security name>
   ```
3. Restart, then **Inventory → select all → Verify**.
4. Confirm every exit reports `reachable` and accounts return `verify_result='alive'`.

Expect a window where everything reports `auth_failed`; that is the change propagating (kookeey
documents up to 3 minutes for security changes), not a failure.

> An unrotated leak and a rotation nobody applied to `.env` produce the **identical symptom** —
> every exit rejecting at once. If that happens unexpectedly, ask who changed the identity
> before assuming a provider fault. See [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#1-every-exit-reports-auth_failed-at-once).

### Purging history

`git filter-repo` over `.env`, then force-push. **Hygiene after rotation, never instead of it** —
until the value is changed at kookeey it stays usable no matter what git says. Rewriting shared
history means every machine must re-clone or hard-reset, or the next push restores the commits
removed.

## The Developer Token

Not used by this project and **not stored anywhere in it**. It can be rotated freely from
Account setting → *Refresh*, with no effect on proxy dialling.

If the API is ever wired in, it becomes the highest-value secret in the system: it can change
the security identity and the whitelist. Give it the same treatment as the vault passphrase,
and keep any client **read-only**.

## The scanner

`scripts/scan_secrets.py` is the structural check that was missing when `3de426f` happened. It
refuses forbidden paths (`.env`, `.session`, `.db`, `.enc`, private keys, anything under
`vault/`) and a short list of unambiguous content patterns, and it **never prints a matched
value** — only where it is.

```bash
python scripts/scan_secrets.py --staged     # what is about to be committed
python scripts/scan_secrets.py --tracked    # everything tracked at HEAD
python scripts/scan_secrets.py --rev <sha>  # audit any commit
```

Enable the hook once per clone:

```bash
git config core.hooksPath .githooks
```

The hook is a convenience — it can be skipped with `--no-verify` and does not exist on a fresh
clone until that line is run. **The guarantee is the `secrets` job in CI**, which runs on every
push, needs no dependencies, and cannot be skipped.

Verified against the commit it exists for: `--rev 3de426f` reports two findings and exits 1.

## Checklist before committing

```bash
python scripts/scan_secrets.py --staged   # the real check
git status --porcelain                    # .env must not appear
git check-ignore -v .env                  # must print a .gitignore rule
```
