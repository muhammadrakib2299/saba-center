# kookeey

One of the two proxy providers accounts dial through; NodeMaven is the other
(`docs/nodemaven/`), and an exit is composed from either. When this was written kookeey was the
only one, so a kookeey outage was a *total* outage (**R5**); this folder exists to make that
dependency legible rather than folklore.

Written 2026-08-28, from the live account — not from generic kookeey marketing pages. Every
claim is tagged with where it came from:

| Tag | Meaning |
|---|---|
| **[K]** | Confirmed in the kookeey client area or its API documentation |
| **[P]** | Confirmed in this project's code or database |
| **[V]** | Verified empirically — a real dial against the live exit |
| **[?]** | Inferred, not confirmed. Treat as a hypothesis |
| **[X]** | Still unknown; needs the provider or an experiment |

## The one thing to understand

kookeey's residential product has **no per-account provisioning**. There is nothing to create,
no port to allocate, no proxy object with a lifecycle. **The credential *is* the proxy** [K][V]:

```
host     gate.kookeey.info
port     1000
username <developer id>-<security name>
password <security pass>-<iso code>-<session>[-<rotate time>]
```

Country selection, session stickiness and rotation are all encoded in that password string.
Change the string, get a different exit. That is the whole model.

The consequence that cost this project three sessions: the two **security** halves are a single
**account-wide** setting. Change it in the dashboard and every credential ever written into a
sidecar dies at once — *both* halves, not just the password.

## Documents

| # | Document | What it answers |
|---|---|---|
| 1 | [`ACCOUNT_CONFIGURATION.md`](ACCOUNT_CONFIGURATION.md) | The account's real configuration, where each value lives in the UI, and the environment variables that carry them. No secrets. |
| 2 | [`DYNAMIC_PROXY.md`](DYNAMIC_PROXY.md) | The credential grammar in full: every segment, what it selects, and how rotation and sticky sessions work. |
| 3 | [`PROXY_WORKFLOW.md`](PROXY_WORKFLOW.md) | The lifecycle end to end — sidecar → resolve → store → dial → health → readiness. |
| 4 | [`API_REFERENCE.md`](API_REFERENCE.md) | kookeey's HTTP API: signing, endpoints, responses, error codes. **This project does not use it** — see the document for why, and what it would be for. |
| 5 | [`PROJECT_INTEGRATION.md`](PROJECT_INTEGRATION.md) | Exactly where kookeey touches this codebase: files, functions, settings, jobs, vault. |
| 6 | [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Symptom → cause → fix, starting with the one that actually happened. |
| 7 | [`SECURITY.md`](SECURITY.md) | Secret handling, what is in git history, rotation, masking rules. |

## The 2026-08-27 outage, in three lines

Every exit began rejecting every account. The password was not the problem: a password
generated that minute by kookeey's own Proxy Generator **still failed** under the sidecar's
username [V]. The account's **security name** had changed, the sidecars still carried the old
one, and the code could only ever rewrite the password half.

Fixed by `TGSELL_KOOKEEY_SECURITY_NAME` and `resolve_username()`. Full account in
[`TROUBLESHOOTING.md`](TROUBLESHOOTING.md#1-every-exit-reports-auth_failed-at-once).
