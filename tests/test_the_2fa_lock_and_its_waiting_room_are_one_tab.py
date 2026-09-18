"""*2FA* and *Waiting* are one tab, because they are one mechanism (D59).

Asked for 2026-09-15: *"2Fa + waiting - combine make one give me the name 2Fa Waiting"*.

They were two tabs answering one question. **2FA** (``availability = locked_2fa``) is the
problem: Telegram wants a cloud two-step password the sidecar never carried and nobody here
holds, so the account cannot be sold. **Waiting** (``disposition = waiting``) is the way out:
``account.resetPassword`` is running Telegram's seven days, after which the account comes back
sellable and re-verified. The same number moves from the first to the second by one click in
its own drawer — and until now that click made it vanish from the tab the operator was looking
at and reappear under another one further along the bar.

The filter behind the tab is the only **or** in :func:`inventory._apply`, and it has to be:
``locked_2fa`` is an availability and ``waiting`` a disposition, the two are ``and``ed, and a
``locked_2fa`` account carries no disposition at all — so ``?availability=locked_2fa&
disposition=waiting`` matches nothing. That is what makes this a server-side filter rather
than two query parameters the browser could already have sent.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.phones import mask
from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account
from app.server.services import inventory
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
LOCKED = "584247813563"
WAITING_2FA = "34633793013"
WAITING_HAND = "963958112718"
SELLABLE = "584140612015"
DEAD = "584145613882"
ALL = [LOCKED, WAITING_2FA, WAITING_HAND, SELLABLE, DEAD]


def _world(tmp_path: Path) -> None:
    """One of each population the tab has to separate."""
    source = tmp_path / "delivery"
    for phone in ALL:
        make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        for phone in ALL:
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account is not None
            account.availability = Availability.SELLABLE
            account.liveness = Liveness.ALIVE

        # Telegram wants a password we do not hold: the problem.
        locked = inventory.get_account(session, LOCKED)
        locked.twofa_present = True
        locked.availability = Availability.LOCKED_2FA

        # The way out, running: Telegram's seven days.
        inventory.set_availability(
            session,
            inventory.get_account(session, WAITING_2FA),
            Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
            until=utcnow() + timedelta(days=7),
            kind="twofa_reset",
        )
        # A Waiting the operator applied by hand — no kind, and it belongs here too.
        inventory.set_availability(
            session,
            inventory.get_account(session, WAITING_HAND),
            Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
        )
        # A fate that is not waiting for anything.
        inventory.set_availability(
            session,
            inventory.get_account(session, DEAD),
            Availability.QUARANTINED,
            disposition=AccountDisposition.DEAD,
        )


def _phones(session, **kwargs) -> list[str]:
    rows, _total = inventory.list_accounts(
        session, inventory.AccountFilter(**kwargs), page=1, page_size=50
    )
    return sorted(a.phone for a in rows)


# ------------------------------------------------------------------ the filter


def test_the_tab_gathers_the_locked_and_the_waiting(data_dir: Path, tmp_path: Path) -> None:
    _world(tmp_path)

    with session_scope() as session:
        assert _phones(session, twofa_waiting=True) == sorted([LOCKED, WAITING_2FA, WAITING_HAND])


def test_it_is_an_or_and_the_two_fields_alone_cannot_say_it(data_dir: Path, tmp_path: Path) -> None:
    """Why this is a filter and not two query parameters: ``and`` gives the empty set."""
    _world(tmp_path)

    with session_scope() as session:
        both = _phones(session, availability=["locked_2fa"], disposition=["waiting"])
    assert both == [], "the two existing filters are ANDed, so together they match nothing"


def test_it_leaves_every_other_population_alone(data_dir: Path, tmp_path: Path) -> None:
    _world(tmp_path)

    with session_scope() as session:
        gathered = _phones(session, twofa_waiting=True)
    assert SELLABLE not in gathered, "stock that can be sold is not a 2FA problem"
    assert DEAD not in gathered, "a fate that is not waiting for anything stays out"


def test_the_count_matches_what_the_tab_adds_up(data_dir: Path, tmp_path: Path) -> None:
    """The tab's own count is ``by_availability.locked_2fa + by_disposition.waiting``.

    The two sets are disjoint by construction — ``waiting`` implies ``quarantined`` — so the
    label can be a sum rather than a third query, and this is the test that says so.
    """
    _world(tmp_path)

    with session_scope() as session:
        stats = inventory.stats(session)
        _rows, total = inventory.list_accounts(
            session, inventory.AccountFilter(twofa_waiting=True), page=1, page_size=50
        )

    locked = stats["by_availability"].get("locked_2fa", 0)
    waiting = stats["by_disposition"].get("waiting", 0)
    assert (locked, waiting) == (1, 2)
    assert total == locked + waiting


# ------------------------------------------------------------------ the routes


def test_the_list_route_answers_the_tab(client: TestClient, data_dir: Path, tmp_path: Path) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _world(tmp_path)

    body = client.get("/api/v1/accounts", params={"twofa_waiting": "true"}).json()

    assert body["total"] == 3
    assert sorted(row["phone"] for row in body["items"]) == sorted(
        [LOCKED, WAITING_2FA, WAITING_HAND]
    )


def test_the_export_carries_the_same_filter(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    """A column the screen shows and the export drops is a spreadsheet that cannot answer
    the question the screen just taught the operator to ask (§214's rule, applied to a tab)."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _world(tmp_path)

    csv = client.get("/api/v1/accounts/export.csv", params={"twofa_waiting": "true"}).text

    assert csv.count("\n") == 4, "a header and three rows"
    # The export masks the number unless `?reveal=true` is asked for, so the rows are
    # identified the way the file itself identifies them.
    for phone in (LOCKED, WAITING_2FA, WAITING_HAND):
        assert mask(phone) in csv
    for phone in (SELLABLE, DEAD):
        assert mask(phone) not in csv
    assert csv.count("locked_2fa") == 1 and csv.count(",waiting,") == 2


# --------------------------------------------- the wall: never signed in, unrecoverable (§240)


def _wall_world(tmp_path: Path) -> None:
    """The same world, with the DEAD account made a cloud-password-wall session — dead, and
    unrecoverable because it was never signed in (a reset needs a signed-in session)."""
    _world(tmp_path)
    with session_scope() as session:
        inventory.get_account(session, DEAD).twofa_wall = True


def test_the_wall_filter_isolates_the_never_signed_in(data_dir: Path, tmp_path: Path) -> None:
    """A wall session sits in Dead beside the genuinely-revoked. `?twofa_wall=true` is how the
    operator tells the two apart — the pill on the row and the count come off the same fact."""
    _wall_world(tmp_path)

    with session_scope() as session:
        assert _phones(session, twofa_wall=True) == [DEAD]
        # It is still a dead account; the flag is an orthogonal fact, not a separate tab.
        assert DEAD in _phones(session, disposition=["dead"])
        assert inventory.stats(session)["twofa_wall"] == 1


def test_the_list_route_answers_the_wall_filter(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _wall_world(tmp_path)

    body = client.get("/api/v1/accounts", params={"twofa_wall": "true"}).json()

    assert body["total"] == 1
    assert body["items"][0]["phone"] == DEAD
    assert body["items"][0]["twofa_wall"] is True, "the row carries the fact the pill draws"
