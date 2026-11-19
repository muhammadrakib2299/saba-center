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

Not yet: PostgreSQL and row-level security (H-10), installations (H-12), the event log (H-13),
the WebSocket (H-14).
"""
