"""*Try a fresh exit* and *Change proxy* are offered for the numbers the server gives one to.

``todo.md`` §53, 14. A number that works keeps its exit (**D175**), so the server refuses both for
it. The list offered them all the same, for one row and for fifty ticked ones, every one was
refused, and the answer was a green tick: *0 accounts queued*. The row says now why it takes no new
exit, in the words the refusal would use, from the one rule that refuses.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.server.domain.errors import AppError
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy
from app.server.services import inventory

PHONE = "15550000001"


@pytest.fixture
def session():
    from app.server.schema import ensure_schema

    ensure_schema()
    with session_scope() as opened:
        yield opened


CASES = {
    "works": ({}, "account.alive"),
    "did not answer": ({"verify_result": "unreachable"}, None),
    "never checked": ({"liveness": Liveness.UNKNOWN, "verify_result": None}, None),
    "has no exit": ({"proxy_id": None}, None),
    "in a run": ({"availability": Availability.OFFERED}, "account.offered"),
    "sold": ({"availability": Availability.SOLD}, "account.sold"),
    "Telegram asked it to wait": ({"flood_until": timedelta(hours=1)}, "account.flood_wait"),
}


@pytest.mark.parametrize("case", CASES)
def test_the_row_says_what_the_button_would_be_told(session, case):
    from app.server.api.routes.accounts import list_accounts

    changed, code = CASES[case]
    exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
    session.add(exit_)
    session.flush()
    fields = {
        "availability": Availability.SELLABLE,
        "liveness": Liveness.ALIVE,
        "verify_result": "alive",
        "proxy_id": exit_.id,
        **changed,
    }
    if "flood_until" in changed:
        fields["flood_until"] = utcnow() + changed["flood_until"]
    account = Account(
        phone=PHONE,
        vault_path="vault/1",
        api_id=6,
        api_hash_enc=b"hash",
        imported_at=utcnow(),
        **fields,
    )
    session.add(account)
    session.flush()

    try:
        inventory.refuse_dial(account, new_exit=True)
        refused = None
    except AppError as error:
        refused = error
    assert (refused.code if refused else None) == code

    (row,) = list_accounts(session=session, _="operator").items
    assert row.new_exit_refused == (str(refused) if refused else None)
