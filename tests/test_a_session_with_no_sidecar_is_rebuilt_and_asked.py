"""A `.session` with no `.json` beside it is rebuilt and asked, not shelved.

**What the operator asked for**, 2026-09-10, looking at import #11 — twelve accounts admitted
and one row reading *broken · sidecar missing*: *"when improt aCCOUNTS if found if have sidecar
misising issues, then our systam fix the issues and verfiy again then import the accounts if
there have no others issue"*.

**Why it is worth doing.** `+584149155064.session` is 28 KB of perfectly good Telethon session —
the auth key, the datacentre, the lot. What it lacks is the registrator's little JSON file, and
without that the importer had nowhere to get an `api_id`/`api_hash`, so it shelved the number as
`orphan_session` to wait for a second half that is never coming. **297 numbers were sitting in
that queue** on the operator's own machine.

**What it must not become.** Not an admission. Everything a rebuilt sidecar carries is either
read off the number itself or borrowed from the delivery it arrived in, and then **Telegram
decides**, exactly as for a pair that came complete (**D41**, **D69**): a session Telegram
refuses is set aside with its verdict, and no rebuilt sidecar can talk it into inventory.

**Where the credentials come from, and why not from thin air.** The registrator writes the same
`api_id`/`api_hash` across a delivery — measured across all ten folders on the operator's
machine, `6` (Telegram Desktop's published id) is 90% of every one of them. So a lone session
borrows the commonest pair from its own delivery's readable sidecars. If a delivery has none to
learn from, the number waits exactly as it does today: an invented credential is a worse answer
than an honest wait.

**What is knowingly lost.** The cloud password. A rebuilt sidecar has no `twoFA`, so an account
that has one reads as though it has none — until verification asks Telegram, which corrects
`twofa_present` from the answer. The password itself is gone, so such a number parks as
`locked_2fa` and the drawer's seven-day reset (**D59**) is the way out. Visible, recoverable,
and stated on the account's note rather than left to be discovered.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, QuarantineItem
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.vault import Vault
from app.server.services import inventory
from app.server.services.importing import Importer, preview, schedule_scan
from app.server.worker import run_once
from tests.conftest import make_pair, make_session_file

#: The pair that arrives whole, and whose sidecar the lone session learns from.
WHOLE = "34600333214"
#: The number the operator found: a session with nothing beside it.
LONE = "584149155064"

#: Not the fixture default (6), so a test asserting the borrow cannot pass by coincidence.
DELIVERY_API_ID = 21724
DELIVERY_API_HASH = "3e0cb5efcd52" + "0" * 20


@pytest.fixture()
def delivery(data_dir: Path, tmp_path: Path) -> Path:
    """One whole pair, and one session with no sidecar — import #11's own shape."""
    fake = FakeGateway()
    set_gateway(fake)
    source = tmp_path / "delivery"
    make_pair(
        source,
        WHOLE,
        api_id=DELIVERY_API_ID,
        api_hash=DELIVERY_API_HASH,
        app_id=DELIVERY_API_ID,
        app_hash=DELIVERY_API_HASH,
    )
    make_session_file(source / f"{LONE}.session")
    yield source
    set_gateway(None)


def test_a_session_with_no_sidecar_is_imported_rather_than_shelved(delivery: Path) -> None:
    """The whole point: both numbers reach inventory, not one and a queue entry."""
    report = Importer().run(delivery, verify_after=False, check_proxies=False)

    assert report.imported == 2, "the lone session is inventory, not an orphan"
    assert report.quarantined == 0
    with session_scope() as session:
        account = inventory.get_account(session, LONE)
        assert account is not None
        assert account.availability is Availability.UNVERIFIED, "still Telegram's call"


