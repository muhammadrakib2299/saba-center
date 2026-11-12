# Security

The threat model, what is encrypted and how, and the controls around the one irreversible
step live in [`docs/SECURITY.md`](docs/SECURITY.md); the 2026-11-01 review of the API surface,
the tunnel/LAN delivery path and the launchers is §4 of
[`docs/REVIEW-2026-11-01.md`](docs/REVIEW-2026-11-01.md).

**To report a vulnerability:** open a private security advisory on this repository (GitHub →
Security → Report a vulnerability) rather than a public issue. Include the route or file, the
steps, and what an attacker gains. This is a single-operator installation handling Telegram
credentials and money; a report that names the credential at risk gets fixed first.

**What never belongs in a commit:** a `.env`, a `.session`, a database, a sealed credential,
a private key, a recorded browser session, an API key of this app (`tgs_…`).
`scripts/scan_secrets.py` refuses them in the pre-commit hook and in CI; if one has already
been pushed, the only fix is rotation at the provider — for this app's own key, revoking it
under Settings → API keys — not a history rewrite.

**Dependencies.** Every pin is exact. CI blocks on `pip-audit --strict` and `npm audit
--audit-level=high`, and Dependabot proposes grouped weekly bumps that merge only when that gate
is green (`.github/dependabot.yml`, `ci.yml`). `python scripts/check.py` runs the same gate on a
desk. The 2026-11-01 review's open security items are tracked in
[`docs/TODO.md`](docs/TODO.md) — chiefly whether the app should run as Administrator at all
(§4.5/§4.6) and the plaintext LAN delivery link (§4.2), both the operator's decisions.
