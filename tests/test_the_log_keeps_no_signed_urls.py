"""The HTTP client's request lines stay out of the log (2026-11-09).

``httpx`` logs every request's full URL at INFO. The kookeey balance reads carry their signature
in the query string, so the first live read put two signed URLs in ``data/logs/app.jsonl``
(``bugs.md``, Low). ``configure_logging`` now quiets ``httpx`` and ``httpcore`` the way it quiets
Telethon and Alembic — raising their level to at least WARNING, so INFO narration (the signed
URLs among it) is dropped while a refused connection still gets its line.

Judged on the loggers' own levels, through ``getEffectiveLevel`` — which reads only the level set
on the logger and its parents, not ``logging.disable`` or a logger's ``.disabled`` flag. That is
deliberate: both of those are global and another test in the suite leaves them set (a ``dictConfig``
with ``disable_existing_loggers`` turns every existing logger ``.disabled`` on), so an emit-and-
capture test flaked between running alone and running in the full suite. The level is the contract
``configure_logging`` owns, and the level is what this asserts.
"""

from __future__ import annotations

import logging

from app.server.infra.logging import configure_logging


def test_the_http_client_is_quieted_to_warning() -> None:
    configure_logging()
    for name in ("httpx", "httpcore"):
        level = logging.getLogger(name).getEffectiveLevel()
        # Above INFO, so every request line it narrates at INFO — the signed kookeey URLs among
        # them — is dropped before it is ever formatted.
        assert level > logging.INFO, f"{name} still narrates its requests at INFO"
        # At or below WARNING, so a refused connection or an auth failure still reaches the log.
        assert level <= logging.WARNING, f"{name}'s warnings were lost too"
