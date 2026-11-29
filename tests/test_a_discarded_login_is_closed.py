# ruff: noqa: F811 — see the import of `env` below
"""A sign-in the flow is done with closes its Telethon client.

Cancel, expiry and a second *Send the code* used to drop the pending entry and leave the
client behind it connected — receive loop running, SQLite handle on the ``.session`` file
open — while the next ``start_login`` opened a second client on the same file: the two
clients on one session file that **B23** exists to prevent.
"""

from __future__ import annotations

import pytest
from test_run_offers_end_to_end import env  # noqa: F401 — the in-memory Telegram and a database

from app.server.services import sellers

PHONE = "8801700000002"


@pytest.fixture(autouse=True)
def _no_pending_logins():
    """The pending-login registry is process-wide; this file leaves it as it found it."""
    sellers._pending.clear()
    yield
    sellers._pending.clear()


def _closes(env) -> int:
    return sum(1 for call in env["gw"].seller_calls if call == ("close", PHONE))


async def test_cancel_closes_the_pending_session(env) -> None:
    answer = await sellers.start_login(PHONE)
    assert answer["status"] == "code_sent"
    assert _closes(env) == 0

    await sellers.cancel_login(answer["login_id"])

    assert _closes(env) == 1
    assert sellers.pending_count() == 0


async def test_a_second_code_request_closes_the_first(env) -> None:
    first = await sellers.start_login(PHONE)
    second = await sellers.start_login(PHONE)

    assert first["login_id"] != second["login_id"]
    assert _closes(env) == 1
    assert sellers.pending_count() == 1
    await sellers.cancel_login(second["login_id"])
    assert _closes(env) == 2
