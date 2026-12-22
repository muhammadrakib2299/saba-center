# Security

The threat model, what is encrypted and how, and the controls around the one irreversible
step live in [`docs/SECURITY.md`](docs/SECURITY.md); the 2026-11-01 review of the API surface,
the tunnel/LAN delivery path and the launchers is §4 of
[`docs/REVIEW-2026-11-01.md`](docs/REVIEW-2026-11-01.md).

**To report a vulnerability:** open a private security advisory on this repository (GitHub →
Security → Report a vulnerability) rather than a public issue. Include the route or file, the
steps, and what an attacker gains. The platform runs across hosted services (`center.sabamobela.com`,
`hub.sabamobela.com` — closed since 2026-12-22 until a new server stands,
[`docs/OPERATIONS.md`](docs/OPERATIONS.md) §13), team Windows installations, and `Saba MoBeLa Desktop`, handling Telegram
credentials and money; a report that names the credential at risk gets fixed first.

**What never belongs in a commit:** a `.env`, a `.session`, a database, a sealed credential,
a private key, a recorded browser session, an API key of this app (`tgs_…`).
`scripts/scan_secrets.py` refuses them in the pre-commit hook and in CI; if one has already
been pushed, the only fix is rotation at the provider — for this app's own key, revoking it
under **API keys** (`/api-keys`) on `center.sabamobela.com` — not a history rewrite.

**Dependencies & checks.** Every pin is exact. CI blocks on `pip-audit --strict` and `npm audit
--omit=dev --audit-level=high`, and Dependabot proposes grouped weekly bumps (`.github/dependabot.yml`,
`ci.yml`). `python scripts/check.py` runs the full suite locally including `pytest`, and `ci.yml`
runs it as the release gate (restored in `a648b248` after the `380aad73` skip). Plaintext LAN/tunnel delivery was removed in D219 (deliveries go to
`center.sabamobela.com` over HTTPS and seal into `app/hub/`); open security items remain tracked
in [`docs/TODO.md`](docs/TODO.md) and [`todo.md`](todo.md).
