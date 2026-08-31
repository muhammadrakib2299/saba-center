"""An account that did not sell gets a fate, not a permanent "sellable".

The motivating case: +5356672616 was handed to TG GET, which answered *"❄️ - The account
+5356672616 is frozen by the company."* That is a refusal, not a sale — the account is alive
(a login code arrived) but no buyer will take it. Before this it stayed ``sellable`` for ever,
priced into revenue it could never earn and offered again on the next run.

The operator now records the fate by hand: a reversible set-aside carrying a *disposition*
(``frozen`` · ``banned`` · ``dead`` · ``deleted``). The row and its files are kept — the
account is not *rejected* the way Telegram's own refusal at verification rejects it (**D41**),
which removes the row. Releasing it clears the disposition, exactly as a hold is cleared.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.services import inventory
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONES = ["5356672616", "34643850914", "963992400915"]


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


def _fate(phone: str, disposition: AccountDisposition | None) -> None:
    """Set an account aside with a fate — or, with ``None``, a generic set-aside."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        inventory.set_availability(
            session, account, Availability.QUARANTINED, disposition=disposition
        )


# ------------------------------------------------------------------ the service


def test_marking_frozen_sets_the_disposition_and_keeps_the_row(
    data_dir: Path, tmp_path: Path
) -> None:
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    _fate(PHONES[0], AccountDisposition.FROZEN)

    with session_scope() as session:
        # Still a row — a fate is a record, not a removal (unlike D41's reject_account).
        account = inventory.get_account(session, PHONES[0])
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.FROZEN


def test_releasing_a_fated_account_clears_its_disposition(data_dir: Path, tmp_path: Path) -> None:
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])
    _fate(PHONES[0], AccountDisposition.DEAD)

    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])
        inventory.set_availability(session, account, Availability.SELLABLE)

    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])
        assert account.availability is Availability.SELLABLE
        assert account.disposition is None, "release forgets the fate, the way it forgets a hold"


def test_deleted_keeps_the_row_as_a_record(data_dir: Path, tmp_path: Path) -> None:
    """The operator chose 'keep as a labelled record' over a hard removal — so a *deleted*
    account is still a row under the Deleted tab, not gone from the database."""
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])
    _fate(PHONES[0], AccountDisposition.DELETED)

    with session_scope() as session:
        account = inventory.get_account(session, PHONES[0])  # would raise if the row were gone
        assert account.disposition is AccountDisposition.DELETED


def test_stats_break_the_fates_out_and_set_aside_is_the_remainder(
    data_dir: Path, tmp_path: Path
) -> None:
    """`by_disposition` counts each fate; the generic *Set aside* bucket is `quarantined`
    minus their sum, so a frozen account is not counted twice."""
    _import(tmp_path, PHONES)
    for phone in PHONES:
        _sellable(phone)
    _fate(PHONES[0], AccountDisposition.FROZEN)
    _fate(PHONES[1], None)  # a generic set-aside — quarantined, no disposition

    with session_scope() as session:
        counts = inventory.stats(session)

    assert counts["by_disposition"] == {"frozen": 1}
    assert counts["by_availability"]["quarantined"] == 2, "both are quarantined"
    assert counts["by_availability"]["sellable"] == 1
    generic = counts["by_availability"]["quarantined"] - sum(counts["by_disposition"].values())
    assert generic == 1, "the Set aside tab shows the one with no fate"


def test_the_filter_splits_quarantined_by_fate(data_dir: Path, tmp_path: Path) -> None:
    _import(tmp_path, PHONES[:2])
    for phone in PHONES[:2]:
        _sellable(phone)
    _fate(PHONES[0], AccountDisposition.FROZEN)
    _fate(PHONES[1], None)  # generic set-aside

    with session_scope() as session:
        frozen, frozen_total = inventory.list_accounts(
            session, inventory.AccountFilter(disposition=["frozen"]), page=1, page_size=50
        )
        generic, generic_total = inventory.list_accounts(
            session,
            inventory.AccountFilter(availability=["quarantined"], undispositioned=True),
            page=1,
            page_size=50,
        )
        _both, both_total = inventory.list_accounts(
            session, inventory.AccountFilter(availability=["quarantined"]), page=1, page_size=50
        )

    assert (frozen_total, [a.phone for a in frozen]) == (1, [PHONES[0]])
    assert (generic_total, [a.phone for a in generic]) == (1, [PHONES[1]])
    assert both_total == 2, "the availability filter alone still sees every quarantined account"


# ---------------------------------------------------------------------- the API


def test_the_bulk_endpoint_records_a_fate_reversibly(client: TestClient, tmp_path: Path) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _import(tmp_path, PHONES[:1])
    _sellable(PHONES[0])

    marked = client.post(
        "/api/v1/accounts/bulk", json={"action": "frozen", "phones": [PHONES[0]]}, headers=CSRF
    )
    assert marked.status_code == 200, marked.text
    assert marked.json() == {"action": "frozen", "changed": 1, "skipped": []}

    stats = client.get("/api/v1/accounts/stats").json()
    assert stats["by_disposition"].get("frozen") == 1

    listed = client.get("/api/v1/accounts", params={"disposition": "frozen"}).json()
    assert [a["phone"] for a in listed["items"]] == [PHONES[0]]
    row = listed["items"][0]
    assert row["availability"] == "quarantined" and row["disposition"] == "frozen"

    # Reversible: Release puts it back and empties the frozen bucket.
    released = client.post(
        "/api/v1/accounts/bulk", json={"action": "release", "phones": [PHONES[0]]}, headers=CSRF
    )
    assert released.json()["changed"] == 1
    after = client.get("/api/v1/accounts/stats").json()
    assert after["by_disposition"].get("frozen", 0) == 0
    back = client.get("/api/v1/accounts", params={"availability": "sellable"}).json()
    assert PHONES[0] in [a["phone"] for a in back["items"]]
