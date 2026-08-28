"""A total outage must say so, not sit behind a green dashboard.

On 2026-08-27 every exit began rejecting every account, and the app said nothing for sixteen
hours. Two silences combined:

* the scheduled proxy check runs at startup, when the vault is always locked, so it could only
  manage a bare TCP probe — and nothing looked for the `unknown` that leaves behind;
* an unreachable verify deliberately never demotes an account (**R5**: a proxy outage must not
  turn the whole stock dead in one sweep), so `alive` stood on a dial that never arrived, and
  nothing said so out loud.

The notices below are the two things that would have spoken. Each test reproduces the state the
database was actually in.
"""

from __future__ import annotations

import itertools

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.services import notifications

_fingerprint = itertools.count(1)
_phone = itertools.count(1)


def _proxy(session, health: str, last_code: str | None = None) -> Proxy:
    row = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-name",
        password_enc=b"sealed",
        credential_fingerprint=f"fp{next(_fingerprint)}",
        health=health,
        last_code=last_code,
    )
    session.add(row)
    session.flush()
    return row


def _account(session, *, liveness=Liveness.ALIVE, verify_result: str | None = None) -> Account:
    phone = f"3460000{next(_phone):04d}"
    row = Account(
        phone=phone,
        vault_path=f"data/vault/accounts/{phone}",
        liveness=liveness,
        availability=Availability.SELLABLE,
        country_iso="es",
        api_id=1,
        api_hash_enc=b"sealed",
        verify_result=verify_result,
    )
    session.add(row)
    session.flush()
    return row


def _keys(session) -> dict[str, dict]:
    return {n["key"]: n for n in notifications.collect(session)}


# --- the exit ------------------------------------------------------------------------


def test_an_exit_never_tested_with_its_credentials_is_announced(data_dir):
    """`unknown` is what a locked-vault check leaves behind. It used to be silent."""
    with session_scope() as session:
        _proxy(session, "unknown", last_code="tcp_only")
        notice = _keys(session)["unproven_exits"]
    assert notice["severity"] == "critical", "every exit unproven is not a warning"
    assert "never been tested" in notice["title"]
    assert "unknown, not good" in notice["detail"]


def test_one_unproven_exit_among_healthy_ones_is_only_a_warning(data_dir):
    with session_scope() as session:
        _proxy(session, "unknown")
        _proxy(session, "ok")
        notice = _keys(session)["unproven_exits"]
    assert notice["severity"] == "warning"
    assert notice["count"] == 1


def test_healthy_exits_say_nothing(data_dir):
    """The control. A notice that always fires is noise, and noise gets muted."""
    with session_scope() as session:
        _proxy(session, "ok")
        _proxy(session, "ok")
        keys = _keys(session)
    assert "unproven_exits" not in keys
    assert "dead_exits" not in keys


def test_dead_and_unproven_together_still_read_as_total(data_dir):
    """Half rejected, half never tested: nothing is proved to work, so it is critical."""
    with session_scope() as session:
        _proxy(session, "dead")
        _proxy(session, "unknown")
        keys = _keys(session)
    assert keys["unproven_exits"]["severity"] == "critical"
    assert keys["dead_exits"]["severity"] == "warning", "1 of 2 dead is not all of them"


# --- the inventory -------------------------------------------------------------------


def test_accounts_alive_on_a_dial_that_failed_are_announced(data_dir):
    """The exact state of 2026-08-28: five accounts reading alive, none of them reachable."""
    with session_scope() as session:
        for _ in range(5):
            _account(session, verify_result="unreachable")
        notice = _keys(session)["verification_stale"]
    assert notice["severity"] == "critical"
    assert notice["count"] == 5
    assert "never arrived" in notice["title"]


def test_a_genuinely_verified_account_says_nothing(data_dir):
    with session_scope() as session:
        _account(session, verify_result="alive")
        assert "verification_stale" not in _keys(session)


def test_a_dead_account_is_not_counted_as_a_stale_verification(data_dir):
    """`dead` is a fact about the account; `unreachable` is a fact about the network. Only the
    second one is a lie waiting to be believed."""
    with session_scope() as session:
        _account(session, liveness=Liveness.DEAD, verify_result="dead")
        assert "verification_stale" not in _keys(session)


def test_the_outage_produces_both_notices_at_once(data_dir):
    """End to end, as the database actually looked: exits unproven, accounts still 'alive'."""
    with session_scope() as session:
        for _ in range(8):
            _proxy(session, "unknown", last_code="tcp_only")
        for _ in range(5):
            _account(session, verify_result="unreachable")
        keys = _keys(session)

    assert keys["unproven_exits"]["severity"] == "critical"
    assert keys["verification_stale"]["severity"] == "critical"
    # And they sort to the top, because a feed that buries this is the same silence again.
    top = [n["key"] for n in notifications.collect(session) if n["severity"] == "critical"]
    assert "unproven_exits" in top and "verification_stale" in top
