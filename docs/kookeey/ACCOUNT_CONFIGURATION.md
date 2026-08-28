# Account configuration

The real configuration of the kookeey account this project dials through, read from the live
client area on **2026-08-28**. **No secret value appears in this file, and none may be added.**

## The account [K]

| | |
|---|---|
| Login | `sislam4026@gmail.com` |
| Account level | Normal Account |
| Registered | 2025-03-22 |
| **Developer ID** | **`8851089`** — not a secret; it is the first segment of every proxy username |
| Developer Token | Present. 48 characters. **Secret** — see below |
| Certification | **Uncertified** (an unverified account; kookeey offers discounts and extra resource for verifying) |
| Balance | ¥1.76 at time of writing — low, but see *What is not a problem* |

## The residential plan [K]

| | |
|---|---|
| Plan | **Starter** |
| Expires | **2026-09-23 10:14** |
| Traffic left | **1.58 GB** of the purchased allowance |
| Dedicated ports allocated | **0 / 30** |
| Default gateway | **`gate.kookeey.info`**, port **1000** |
| Protocols | HTTP(S) and **SOCKS5** — this project uses SOCKS5 |

`0/30` matters: the account allocates **no dedicated ports**, and the *Residential proxy* list
is empty. Everything runs through the shared gateway, where the credential encodes the exit.
See [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md).

## The Security identity — the important part [K][V]

Found at **Residential → Proxy Generator → Security**, shown as two values with a *Change* link:

| Shown as | Role | Appears in |
|---|---|---|
| **Proxy username** | the *security name* | second segment of the proxy **username** |
| **Proxy password** | the *security pass* | first segment of the proxy **password** |

This is **one account-wide identity**, not per proxy and not per account-in-inventory. Changing
it invalidates every credential previously issued or written into a sidecar — **both halves**.

> **This is what broke the project on 2026-08-27.** The security name changed; sidecars kept the
> old one; the code only ever rewrote the password. See
> [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#1-every-exit-reports-auth_failed-at-once).

Constraints kookeey enforces on these values [K], from API error codes `30063`/`30064`:

- username: 6–16 characters, letters and digits, case-insensitive
- password: 8–24 characters, letters and digits, case-insensitive

## Environment variables [P]

Both live in `.env`, which is **gitignored**. Neither is written to the database, logged, shown
in the UI, or included in an export.

```text
# Security -> Proxy password (first segment of the proxy password)
TGSELL_KOOKEEY_MASTER_PASSWORD=<security-pass>

# Security -> Proxy username (segment after the developer id)
TGSELL_KOOKEEY_SECURITY_NAME=<security-name>
```

| Variable | Maps to | Required? |
|---|---|---|
| `TGSELL_KOOKEEY_MASTER_PASSWORD` | Security → Proxy **password** | Yes, whenever sidecars carry the `KOOKEEY_AUTHPWD-…` template |
| `TGSELL_KOOKEEY_SECURITY_NAME` | Security → Proxy **username** | Yes, whenever the security name has changed since the sidecars were written |

`TGSELL_KOOKEEY_MASTER_PASSWORD` keeps its historical name so existing `.env` files keep
working; it has always been the security pass, and the name predates understanding that.

**There is no `KOOKEEY_DEVELOPER_ID` or `KOOKEEY_DEVELOPER_TOKEN` variable**, because this
project does not call the kookeey HTTP API at all. See
[`API_REFERENCE.md`](API_REFERENCE.md#does-this-project-use-the-api). If that changes, add
`TGSELL_KOOKEEY_DEVELOPER_ID` and `TGSELL_KOOKEEY_DEVELOPER_TOKEN` alongside the two above.

## Where each value comes from

| Value | Where to find it | Secret? |
|---|---|---|
| Developer ID | Account and Setting → Account setting → *Developer ID* | No |
| Developer Token | Account and Setting → Account setting → *Developer Token* (masked; eye icon reveals, *Refresh* rotates) | **Yes** |
| Security name | Residential → Proxy Generator → *Security* → Proxy username | Treat as **yes** |
| Security pass | Residential → Proxy Generator → *Security* → Proxy password | **Yes** |
| Gateway host/port | Residential → Proxy Generator → *Proxy gateway* | No |

## What is **not** a problem [V]

Ruled out by evidence, so nobody re-investigates them:

- **Balance (¥1.76).** Low, but residential traffic is pre-purchased; 1.58 GB remains and the
  plan runs to 2026-09-23. Dials succeed today.
- **Plan expiry.** Not until 2026-09-23.
- **IP whitelist.** The gateway authenticates by credential, and credential auth is enabled —
  proved by a successful dial. `openauth` was never the issue.
- **Uncertified account.** Costs discounts and bonus traffic, not access.
- **Mainland-China restriction** ("All of the kookeey proxies should be used in the network
  outside of mainland China"). Noted; not applicable here.

## Credential status, at the time of writing

| Item | Status |
|---|---|
| Developer ID found | Yes — `8851089`, matches the prefix of every sidecar username [P] |
| Developer Token found | Yes — present and revealed in the client area; **not needed by this project** |
| Security name configured in `.env` | **Yes** |
| Security pass configured in `.env` | **Yes** |
| Authentication verified | **Yes — 9 of 9 real sidecars reached Telegram through their own country exit** [V] |
