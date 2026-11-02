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
a private key, a recorded browser session. `scripts/scan_secrets.py` refuses them in the
pre-commit hook and in CI; if one has already been pushed, the only fix is rotation at the
provider, not a history rewrite.
