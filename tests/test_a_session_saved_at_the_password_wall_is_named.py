"""A session the registrator saved at the cloud-password wall is named for what it is.

Import #13 on 2026-09-15: 44 pairs, 36 *dead*. Twenty-three of the thirty-six were files the
registrator itself had marked — ``status: "2FA"``, ``twofa_state: "wall_only"`` or
``"session_dead"``, no ``user_id``, and a note in the same file saying *"a file reconnected
later is either dead or still at the password step"*. The importer read none of that: the
pre-scan counted zero with a password, the dial said *dead — Telegram holds no authorisation*
(true, and silent about why), and the operator asked why the app could not detect 2FA numbers.

What these tests hold (§240):

* **the sidecar's own word is read** — ``twofa_wall`` from the registrator's state, and a
  password stands on such a number, so ``twofa_present`` says so;
* **the pre-scan says it first**, as its own count and on the item, before anything is copied;
* **the import writes it on the row** as the first note line, records it on the import's own
  item, and the scan counts it — so the History row can say *N at the password wall* beside
  *dead* instead of folding them in;
* **Telegram's refusal is appended under it**, not written over it;
* **Scan again names what an earlier import did not** — the operator's own ask for the folder
  this was found on: re-scan it for real. A re-import skips every pair as already held, so the
  repair rides on the re-scan, reading each account's sidecar from the vault.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.sidecar import parse_sidecar
from app.server.domain.states import QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem
from app.server.services import importing, inventory
from app.server.services.importing import WALL_NOTE, Importer
from tests.conftest import make_pair

PHONE = "447360093573"
WALL = {
    "status": "2FA",
    "twofa_state": "wall_only",
    "twofa_note": "Saved by the registration run at the cloud-password wall.",
    "twofa_wait_until": None,
    "user_id": None,
    "first_name": "",
    "last_name": "",
}


def _shape(**overrides) -> dict:
    base = {
        "phone": PHONE,
        "session_file": PHONE,
        "api_id": 21724,
        "api_hash": "0" * 32,
        "status": "Free",
        "twoFA": "",
        "reg_country": "gb",
    }
    base.update(overrides)
    return base


def test_the_registrators_word_is_read() -> None:
    walled = parse_sidecar(_shape(status="2FA", twofa_state="wall_only"))
    assert walled.twofa_wall
    assert walled.twofa_present, "a password stands on the number"
    assert not walled.twofa, "and it is not one this app holds"

    dead_at_the_wall = parse_sidecar(_shape(status="2FA", twofa_state="session_dead"))
    assert dead_at_the_wall.twofa_wall

    plain = parse_sidecar(_shape())
    assert not plain.twofa_wall and not plain.twofa_present

    # A password the registrator *set* and handed over is the held kind, not the wall.
    held = parse_sidecar(_shape(status="2FA", twoFA="secret-word"))
    assert not held.twofa_wall and held.twofa_present


def test_the_pre_scan_says_it_first(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    make_pair(source, "447355401140")

    report = importing.preview(source, check_proxies=False)

    assert report.found == 2 and report.new == 2, "it imports; Telegram still decides"
    assert report.twofa_wall == 1
    assert report.twofa_protected == 0
    items = {item.phone: item for item in report.items}
    assert items[PHONE].twofa_state == "wall"
    assert items[PHONE].status == "new"
    assert WALL_NOTE in items[PHONE].detail
    assert items["447355401140"].twofa_state is None


def test_the_import_writes_it_on_the_row_and_counts_it(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    make_pair(source, "447355401140")

    report = Importer().run(source, verify_after=False, check_proxies=False)
    assert report.imported == 2

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        assert account.twofa_present
        assert account.notes is not None and account.notes.endswith(f"Import: {WALL_NOTE}")

        item = session.scalar(select(ImportItem).where(ImportItem.phone == PHONE))
        assert item is not None and item.detail == WALL_NOTE
        other = session.scalar(select(ImportItem).where(ImportItem.phone == "447355401140"))
        assert other is not None and other.detail == "imported"

        assert importing.scan_status(session, report.import_id)["twofa_wall"] == 1


def test_telegrams_refusal_is_appended_under_it(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram holds no authorisation",
        )
        lines = account.notes.split("\n")
        assert len(lines) == 2
        assert lines[0].endswith(WALL_NOTE)
        assert lines[1] == "Telegram answered dead: Telegram holds no authorisation"

        # A second dial with the same answer adds nothing.
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram holds no authorisation",
        )
        assert account.notes.count("Telegram answered") == 1


def test_scan_again_names_a_session_an_earlier_import_did_not(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    make_pair(source, "447355401140")
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        # Undo what today's import wrote, the way an import before §240 left the row: only
        # Telegram's sentence on it, the flag off, the item saying nothing.
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        account.notes = "Telegram answered dead: Telegram holds no authorisation"
        account.twofa_present = False
        item = session.scalar(select(ImportItem).where(ImportItem.phone == PHONE))
        assert item is not None
        item.detail = "imported"

    with session_scope() as session:
        result = importing.schedule_scan(
            session, report.import_id, verify=False, proxies=False, rerun=True
        )
        assert result["wall_named"] == 1

        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        lines = account.notes.split("\n")
        assert lines[0].endswith(f"Import: {WALL_NOTE}"), "first, above Telegram's answer"
        assert lines[1] == "Telegram answered dead: Telegram holds no authorisation"
        assert account.twofa_present
        item = session.scalar(select(ImportItem).where(ImportItem.phone == PHONE))
        assert item is not None and item.detail == WALL_NOTE
        assert importing.scan_status(session, report.import_id)["twofa_wall"] == 1

        # The plain pair is untouched, and a second re-scan adds nothing.
        other = session.scalar(select(Account).where(Account.phone == "447355401140"))
        assert other is not None and not other.notes
        again = importing.schedule_scan(
            session, report.import_id, verify=False, proxies=False, rerun=True
        )
        assert again["wall_named"] == 1
        assert account.notes.count(WALL_NOTE) == 1
