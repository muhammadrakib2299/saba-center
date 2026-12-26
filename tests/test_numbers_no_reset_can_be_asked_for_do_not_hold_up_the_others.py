"""The hourly pass over 2FA Waiting reaches every number it can ask a reset for.

It takes the first 25 by age and asks Telegram for the reset of each. A number the registrator
marked *protected* is in 2FA Waiting without ever having been dialled, and one without an exit
cannot be: for both the asking is refused, and both stay where they are. 25 of them, older than the
rest, were the whole pass, every hour, and no other number's reset was ever started (2026-12-26,
`todo.md` §56.1).
"""

from __future__ import annotations

import pytest

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.schema import ensure_schema
from app.server.services import cloud_password


def _waiting(phone: str, **other) -> Account:
    return Account(
        phone=phone,
        vault_path=f"accounts/{phone}",
        api_id=12345,
        api_hash_enc=b"made-up",
        availability=Availability.LOCKED_2FA,
        twofa_present=True,
        **other,
    )


@pytest.mark.parametrize("why", ["never dialled", "no exit"])
def test_a_number_that_can_be_asked_for_is_reached_past_those_that_cannot(why) -> None:
    ensure_schema()
    with session_scope() as session:
        an_exit = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(an_exit)
        session.flush()
        for n in range(3):
            if why == "no exit":
                refused = {"liveness": Liveness.ALIVE, "proxy_id": None}
            else:
                refused = {"liveness": Liveness.UNKNOWN, "proxy_id": an_exit.id}
            session.add(_waiting(f"1555000300{n}", **refused))
            session.flush()
        session.add(_waiting("15550003009", liveness=Liveness.ALIVE, proxy_id=an_exit.id))

    with session_scope() as session:
        assert cloud_password.sweep(session, limit=3)["queued"] == ["15550003009"]
