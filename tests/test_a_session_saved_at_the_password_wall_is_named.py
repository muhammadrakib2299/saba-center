"""A session the registrator saved at the cloud-password wall is named for what it is.

Import #13 on 2026-09-15: 44 pairs, 36 *dead*. Twenty-three of the thirty-six were files the
registrator itself had marked — ``status: "2FA"``, ``twofa_state: "wall_only"`` or
``"session_dead"``, no ``user_id``, and a note in the same file saying *"a file reconnected
later is either dead or still at the password step"*. The importer read none of that: the
pre-scan counted zero with a password, the dial said *dead — Telegram holds no authorisation*
(true, and silent about why), and the operator asked why the app could not detect 2FA numbers.

What these tests hold (§240):

* **the sidecar's own word is read** — ``twofa_wall`` from the registrator's state, and it is
  deliberately **not** ``twofa_present`` (§239–§243 review, finding 3): a password does stand,
  but `twofa_present AND no stored password` is `cloud_password_gap`, whose every consumer
  offers the seven-day reset — and a session that was never signed in cannot ask for one;
* **a password we hold outranks the state** (finding 9): a sidecar carrying a real ``twoFA``
  beside ``twofa_state: session_dead`` is an ordinary held pair, not an unrecoverable wall;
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

from app.server.domain.errors import ConflictError
from app.server.domain.sidecar import parse_sidecar
from app.server.domain.states import Availability, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem
from app.server.services import cloud_password, importing, inventory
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
    assert not walled.twofa, "it is not a password this app holds"
    # And **not** `twofa_present`: that flag is what `cloud_password_gap` is built from, and
    # everything that reads the gap offers the one way out this number can never take.
    assert not walled.twofa_present

    dead_at_the_wall = parse_sidecar(_shape(status="2FA", twofa_state="session_dead"))
    assert dead_at_the_wall.twofa_wall

    plain = parse_sidecar(_shape())
    assert not plain.twofa_wall and not plain.twofa_present

    # A password the registrator *set* and handed over is the held kind, not the wall.
    held = parse_sidecar(_shape(status="2FA", twoFA="secret-word"))
    assert not held.twofa_wall and held.twofa_present


def test_a_password_we_hold_outranks_the_registrators_state() -> None:
    """Finding 9. `twofa_state` is multi-valued — this vault holds nine distinct values — so a
    file carrying a real `twoFA` *and* `session_dead` is a plain held pair whose registrator
    noted where the session ended. Reading the state first made `held` unreachable for it,
    previewed it with the bad-tone *password wall* pill, told the operator nothing could
    recover a number that needs no recovering, and undercounted `twofa_held`.
    """
    both = parse_sidecar(_shape(status="2FA", twofa_state="session_dead", twoFA="secret-word"))
    assert both.twofa == "secret-word"
    assert both.twofa_present, "we hold it; it is sellable as it stands"
    assert not both.twofa_wall, "and it is not unrecoverable"
    assert importing._sidecar_twofa(both) == "held"

    wall = parse_sidecar(_shape(status="2FA", twofa_state="session_dead"))
    assert importing._sidecar_twofa(wall) == "wall"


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
        assert account.twofa_wall, "its own column, not the 2FA flag (finding 3)"
        assert not account.twofa_present
        assert not account.cloud_password_gap, "so no screen offers a reset it cannot ask for"
        assert account.cloud_password_unreachable, "and one of them says why"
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
        account.twofa_wall = False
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
        assert account.twofa_wall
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


def test_scan_again_does_not_overrule_telegram(data_dir: Path, tmp_path: Path) -> None:
    """Finding 2. `name_wall_sessions` wrote ``twofa_present = True`` unconditionally.

    `verification` calls itself the authority on that flag *in both directions* and
    `cloud_password` clears it after a reset; this overruled both, on every re-scan, and
    nothing ever put it back. A number that had verified alive with no cloud password was
    flipped by one click of *Scan again*, parked in **2FA Waiting** by the hourly sweep, and
    given a seven-day Telegram reset for a password that does not exist.
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        # Telegram has since answered: alive, and no cloud password on it.
        account.twofa_present = False
        account.twofa_wall = False
        account.availability = Availability.SELLABLE

    with session_scope() as session:
        importing.schedule_scan(session, report.import_id, verify=False, proxies=False, rerun=True)
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        assert account.twofa_wall, "the file's own word is written back"
        assert not account.twofa_present, "Telegram's answer is not"


