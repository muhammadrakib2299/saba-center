"""A *Waiting* fate says when it ends — every one of them, including the operator's own.

Found 2026-09-15, reading the live database: ``+584247813563`` sat ``quarantined · waiting``
with ``waiting_until`` **and** ``waiting_kind`` both NULL, and nothing in the app would ever
have moved it. :func:`possession.sweep` — the hourly pass whose whole job is putting a Waiting
account back — selects on ``waiting_until IS NOT NULL``, so a row with no date is invisible to
the one job that exists to release it.

It was not an exotic row. The *Waiting* button in the fate grid is a single click that sends no
date at all (``ManualSell.FATE_OPTIONS`` → ``client.bulk``), and ``BulkAction.until`` defaults
to ``None`` — so **every** hand-applied Waiting was stranded, permanently, in the one fate whose
own docstring calls it "the one fate that is expected to end: the note carries the date, and
Release puts it back". The note carried no date, and nothing put it back.

The two callers that park *with* a date — :func:`cloud_password.park` (Telegram's seven days)
and :func:`possession.park_until_alone` (Telegram's day) — were never affected, which is exactly
why this survived so long: the fourteen rows waiting on a real cloud-password reset all had
their date and swept correctly, so the mechanism looked sound from every angle but this one.

The fix is in :func:`inventory.set_availability`, the single place an account changes
availability, so it covers the route, the two services and anything written later.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account
from app.server.services import inventory, possession
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONES = ["584247813563", "34633793013", "963958112718"]


def _import(tmp_path: Path, phones: list[str]) -> None:
    source = tmp_path / "delivery"
    for phone in phones:
        make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)


def _sellable(phone: str) -> None:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        account.availability = Availability.SELLABLE
        account.liveness = Liveness.ALIVE


def _account(phone: str) -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


def _park_by_hand(phone: str, *, until=None) -> None:
    """What the fate grid's *Waiting* button does: a fate, and — until now — no date."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
            until=until,
        )


# ------------------------------------------------------------------ the service


def test_a_hand_parked_account_gets_a_date(data_dir: Path, tmp_path: Path) -> None:
    """The fault itself: a Waiting fate with no date used to store NULL and strand the row."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    _park_by_hand(PHONES[0])

    account = _account(PHONES[0])
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_until is not None, "a fate expected to end must say when"
    expected = utcnow() + inventory.HAND_WAIT
    assert abs((account.waiting_until - expected).total_seconds()) < 5


def test_the_date_the_operator_typed_wins(data_dir: Path, tmp_path: Path) -> None:
    """The control. A supplied date is stored exactly, never replaced by the default."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])
    chosen = utcnow() + timedelta(days=30)

    _park_by_hand(PHONES[0], until=chosen)

    stored = _account(PHONES[0]).waiting_until
    assert stored is not None
    assert abs((stored - chosen).total_seconds()) < 1, "the typed date, not the default"
    assert abs((stored - (utcnow() + inventory.HAND_WAIT)).total_seconds()) > 60


def test_a_hand_parked_account_names_no_kind(data_dir: Path, tmp_path: Path) -> None:
    """``waiting_kind`` stays null — "a date the operator typed", per ``AccountSummary``.

    It matters to the sweep: a null kind releases the account to *sellable*, where
    ``twofa_reset`` instead asks Telegram again and lets its answer decide.
    """
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    _park_by_hand(PHONES[0])

    assert _account(PHONES[0]).waiting_kind is None


def test_every_other_fate_still_carries_no_date(data_dir: Path, tmp_path: Path) -> None:
    """Only *Waiting* ends by itself. A date on *Dead* would be a release nobody asked for."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.DEAD,
        )

    assert _account(PHONES[0]).waiting_until is None


def test_releasing_clears_the_date(data_dir: Path, tmp_path: Path) -> None:
    """The control on the way out: a fate is reversible, and the date goes with it."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])
    _park_by_hand(PHONES[0])

    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])
        inventory.set_availability(session, account, Availability.SELLABLE)

    account = _account(PHONES[0])
    assert account.waiting_until is None and account.disposition is None


# ------------------------------------------------------------------ the sweep


def test_the_sweep_finds_a_hand_parked_account_when_its_wait_is_up(
    data_dir: Path, tmp_path: Path
) -> None:
    """End to end, and the whole point: the hourly pass can now see the row at all."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])
    _park_by_hand(PHONES[0])

    # The day comes.
    with session_scope() as session:
        inventory.get_account(session, PHONES[0]).waiting_until = utcnow() - timedelta(minutes=1)
    with session_scope() as session:
        report = possession.sweep(session)

    assert report["released"] == [PHONES[0]]
    assert _account(PHONES[0]).availability is Availability.SELLABLE


def test_no_waiting_row_is_invisible_to_the_sweep(data_dir: Path, tmp_path: Path) -> None:
    """The invariant, stated over the population rather than one row.

    Whatever parked it — the operator's button, a cloud-password reset, a sessions reset —
    a *Waiting* account has a date, because the only job that releases one selects on it.
    """
    _import(tmp_path, PHONES)
    for phone in PHONES:
        _sellable(phone)

    _park_by_hand(PHONES[0])
    _park_by_hand(PHONES[1], until=utcnow() + timedelta(days=2))
    with session_scope() as session:
        possession.park_until_alone(
            session, inventory.get_account(session, PHONES[2]), None, actor="test"
        )

    with session_scope() as session:
        stranded = session.scalars(
            select(Account).where(
                Account.disposition == AccountDisposition.WAITING,
                Account.waiting_until.is_(None),
            )
        ).all()
    assert [a.phone for a in stranded] == []


# ------------------------------------------------------------------ the button


def test_the_waiting_button_parks_with_a_date(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    """The route the fate grid actually calls, with the body it actually sends."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    response = client.post(
        "/api/v1/accounts/bulk",
        json={"action": "waiting", "phones": [PHONES[0]], "until": None},
        headers=CSRF,
    )

    assert response.status_code == 200
    assert response.json()["changed"] == 1
    account = _account(PHONES[0])
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_until is not None, "the one-click button stranded the row"
