"""Who is calling, for a test that calls a route's own function.

A route that has to know *who* is asking takes a ``Principal`` — whether it is a person or a
program's key decides what a live run, a sign-out or a secret will do (review §7 item 6).
These are the two callers there are. Not a test module: nothing here is collected.
"""

from __future__ import annotations

from app.server.services import permissions
from app.server.services.auth import Principal


def a_person() -> Principal:
    """The owner, signed in: holds every permission."""
    return Principal(
        kind="user",
        user_id=1,
        username="owner",
        role="owner",
        permissions=frozenset(permissions.ALL),
        session_id="a-session",
        token="a-token",
    )


def a_program(*scopes: str) -> Principal:
    """A program's key, holding ``scopes`` — ``sell.run`` when none are named."""
    return Principal(
        kind="key",
        user_id=None,
        username="key:price-bot",
        role="api_key",
        permissions=frozenset(scopes or ("sell.run",)),
        session_id="key-abcd1234",
        token="",
    )
