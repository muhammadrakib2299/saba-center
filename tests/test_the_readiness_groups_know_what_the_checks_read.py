"""A readiness check that reads something new about an account has to tell the grouped count.

The counts over a whole inventory (``readiness.tally``, D264) judge **one account of each
kind** and multiply, and a kind is everything the checks read about an account
(``readiness._signature``). That holds only while the two agree: a check that starts reading
a column the signature does not carry would put accounts that differ in it into one group,
and the header's *Ready* would be wrong with nothing failing.

So every account of the test inventory is put through the checks behind a wrapper that notes
each attribute read, and anything not on the list below fails here — with the two places to
change named in the message. ``tests/test_a_large_inventory_is_counted_by_groups.py`` holds
the other half: that the grouped count *is* the per-account count.
"""

from __future__ import annotations

from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    SETTINGS,
    _schema,  # noqa: F401 — the fixture
    inventory_of,
)

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account
from app.server.services import app_settings, readiness

#: What the checks read from an account, and the part of ``readiness._signature`` that carries
#: it. ``None`` is the account's own name, which no group needs: it is how the per-number
#: facts (which buyers have seen it, whether a clear is open) are looked up, and those are
#: the signature's ``seen`` and ``clearing``.
CARRIED_BY = {
    "id": None,
    "phone": None,
    "dialable": "dialable",  # api_id and api_hash_enc
    "proxy_id": "exit_ok",
    "flood_wait_left": "waiting",  # flood_until against now
    "flood_until": "waiting",
    "verify_result": "unreachable",
    "liveness": "liveness",
    "last_verified_at": "too_old",
    "other_sessions": "others",
    "session_created_at": "others",
    "cloud_password_gap": "password",  # twofa_present, twofa_password_enc, twofa_wall
    "cloud_password_unreachable": "wall",
    "twofa_present": "password",
    "twofa_password_enc": "password_held",
    "scrubbed_at": "uncleared",
    "country_iso": "country",
}


class Watched:
    """An account that notes every attribute a check reads from it."""

    def __init__(self, account: Account, read: set[str]) -> None:
        object.__setattr__(self, "_account", account)
        object.__setattr__(self, "_read", read)

    def __getattr__(self, name: str):
        self._read.add(name)
        return getattr(self._account, name)


def _what_the_checks_read() -> set[str]:
    read: set[str] = set()
    with session_scope() as session:
        accounts = list(session.scalars(select(Account).where(Account.deleted_at.is_(None))))
        now = utcnow()
        prices = readiness._price_index(session)
        full = readiness._full_pairs(session, now)
        spent = readiness._spent_index(session, accounts)
        clears = readiness._clears(session, accounts)
        proxies = readiness._proxies_of(session, accounts)
        for account in accounts:
            readiness.for_account(
                session,
                Watched(account, read),  # type: ignore[arg-type]
                prices=prices,
                full=full,
                spent=spent,
                clears=clears,
                proxies=proxies,
                now=now,
            )
    return read


def test_every_fact_a_check_reads_is_part_of_the_kind():
    inventory_of(300)
    read: set[str] = set()
    for settings in SETTINGS:
        with session_scope() as session:
            for key in (
                "clear_new_stock_automatically",
                "sole_possession_before_handover",
                "offer_shared_accounts",
            ):
                app_settings.set_value(
                    session, key, settings.get(key, app_settings.default_for(key))
                )
        app_settings.reset_cache()
        read |= _what_the_checks_read()

    unknown = sorted(read - set(CARRIED_BY))
    assert not unknown, (
        f"a readiness check now reads {unknown} from an account. Carry it in "
        "readiness._signature (and name it in readiness._SIGNATURE), then add it to CARRIED_BY "
        "here — otherwise the counts by groups put accounts that differ in it together."
    )
    # And the list is not wider than the truth: each name on it is really read.
    assert set(CARRIED_BY) <= read, sorted(set(CARRIED_BY) - read)
    assert {part for part in CARRIED_BY.values() if part} <= set(readiness._SIGNATURE)
