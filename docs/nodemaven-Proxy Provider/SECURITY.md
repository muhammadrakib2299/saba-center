# Security: NodeMaven credentials

Scoped to this vendor. Kookeey's equivalent is
[`../kookeey - Proxy Provider/SECURITY.md`](../kookeey%20-%20Proxy%20Provider/SECURITY.md).

## What is secret

| Value | Secret? | Blast radius if leaked |
|---|---|---|
| **API key** (Profile → API Key) | **Yes. The worst one** | Full control of the account, and it gives out the rest: read the proxy password (`/users/me`); create sub-users; **whitelist any IP for password-less proxy access** (`/whitelist/ip/upsert`); mint more API keys; register webhooks; open checkout sessions [K] |
| **Proxy password** (main user) | **Yes** | Unlimited use of the account's traffic, from any exit in any country, until the password is changed |
| Proxy username (main user) | Treat as **yes** | Half the login. It also looks derived from the login e-mail, so it is personal data [?] |
| A composed proxy string | **Yes** | The password, plus the exact exit (country + `sid`) an account uses |
| Sub-user credentials | **Yes** | Like the main password, but capped by the sub-user's `traffic_limit`, and revocable on its own |
| A whitelisted source IP | Sensitive | Whoever holds that address gets the entry's ports **with no password** |
| Gateway hosts and ports, location codes, OpenAPI schema | No | public |

## Rules

The same rules the Kookeey folder states, applied here:

1. **Never commit a secret.** This folder **is tracked**, so nothing in it may carry a real
   value. `settings/*.db` and `settings/config.json` are gitignored, and `G1`
   (`tools/ci_guards.py`) scans every tracked text file for a credential record or an
   assigned secret.
   > **Update 2026-10-11 (`GAP-A11`):** the credential sheets this doc set once referred to
   > (`credentials.txt`, `Durian  - ariful 1.csv`) **were committed and have now been removed**
   > from the tree and git-ignored; `.gitignore` blocks them by name. They remain in git
   > **history**, so any key they held — including the nodemaven key — **must be rotated**.
   > See `API DOCS/CREDENTIALS-REMOVED.md`.
2. **Never put a real value in Markdown**, this folder included. Write where a value lives, never
   the value.
3. **Never log one.** That covers the key, the password, and **any composed proxy URL or
   `host:port:user:pass` string**, which contain the password.
4. **Never paste one into a terminal.** Shell history and process listings keep it. Read secrets
   from a file inside the process, as the probes behind this folder did.
5. **Mask in reports**: length, and at most the first and last character. Never the middle.
6. **Never return one from the app's API to the page**. `secret=True` on the `CredentialField`
   enforces that for the dialog.

## Storage

| Where | What | Protection |
|---|---|---|
| `API DOCS & Ref/credentials.txt` line 22 | the API key | plaintext; gitignored; on this machine only |
| `settings/providers.db` (future) | key + gateway login, as a `KIND_PROXY` account | plaintext values, file mode 0600 (`provider_accounts._chmod_store`); gitignored [P] |
| `settings/geo-proxy.db` (future rows) | the proxy password, **in every row's `PASSWORD`** | gitignored; plaintext [P] |
| Account sidecars (`.json`) | the proxy tuple | **today `_sidecar_proxy` would store NodeMaven's password in clear** [P]. See [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md#4-sidecars-and-reopening). Sidecars get zipped and handed around |

## The API key [V]

- It is a **JWT** (HS256, `token_type: "access"`). Its `exp` claim passed on 2026-07-18, 30 minutes
  after issue, and **the key still works on 2026-09-18**. **Treat it as non-expiring**: it lasts
  until someone presses **Regenerate**.
- There are **no scopes** [K]. A sub-key minted at `POST /api-keys` has a name and an optional
  `expires_at`, and is presumably as powerful as the main key [?]. Its value is **revocation**: one
  sub-key per machine (desktop, laptop) can be killed without touching the other.
- This project only ever needs **reads** (`/account/`, `/users/me`, `/locations/*`, `/statistics/*`).
  Keep the client read-only. Nothing in a registration run should create sub-users, whitelist IPs
  or open checkouts.

### Rotating it

1. Profile → API Key → **Regenerate**. Whether the old token dies at once has not been tested [X].
   Assume it does.
2. Update `credentials.txt` and the provider account on **every machine**. Neither travels with the
   code.
3. Proxy strings are **not** affected. The key is not part of any proxy login.

## Use a sub-user

The cheapest real improvement, and it needs no code:

1. Proxy Setup → Users → create a sub-user for this app, e.g. `sabamobela_<machine>`. Username and
   password: 9–100 characters from `[A-Za-z0-9_]`.
2. Tick **Limit traffic** and set a cap. The sub-user stops at the cap, and the **cap is a spending
   limit** the app cannot exceed. `subuser.traffic_exhausted` fires when it is hit [K].
3. Paste the sub-user's username and password into the provider account (they override the fetched
   main login).

Result:

- A leaked sidecar or pool row exposes a **capped** credential.
- Changing that password kills only this app's strings, not the operator's other tools.
- `statistics/*?proxy_username=<sub-user>` gives this app's exact usage.

## Rotating the proxy password

"Changing the proxy password will stop all proxies generated previously from working" [K]. Do it
deliberately:

1. Proxy Setup → Users → ⋯ → Edit → Generate password → Save (or `PUT /sub-users/`).
2. Update the provider account on every machine, or blank the field so it is re-fetched.
3. Delete and re-stock the pool: every row's `PASSWORD` is now dead.
4. Reopen needs the live password (restore at dial time, as Kookeey's `_live_gateway_credential`
   does), or every stored account will fail with 407.

Expect a window where everything answers 407. The change propagating looks exactly like the outage.
See [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#3-every-exit-fails-with-407--socks5-authentication-failed).

## The whitelist entry

One entry exists, created **2026-07-20** [V]:

- source IP `37.111.x.x` → gateway **port 8082** → German mobile exit, HTTP, **no password**;
- on 2026-09-18 it **did not match this machine's public IP**, not even in the same /16.

Today that is harmless, because the account has no traffic and every request gets 402. **The moment
traffic is bought, anyone reaching NodeMaven from that address can spend it.** If the address is
dynamic, it may already belong to a stranger. If it is a mobile/CGNAT address, it is shared by
design.

**Action for the operator:** confirm the address is the other machine's **static** IP. Otherwise
delete the entry (Proxy Setup → IP Whitelist → Actions → Delete). This project authenticates by
username and password, and needs no whitelist.

## What this investigation did with secrets

- The key was read from `credentials.txt` **inside a Python process** and never printed, logged or
  placed on a command line. Every printed string was passed through a scrubber that replaced the
  key, username, password and composed proxy URLs with `***`.
- In the browser, values were only inspected as lengths, character classes or masked forms. The
  API-key tab was never screenshotted.
- Probes that needed a wrong credential used obvious fakes (`fakeuser_000`, `NOT_A_REAL_KEY_0000`).
- No write endpoint was called. No password was changed, no sub-user or key was created, and no
  whitelist entry was touched.

## Checklist before committing this folder

This repo has no secret scanner. Use a plain search: it should print nothing:

```bash
grep -rnE "eyJ[A-Za-z0-9_-]{20,}|x-api-key [A-Za-z0-9._-]{20,}|37\.111\.[0-9]+\.[0-9]+" \
  "API DOCS & Ref/nodemaven-Proxy Provider"
git check-ignore -v "API DOCS & Ref/credentials.txt"   # must print a .gitignore rule
```
