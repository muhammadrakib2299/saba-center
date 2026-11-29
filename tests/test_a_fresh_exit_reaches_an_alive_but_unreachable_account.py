"""*Fresh exit* and *Change exit* reach the account they exist for.

Verification never demotes liveness on a network failure, so an account whose exit died is
``alive`` *and* ``unreachable`` — the state a fresh exit is the recovery for. ``refuse_dial``
tested liveness alone and refused it as "working on the exit it has", while the header's
*Fresh exit* button queued the very same account: four controls, two answers.
"""

from __future__ import annotations

import pytest

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account
from app.server.services import inventory


def _account(verify_result: str) -> Account:
    return Account(
        phone="5215550000001",
        vault_path="accounts/5215550000001",
        availability=Availability.SELLABLE,
        liveness=Liveness.ALIVE,
        verify_result=verify_result,
        api_id=12345,
        api_hash_enc=b"sealed",
        # The exit it is working on. An account with none has nothing to keep (review T2).
        proxy_id=1,
    )


def test_an_unreachable_alive_account_may_be_re_exited() -> None:
    account = _account("unreachable")
    assert inventory.exit_in_doubt(account)
    inventory.refuse_dial(account, new_exit=True)  # no refusal


def test_a_working_account_keeps_its_exit() -> None:
    account = _account("alive")
    with pytest.raises(ConflictError) as refused:
        inventory.refuse_dial(account, new_exit=True)
    assert refused.value.code == "account.alive"
