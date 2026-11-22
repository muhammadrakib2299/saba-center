# ruff: noqa: F811 — see the import of `client` below
"""A sidecar with no API credentials borrows the delivery's own instead of being shelved.

Operator, 2026-11-18, of `D:\\SABA MoBeLa V0.1\\sessions\\active`: *"here have 58 accounts … but
after import why 44 account shows alive"*. Two of the fourteen were never asked at all. Their
`.json` carried a number, a name, a country and **their own kookeey exit** — and no `api_id`,
so `build_credential` could not make a client and the importer shelved the pair as *broken*.
Both sessions were 28 KB and perfectly readable, and the other 56 files in the same folder all
said `api_id 6`.

The importer already borrows a delivery's own pair for a session that arrives with **no**
sidecar (`delivery_credentials`): its neighbours are the honest place to look, because a
registrator writes one application id across a delivery. The same reading applies to a file
that is merely thin — and better, because only the two credentials are borrowed and everything
else on the file is the registrator's own. This admits nothing: the ordinary path runs and
Telegram decides whether the number is stock (**D41**).

With nothing in the folder to learn from, the pair is still quarantined exactly as before: an
invented credential would read as inventory and could never be dialled, which is worse than an
honest shelf.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from test_the_registrator_reset_timer_is_read_at_import import (
    _forge_session,
    _pair,
    _run_import,
    client,  # noqa: F401
)

from app.server.domain.states import Availability, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, QuarantineItem
from app.server.infra.vault import Vault
from app.server.services import importing
from app.server.services.importing import COMPLETED_MARK

#: The exit the registrator wrote on the thin file — a kookeey sticky session in the account's
#: own country. Keeping it is the whole reason this beats rebuilding the sidecar from scratch.
ITS_OWN_EXIT = [3, "gate.kookeey.info", 1000, True, "8851089-45cd91858", "KOOKEEY_AUTHPWD-CU-866"]

#: What the registrator actually wrote for the two shelved numbers: everything but the
#: credentials, and not even the keys for them.
THIN = {
    "first_name": "Carissa",
    "last_name": "Carrillo",
    "username": "",
    "reg_country": "CU",
    "twoFA": "",
    "proxy": ITS_OWN_EXIT,
}


def _thin(folder, phone: str) -> None:
    """A readable pair whose sidecar names no api_id/api_hash at all."""
    _forge_session(folder / f"{phone}.session")
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **THIN}))


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "active"
    made.mkdir()
    return made


# ----------------------------------------------------------------- the pre-scan


def test_the_prescan_says_the_credentials_will_be_borrowed(client, folder) -> None:
    _thin(folder, "5355042651")
    _pair(folder, "5351105985")  # a neighbour carrying api_id 6, as 56 of the 58 did

    report = importing.preview(folder, check_proxies=False)

    assert report.incomplete == 0
    assert report.new == 2
    thin = next(item for item in report.items if item.phone == "5355042651")
    assert thin.status == "new"
    assert "api_id 6 will be borrowed" in thin.detail
    # The field means *without which the pair can never be dialled*, and this one will be.
    assert thin.missing_required == ()


def test_a_lone_thin_pair_still_says_it_cannot_be_dialled(client, folder) -> None:
    """Nothing in the folder to learn from — the old answer, and the honest one."""
    _thin(folder, "5355042651")

    report = importing.preview(folder, check_proxies=False)

    assert report.incomplete == 1
    thin = report.items[0]
    assert thin.status == "incomplete"
    assert "nothing in this folder to borrow them from" in thin.detail
    assert thin.missing_required == ("api_id", "api_hash")


# ----------------------------------------------------------------- the import


def test_the_thin_pair_is_imported_and_keeps_its_own_exit(client, folder) -> None:
    _thin(folder, "5355042651")
    _pair(folder, "5351105985")

    _run_import(folder)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "5355042651"))
        assert account is not None
        # Taken in unverified, like any other pair: Telegram, not this importer, decides.
        assert account.availability is Availability.UNVERIFIED
        assert account.api_id == 6
        # Its own exit, not the one a rebuilt sidecar would have left it without.
        assert account.proxy_id is not None
        # The row says which part of its sidecar is ours.
        assert (account.notes or "").startswith("API credentials borrowed on import")
        # And nothing is shelved for it.
        assert (
            session.scalar(
                select(QuarantineItem).where(
                    QuarantineItem.phone == "5355042651",
                    QuarantineItem.reason == QuarantineReason.BAD_SIDECAR,
                )
            )
            is None
        )

    # The stored sidecar is the registrator's own file plus the two fields, and says so.
    stored = json.loads(Vault().sidecar_path("5355042651").read_text(encoding="utf-8-sig"))
    assert stored["api_id"] == 6 and stored["app_id"] == 6
    assert stored["api_hash"] == "eb06d4abfb49dc3eeb1aeb98ae0f581e"
    assert stored[COMPLETED_MARK] is True
    assert stored["first_name"] == "Carissa"  # the registrator's own fields are untouched
    assert stored["proxy"] == ITS_OWN_EXIT


def test_a_lone_thin_pair_is_still_quarantined(client, folder) -> None:
    _thin(folder, "996771956452")

    _run_import(folder)

    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == "996771956452")) is None
        held = session.scalars(
            select(QuarantineItem).where(QuarantineItem.phone == "996771956452")
        ).all()
        assert {item.reason for item in held} == {QuarantineReason.BAD_SIDECAR}


def test_the_earlier_shelf_is_cleared_when_the_number_is_admitted(client, tmp_path) -> None:
    """The two shelved halves are the operator's real starting point: the pair was held by an
    import that had nothing to borrow, and the re-run is what takes it in."""
    alone = tmp_path / "alone"
    alone.mkdir()
    _thin(alone, "5355042651")
    _run_import(alone)
    with session_scope() as session:
        held = session.scalars(
            select(QuarantineItem).where(QuarantineItem.phone == "5355042651")
        ).all()
        assert len(held) == 2 and all(item.resolved_at is None for item in held)

    again = tmp_path / "again"
    again.mkdir()
    _thin(again, "5355042651")
    _pair(again, "5351105985")
    _run_import(again)

    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == "5355042651")) is not None
        held = session.scalars(
            select(QuarantineItem).where(QuarantineItem.phone == "5355042651")
        ).all()
        # Not one of them still says the account could never be dialled.
        assert held and all(item.resolved_at is not None for item in held)


def test_half_a_credential_borrows_the_pair_whole(client, folder) -> None:
    """An api_hash only means something against the api_id it was issued for."""
    _forge_session(folder / "5355042651.session")
    (folder / "5355042651.json").write_text(
        json.dumps({"phone": "5355042651", **THIN, "api_id": 2040, "api_hash": ""})
    )
    _pair(folder, "5351105985")

    _run_import(folder)

    stored = json.loads(Vault().sidecar_path("5355042651").read_text(encoding="utf-8-sig"))
    assert (stored["api_id"], stored["api_hash"]) == (6, "eb06d4abfb49dc3eeb1aeb98ae0f581e")