def test_the_rebuilt_sidecar_borrows_its_delivery_s_own_credentials(delivery: Path) -> None:
    """Not invented — read off the neighbours that came with it.

    Without this the number could be admitted and never dialled, which is a worse outcome than
    the quarantine it replaces: a row in inventory that no run can ever use.
    """
    Importer().run(delivery, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = inventory.get_account(session, LONE)
        assert account.api_id == DELIVERY_API_ID

    stored = json.loads(Vault().sidecar_path(LONE).read_text(encoding="utf-8"))
    assert stored["api_id"] == DELIVERY_API_ID
    assert stored["api_hash"] == DELIVERY_API_HASH
    assert stored["phone"] == LONE, "the number comes from the filename, which is evidence"


def test_the_rebuilt_sidecar_says_it_was_rebuilt(delivery: Path) -> None:
    """A file the app wrote must never be mistaken for one the registrator wrote.

    The account page reads every key of the sidecar; a synthesised one that looked original
    would have the operator debugging a device fingerprint that was never real.
    """
    Importer().run(delivery, verify_after=False, check_proxies=False)

    stored = json.loads(Vault().sidecar_path(LONE).read_text(encoding="utf-8"))
    assert stored.get("rebuilt_by_tgsell") is True
    with session_scope() as session:
        note = inventory.get_account(session, LONE).notes or ""
        assert "sidecar" in note.lower(), f"the row says so too, not only the file: {note!r}"


def test_the_country_comes_from_the_number(delivery: Path) -> None:
    """`reg_country` is the sidecar's guess and E.164 is the fact (**B4**)."""
    Importer().run(delivery, verify_after=False, check_proxies=False)

    with session_scope() as session:
        assert inventory.get_account(session, LONE).country_iso == "ve"


def test_telegram_still_decides(delivery: Path, monkeypatch) -> None:
    """A rebuilt sidecar admits nothing. It only gets the number as far as being asked."""
    fake = FakeGateway()
    fake.set_account(LONE, outcome=VerifyOutcome.DEAD)
    set_gateway(fake)

    import_id = Importer().run(delivery, verify_after=True, check_proxies=False).import_id
    with session_scope() as session:
        schedule_scan(session, import_id, verify=True, proxies=False)
    for _ in range(16):
        if not run_once():
            break

    with session_scope() as session:
        account = inventory.get_account(session, LONE)
        assert account.liveness is Liveness.DEAD
        assert account.availability is Availability.QUARANTINED, "refused, as D69 files it"


def test_a_lone_session_with_nothing_to_learn_from_still_waits(
    data_dir: Path, tmp_path: Path
) -> None:
    """No neighbour, no borrow, no invention.

    A delivery of one lone session has no credentials anywhere in it. Making some up would
    produce a row that cannot be dialled and would read as though it could, so this keeps the
    old behaviour — the number waits in quarantine for the half that is missing.
    """
    fake = FakeGateway()
    set_gateway(fake)
    try:
        source = tmp_path / "alone"
        make_session_file(source / f"{LONE}.session")

        report = Importer().run(source, verify_after=False, check_proxies=False)

        assert report.imported == 0
        assert report.quarantined == 1
        with session_scope() as session:
            held = session.scalar(select(Account).where(Account.phone == LONE))
            assert held is None, "no row, and therefore nothing that reads as sellable"
    finally:
        set_gateway(None)


def test_the_preview_says_it_will_be_rebuilt(delivery: Path) -> None:
    """The pre-scan is the gate the operator reads before anything is copied.

    It used to say *"sidecar file is missing — would wait in quarantine for it"*, which will no
    longer be true, and a gate that describes the old behaviour is worse than no gate.
    """
    report = preview(delivery, check_proxies=False)

    lone = next(item for item in report.items if item.phone == LONE)
    assert lone.status == "new", f"it is a candidate now, not an orphan: {lone.status}"
    assert "rebuil" in lone.detail.lower(), lone.detail


def test_a_broken_lone_session_does_not_put_our_own_file_in_quarantine(
    data_dir: Path, tmp_path: Path
) -> None:
    """The rebuild opens the door to sessions nobody could read before. Some are broken.

    When the session turns out to be unreadable, the pair is quarantined — and the sidecar of
    that pair is now a file **this app wrote**, sitting in a staging directory that is about to
    be deleted. Putting it on the Quarantine page would show the operator an artefact they
    never supplied, at a path that no longer exists, for a number whose registrator wrote no
    `.json` at all. Only the session is theirs, so only the session is held.
    """
    fake = FakeGateway()
    set_gateway(fake)
    try:
        source = tmp_path / "delivery"
        make_pair(source, WHOLE, api_id=DELIVERY_API_ID, api_hash=DELIVERY_API_HASH)
        (source / f"{LONE}.session").write_bytes(b"this is not a database")

        report = Importer().run(source, verify_after=False, check_proxies=False)

        assert report.imported == 1, "the whole pair still lands"
        with session_scope() as session:
            held = session.scalars(select(QuarantineItem).where(QuarantineItem.phone == LONE)).all()
        names = sorted(item.filename for item in held)
        assert names == [f"{LONE}.session"], f"only the operator's own artefact is held: {names}"
    finally:
        set_gateway(None)


def test_a_broken_lone_session_leaves_no_rebuilt_file_behind(
    data_dir: Path, tmp_path: Path
) -> None:
    """The staging directory is scratch space, not a store. Nothing may accumulate in it.

    297 numbers were waiting on the operator's machine; a delivery of them that mostly fails
    to read would otherwise leave a synthesised sidecar per number lying under `data/`.
    """
    fake = FakeGateway()
    set_gateway(fake)
    try:
        source = tmp_path / "delivery"
        make_pair(source, WHOLE, api_id=DELIVERY_API_ID, api_hash=DELIVERY_API_HASH)
        (source / f"{LONE}.session").write_bytes(b"this is not a database")

        Importer().run(source, verify_after=False, check_proxies=False)

        staging = data_dir / "inbox" / "rebuilt"
        left = sorted(p.name for p in staging.glob("*")) if staging.is_dir() else []
        assert left == [], f"the rebuilt sidecar was not cleaned up: {left}"
    finally:
        set_gateway(None)
