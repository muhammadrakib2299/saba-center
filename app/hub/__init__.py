"""The hub: `center.sabamobela.com` as the source of truth (D182).

A service of its own, beside the desktop app rather than inside it: it holds the accounts, the
leases, the encrypted files and the one event log for many tenants, and runs no Telegram work.
Desktops connect to it at `hub.sabamobela.com`; staff see it at `center.sabamobela.com`. The
whole design is `docs/superpowers/specs/2026-11-20-saba-platform-design.md`; the task list is
`todo.md`, *The hub* (H-).

Built so far:

- `auth/` (H-11): who is calling. A program presents an access token the website signed with
  Ed25519 (D184), checked here against the website's published keys, and a DPoP proof signed by
  the installation's own key (D186, RFC 9449), checked against the key the token is bound to.
- `main.py` (H-10): the application, its health, and the one dependency every program route
  uses (`require_installation`).
- `db.py`, `models.py`, `migrations/` (H-10): the hub's own PostgreSQL (D193, D199) -- every
  client's rows behind row-level security keyed by the transaction's own tenant (D188), and the
  DPoP proof ids every hub process shares.
- `installations.py` (H-12): each desktop installation recorded at its first contact, kept up
  to date after, and refused once revoked or when the token does not match it (D200).

- `events.py` (H-13): the one central log -- every installation's events kept once, in one
  hash chain, append-only, partitioned by month (`POST /hub/v1/events`, D201).

Not yet: the WebSocket (H-14).
"""
