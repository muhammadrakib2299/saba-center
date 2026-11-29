"""The registrator's own cloud-password state is read at import (2026-11-09).

`F:\\SABA MoBeLa V0.1\\sessions\\2fa` ships three kinds of pair, and until now the importer could
only tell one of them apart. What each means was read from the registrator's own source
(`src/local/twofa_recovery.py`), not guessed from the words:

* `wall_only` (830 of 1326) — saved at the password wall, never signed in. Parked in 2FA
  Waiting undialled; unrecoverable from the app. Already handled (§240, todo.md §3).
* `timer_running` (412) — from that same wall the registrator started Telegram's reset
  (`account.resetPassword`, or `account.deleteAccount` where Telegram refuses the first on a
  session at the password step) and left the seven-day timer going. These used to read as plain
  *new* in the pre-scan and were then dialled. The session is still at the wall, and on the date
  the registrator **wipes the old account and registers the number again with one SMS**
  (`complete_reset` → `needs_recreate`) — so nothing here can ever sign it in. Now they classify
  as `timer`: parked undialled like the wall, counted apart, with the registrator's date on the
  row.
* `needs_recreate` (84) — the reset is complete and the number is free to register again; this
  session is deauthorised. Classified `reregister`: dialled (Telegram says *dead*, **D41**) with
  the registrator's own account of why on the row.

Two consequences follow. The `.code_hash` the registrator ships beside every 2FA pair (1027 of
them) is its own working metadata, not a predecessor state marker — dropped as noise rather than
filed as 1027 quarantine rows. And a wall row can be **re-imported** by the fresh pair the
registrator ships once it has registered the number again: that pair is the only way the number
ever returns to stock, and "already held" would have refused it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server import worker
from app.server.domain.sidecar import parse_sidecar
from app.server.domain.states import Availability, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, QuarantineItem, Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import importing
from app.server.services.importing import _sidecar_twofa, _waits_for_a_password

# A fixed future completion date, so the test reads the same whatever day it runs.
RESET_AT = int(datetime(2026, 11, 15, 20, 0, tzinfo=UTC).timestamp())

BASE = {
    "app_id": 6,
    "app_hash": "eb06d4abfb49dc3eeb1aeb98ae0f581e",
    "device": "Realme V23i",
    "sdk": "SDK 33",
}


def _sidecar(phone: str, **over: object) -> dict:
    return {"phone": phone, **BASE, **over}


# ----------------------------------------------------------------- the classification


def test_timer_running_is_the_wall_with_the_registrators_date() -> None:
    sc = parse_sidecar(
        _sidecar("14734060289", twofa_state="timer_running", twofa_wait_until=RESET_AT)
    )
    assert sc.twofa_timer is True
    # It *is* the wall: the session was never signed in, and on the date the registrator wipes
    # the old account — nothing here can finish it, before the date or after.
    assert sc.twofa_wall is True
    # …so, like the wall, it is not `twofa_present`: that flag gates every reset path, and a
    # reset needs a signed-in session this never was.
    assert sc.twofa_present is False
    assert sc.twofa_reset_at == datetime.fromtimestamp(RESET_AT, tz=UTC)
    assert _sidecar_twofa(sc) == "timer"
    # Parked, not dialled — the one thing the finer word adds is the registrator's date.
    assert _waits_for_a_password(sc) is True


def test_the_wall_and_the_reregister_number_are_told_apart_from_the_timer() -> None:
    wall = parse_sidecar(_sidecar("14734060290", twofa_state="wall_only", loginable_at=RESET_AT))
    assert _sidecar_twofa(wall) == "wall"
    assert _waits_for_a_password(wall) is True
    assert wall.twofa_present is False  # never signed in; the reset path can never run

    free = parse_sidecar(
        _sidecar("14734060291", twofa_state="needs_recreate", twofa_wait_until=RESET_AT)
    )
    assert _sidecar_twofa(free) == "reregister"
    # No password stands any more and no session does either: dialled, and Telegram says dead.
    assert _waits_for_a_password(free) is False
    assert free.twofa_wall is False
    assert free.twofa_present is False


def test_a_held_password_beside_a_running_timer_is_still_held() -> None:
    sc = parse_sidecar(_sidecar("14734060292", twoFA="hunter2", twofa_state="timer_running"))
    assert _sidecar_twofa(sc) == "held"  # held wins: it is sellable as it stands
    assert sc.twofa_timer is False
    assert sc.twofa_wall is False


def test_the_date_falls_back_to_loginable_at_and_survives_junk() -> None:
    sc = parse_sidecar(_sidecar("14734060293", twofa_state="timer_running", loginable_at=RESET_AT))
    assert sc.twofa_reset_at == datetime.fromtimestamp(RESET_AT, tz=UTC)
    junk = parse_sidecar(
        _sidecar("14734060294", twofa_state="timer_running", twofa_wait_until="soon")
    )
    assert junk.twofa_reset_at is None
    assert _sidecar_twofa(junk) == "timer"  # still a timer, just with no date to show


# ----------------------------------------------------------------- the pre-scan


def _forge_session(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute(
        "INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (bytes(range(256)),)
    )
    con.commit()
    con.close()


def _pair(folder: Path, phone: str, *, code_hash: bool = False, **sidecar: object) -> None:
    _forge_session(folder / f"{phone}.session")
    (folder / f"{phone}.json").write_text(json.dumps(_sidecar(phone, **sidecar)))
    if code_hash:
        (folder / f"{phone}.code_hash").write_text("deadbeefcafef00d12")


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


def test_the_prescan_counts_the_three_states_apart_and_shows_the_date(client, tmp_path) -> None:
    folder = tmp_path / "2fa"
    folder.mkdir()
    _pair(
        folder,
        "14730000001",
        code_hash=True,
        twofa_state="timer_running",
        twofa_wait_until=RESET_AT,
    )
    _pair(folder, "14730000002", twofa_state="wall_only", loginable_at=RESET_AT)
    _pair(folder, "14730000003", twofa_state="needs_recreate", status="Free")
    _pair(folder, "14730000004")  # a plain new pair
    # An orphan marker: a .code_hash with no pair beside it — still the migration's evidence.
    (folder / "14730000009.code_hash").write_text("deadbeefcafef00d12")

    report = importing.preview(folder, check_proxies=False)

    assert report.new == 4
    assert report.twofa_timer == 1
    assert report.twofa_wall == 1
    assert report.twofa_reregister == 1
    # The .code_hash beside the timer pair is dropped as noise; only the orphan counts legacy.
    assert report.legacy == 1
    assert sum(1 for item in report.items if item.status == "legacy") == 1

    timer = next(item for item in report.items if item.twofa_state == "timer")
    assert timer.status == "new"
    assert timer.twofa_reset_at is not None
    assert "2026-11-15" in timer.twofa_reset_at
    # The row says what the date is: the registrator's, and what it does on it.
    assert "2026-11-15" in timer.detail
    assert "re-registers" in timer.detail
    assert "not dialled" in timer.detail

    free = next(item for item in report.items if item.twofa_state == "reregister")
    assert free.status == "new"
    assert "free to register again" in free.detail


# ----------------------------------------------------------------- the import


def _run_import(folder: Path, *, verify_after: bool = False) -> None:
    with session_scope() as session:
        worker.enqueue(
            session,
            "import_path",
            {"source_path": str(folder), "verify_after": verify_after, "check_proxies": False},
        )
    assert worker.run_once("w1") is True


def _verify_queued_for(phone: str) -> bool:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        return (
            session.scalar(
                select(Task).where(Task.kind == "verify_account", Task.account_id == account.id)
            )
            is not None
        )


def test_a_timer_pair_is_parked_undialled_with_the_registrators_date(client, tmp_path) -> None:
    folder = tmp_path / "timer"
    folder.mkdir()
    _pair(
        folder,
        "14730000101",
        code_hash=True,
        twofa_state="timer_running",
        twofa_wait_until=RESET_AT,
    )

    _run_import(folder, verify_after=True)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000101"))
        assert account is not None
        # The wall, with a date: 2FA Waiting from the moment it lands, and no dial (todo.md §3).
        assert account.availability is Availability.LOCKED_2FA
        assert account.twofa_wall is True
        assert account.twofa_present is False
        # Nothing here can ask for a reset, and the row must not offer one.
        assert account.cloud_password_gap is False
        assert account.cloud_password_unreachable is True
        notes = account.notes or ""
        assert "reset running" in notes
        assert "2026-11-15" in notes
        assert "re-registers" in notes
        # Its .code_hash is not a quarantine row.
        markers = session.scalars(
            select(QuarantineItem).where(QuarantineItem.reason == QuarantineReason.LEGACY_MARKER)
        ).all()
        assert markers == []
    assert _verify_queued_for("14730000101") is False


def test_a_wall_pair_still_parks_undialled(client, tmp_path) -> None:
    folder = tmp_path / "wall"
    folder.mkdir()
    _pair(folder, "14730000201", code_hash=True, twofa_state="wall_only", loginable_at=RESET_AT)

    _run_import(folder, verify_after=True)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000201"))
        assert account is not None
        assert account.availability is Availability.LOCKED_2FA
        assert account.twofa_wall is True
    assert _verify_queued_for("14730000201") is False


def test_a_reregister_pair_is_dialled_and_the_row_says_why_it_will_die(client, tmp_path) -> None:
    folder = tmp_path / "free"
    folder.mkdir()
    _pair(
        folder,
        "14730000301",
        code_hash=True,
        twofa_state="needs_recreate",
        status="Free",
        twofa_protected=False,
        twofa_wait_until=RESET_AT,
    )

    _run_import(folder, verify_after=True)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000301"))
        assert account is not None
        # Ordinary stock as far as the states go — Telegram decides (D41) — with no password
        # claimed on it and the registrator's own account of why the dial will find it dead.
        assert account.availability is Availability.UNVERIFIED
        assert account.twofa_wall is False
        assert account.twofa_present is False
        assert "free to register again" in (account.notes or "")
    assert _verify_queued_for("14730000301") is True


# ----------------------------------------------------------------- the way back


def test_a_wall_row_is_replaced_by_the_registrators_fresh_pair_and_not_by_itself(
    client, tmp_path
) -> None:
    first = tmp_path / "2fa"
    first.mkdir()
    _pair(first, "14730000401", twofa_state="timer_running", twofa_wait_until=RESET_AT)
    _run_import(first)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000401"))
        assert account is not None and account.availability is Availability.LOCKED_2FA

    # The same delivery again — the normal way to work (B1) — is already held, as ever.
    again = importing.preview(first, check_proxies=False)
    assert [item.status for item in again.items] == ["duplicate"]

    # The registrator registered the number again and shipped an ordinary pair for it.
    fresh = tmp_path / "active"
    fresh.mkdir()
    _pair(fresh, "14730000401", status="Free", twoFA="")
    look = importing.preview(fresh, check_proxies=False)
    assert [item.status for item in look.items] == ["reimport"]
    assert "password wall" in look.items[0].detail
    assert look.new == 1

    _run_import(fresh, verify_after=True)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == "14730000401"))
        assert account is not None
        # Back on the ordinary road: unverified, no wall, Telegram decides.
        assert account.availability is Availability.UNVERIFIED
        assert account.twofa_wall is False
        assert (account.notes or "").startswith("Re-imported on")
        assert "password wall" in (account.notes or "")
    assert _verify_queued_for("14730000401") is True