def test_scan_again_leaves_a_sold_number_alone(data_dir: Path, tmp_path: Path) -> None:
    """Finding 2's second half: the query filtered only `import_id` and `deleted_at`.

    `schedule_scan`'s own query a hundred lines below excludes `SOLD`, and this one did not —
    so a sold row got its note rewritten and its `updated_at` bumped by a re-scan that has
    nothing to say about it.
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        account.availability = Availability.SOLD
        account.notes = "sold and settled"
        account.twofa_wall = False

    with session_scope() as session:
        result = importing.schedule_scan(
            session, report.import_id, verify=False, proxies=False, rerun=True
        )
        assert result["wall_named"] == 0
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None and account.notes == "sold and settled"


def test_no_reset_is_offered_or_queued_for_a_wall_session(data_dir: Path, tmp_path: Path) -> None:
    """Finding 3's two ungated consumers, and the dashboard count beside them.

    `AccountActions` drew *Reset cloud password* on `twofa_present && !stored`, and
    `cloud_password.queue_reset` refused only on SOLD or a missing flag — so one click
    enqueued a `reset_cloud_password` against an unauthorised session, which comes back
    `AuthKeyUnregistered` and lands as a dead task, 23 per import by §240's own figure.
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        try:
            cloud_password.request_reset(session, PHONE, actor="operator")
        except ConflictError as exc:
            assert "never signed in" in str(exc)
        else:  # pragma: no cover - the refusal is the point
            raise AssertionError("a wall session cannot ask Telegram for a reset")

        # And it is not sellable stock at risk, so the dashboard does not count it as a gap.
        account.availability = Availability.SELLABLE
        session.flush()
        assert inventory.stats(session)["twofa_gap"] == 0

        # The hourly sweep leaves it where it is rather than parking it in a queue it can
        # never leave.
        assert cloud_password.park_gap_rows(session) == []


def test_the_wall_count_is_its_own_and_survives_a_reword(data_dir: Path, tmp_path: Path) -> None:
    """Finding 10, and the WALL_NOTE-as-a-count-key item beside it.

    *N at the password wall* was counted from **ImportItems** written at admission while
    *refused* was counted from **Accounts** at dial time, and the schema asserted the first was
    a subset of the second. Three ordinary situations broke it: the scan has not dialled yet,
    the operator deleted the dead rows, or a wall session verified alive. The count is over the
    same rows now — and over a column, not over a 61-character prose sentence, so rewording the
    note no longer silently zeroes every historical figure with nothing failing.
    """
    from app.server.api.routes import imports as imports_route

    source = tmp_path / "delivery"
    make_pair(source, PHONE, **WALL)
    make_pair(source, "447355401140")
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        # Nothing has been dialled, so nothing is refused — and the wall is known already.
        assert importing.scan_status(session, report.import_id)["twofa_wall"] == 1

        # The item's prose detail is not the key: reword it and the count holds.
        item = session.scalar(select(ImportItem).where(ImportItem.phone == PHONE))
        assert item is not None
        item.detail = "saved at the password wall"
        session.flush()
        assert importing.scan_status(session, report.import_id)["twofa_wall"] == 1

    with session_scope() as session:
        summaries = imports_route.list_imports(limit=50, session=session, _="operator")
        mine = next(row for row in summaries if row.id == report.import_id)
        assert mine.twofa_wall == 1
        assert mine.refused == 0, "counted beside the refusals, not inside them"
