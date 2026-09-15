"""The account's own two files, read back — and what must not come back with them.

The importer maps a sidecar onto columns and keeps the file. A real sidecar in this stock
carries 37–46 keys and the row has a home for about half, so everything else — the
registrator's activation id, the SMS service, and the hand-written note saying what is still
owed on the account — has been on disk unread since the import. This is the reader for it.

The load-bearing test here is not that it reads: it is that a credential never leaves.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.server.services.account_files import (
    MAPPED_KEYS,
    SECRET_KEYS,
    read_session,
    read_sidecar,
)
from tests.conftest import make_session_file

PHONE = "2385912118"

#: The shape a registrator actually writes, trimmed to the keys these tests turn on.
#: `twofa_state_note` is quoted from the operator's own stock (2026-08-10).
REAL_SIDECAR: dict = {
    "phone": PHONE,
    "user_id": 8688669527,
    "first_name": "Flávio",
    "api_id": 6,
    "api_hash": "0123456789abcdef0123456789abcdef",
    "app_hash": "0123456789abcdef0123456789abcdef",
    "twoFA": "hunter2hunter2",
    "device": "Samsung Galaxy S20 Ultra 5G",
    "proxy": [2, "gate.kookeey.info", 1000, True, "8851089-45cd91858", "the-proxy-password"],
    # …and the tail nothing has ever read:
    "reg_activation_id": "+2389223411|0257|2",
    "reg_service": "0257",
    "program": "SABA MoBeLa V0.1",
    "twofa_state": "reset_pending",
    "twofa_state_note": "ResetPassword timer started 2026-08-10 14:09. Ends 2026-08-17 14:50.",
    "sessions_reset_due": 1786370175,
}


def _write(tmp_path: Path, body: dict | str) -> Path:
    path = tmp_path / "sidecar.json"
    path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return path


# ------------------------------------------------------------------ what must not escape


def test_no_credential_is_in_the_response(tmp_path: Path) -> None:
    """The one that matters.

    Every secret the sidecar carries — the API hash under both of its names, the cloud
    password, the proxy password — is replaced by its length. **I7** is about the value
    never being *sent*; the reveal endpoint, which writes an audit line, is the only door.
    """
    view = read_sidecar(_write(tmp_path, REAL_SIDECAR))

    blob = json.dumps({"mapped": view.mapped, "extra": view.extra, "pending": view.pending})
    for secret in ("0123456789abcdef0123456789abcdef", "hunter2hunter2", "the-proxy-password"):
        assert secret not in blob, f"{secret!r} reached the response"

    assert view.mapped["api_hash"] == {"__secret__": True, "length": 32}
    assert view.mapped["twoFA"] == {"__secret__": True, "length": 14}
    # The exit is not a secret; its password is. Host, port and username already ship on the
    # detail model, so redacting them here would hide something the drawer shows anyway.
    assert view.mapped["proxy"][:5] == [2, "gate.kookeey.info", 1000, True, "8851089-45cd91858"]
    assert view.mapped["proxy"][5] == {"__secret__": True, "length": 18}


def test_every_secret_key_is_covered_by_the_redaction_list() -> None:
    """A key that is a credential and is *not* in `SECRET_KEYS` would be sent verbatim, so the
    two spellings this stock uses for each are pinned rather than assumed."""
    for name in ("api_hash", "app_hash", "twoFA", "twofa"):
        assert name in SECRET_KEYS


def test_an_empty_secret_stays_empty_rather_than_claiming_to_be_stored(tmp_path: Path) -> None:
    """`"twoFA": ""` is the overwhelming majority of this stock. Reporting it as
    `{present, length 0}` would put "stored · 0 characters" on screen for an account that has
    no password at all."""
    view = read_sidecar(_write(tmp_path, {**REAL_SIDECAR, "twoFA": ""}))

    assert view.mapped["twoFA"] == ""


# --------------------------------------------------------------- what it is *for*: the tail


def test_the_keys_nothing_ever_read_are_kept_apart_from_the_ones_that_became_columns(
    tmp_path: Path,
) -> None:
    """The split is the point. The operator can already see the mapped half on the rest of the
    drawer; what they cannot see anywhere is the half the import ignored."""
    view = read_sidecar(_write(tmp_path, REAL_SIDECAR))

    assert view.keys == len(REAL_SIDECAR)
    assert set(view.mapped) | set(view.extra) == set(REAL_SIDECAR), "no key is dropped"
    assert not (set(view.mapped) & set(view.extra)), "and none is counted twice"

    assert "api_id" in view.mapped and "device" in view.mapped
    assert "reg_activation_id" in view.extra
    assert "program" in view.extra
    assert all(key in MAPPED_KEYS for key in view.mapped)


def test_unfinished_business_is_pulled_out_of_the_tail(tmp_path: Path) -> None:
    """`twofa_state: reset_pending` with a date in its note is not trivia — it is the account
    saying it is worth money *later*. Surfaced above the rest so it is not read as a column
    nobody uses."""
    view = read_sidecar(_write(tmp_path, REAL_SIDECAR))

    assert view.pending["twofa_state"] == "reset_pending"
    assert "Ends 2026-08-17 14:50" in view.pending["twofa_state_note"]
    assert view.pending["sessions_reset_due"] == 1786370175
    # It stays in `extra` too: `pending` is a lens on the tail, not a bucket taken out of it.
    assert "twofa_state" in view.extra


def test_an_account_with_nothing_owed_has_nothing_pending(tmp_path: Path) -> None:
    clean = {k: v for k, v in REAL_SIDECAR.items() if not k.startswith(("twofa_", "sessions_"))}

    assert read_sidecar(_write(tmp_path, clean)).pending == {}


def test_a_value_that_says_nothing_is_owed_is_not_owed(tmp_path: Path) -> None:
    """`sessions_reset_due: 0` is on 481 sidecars in the operator's vault, and every one of
    them raised *Still owed on this account* on the drawer's first tab (§238). Zero, false and
    empty are the registrator's way of writing *done* or *never*."""
    clean = {k: v for k, v in REAL_SIDECAR.items() if not k.startswith(("twofa_", "sessions_"))}
    settled = {**clean, "sessions_reset_due": 0, "twofa_removed": False, "twofa_note": ""}

    assert read_sidecar(_write(tmp_path, settled)).pending == {}

    owed = {**clean, "sessions_reset_due": 1786370175, "twofa_note": "wait until Monday"}
    assert set(read_sidecar(_write(tmp_path, owed)).pending) == {"sessions_reset_due", "twofa_note"}


# ------------------------------------------------------------------------- broken files


def test_a_sidecar_that_is_not_text_is_reported_not_raised(tmp_path: Path) -> None:
    """The §139 failure, arriving at a drawer instead of an import. A file that cannot be
    decoded is a fact about the file; raising it here would fail the whole drawer open."""
    path = tmp_path / "sidecar.json"
    # The real header, byte for byte: 0xB0 sits at offset 37 and is what UTF-8 rejects.
    path.write_bytes(
        bytes.fromhex("0005160700020000")
        + b"Mac OS X        "
        + bytes.fromhex("0002000000090000003200000eb00000000200000ee20000011e")
    )

    view = read_sidecar(path)

    assert view.present is True
    assert view.error is not None and "not text" in view.error
    assert view.mapped == {} and view.extra == {}


def test_a_missing_sidecar_is_not_an_error(tmp_path: Path) -> None:
    view = read_sidecar(tmp_path / "nothing.json")

    assert view.present is False
    assert view.error is None


def test_a_sidecar_holding_a_list_says_so(tmp_path: Path) -> None:
    view = read_sidecar(_write(tmp_path, "[1, 2, 3]"))

    assert view.error is not None and "expected an object" in view.error


# ------------------------------------------------------------------------- the session


def test_the_session_answers_what_no_column_records(tmp_path: Path) -> None:
    """Which datacentre, which Telethon schema, and whether the key is whole — none of which
    is on the `accounts` row, all of which is in the file the vault already holds."""
    path = make_session_file(tmp_path / "account.session", dc_id=4)

    view = read_session(path)

    assert view.present is True
    assert view.dc_id == 4
    assert view.server_address == "149.154.167.92"
    assert view.port == 443
    assert view.schema_version == 8
    assert view.auth_key_bytes == 256, "256 is the number that means the credential is whole"
    assert view.tables["sessions"] == 1
    assert "entities" in view.tables
    assert view.sha256 and view.size


def test_the_auth_key_itself_is_never_in_the_view(tmp_path: Path) -> None:
    """It is not redacted, it is absent: the key *is* the account, and a length is the only
    thing about it worth reporting."""
    known = b"K" * 256
    view = read_session(make_session_file(tmp_path / "account.session", auth_key=known))

    assert view.auth_key_bytes == 256
    assert "auth_key" not in vars(view)
    assert known.decode("latin-1") not in json.dumps(vars(view), default=str)


def test_a_truncated_key_is_drawn_as_wrong_rather_than_reported_as_fine(tmp_path: Path) -> None:
    view = read_session(make_session_file(tmp_path / "account.session", auth_key=b"short"))

    assert view.auth_key_bytes == 5, "the drawer compares this to 256 and colours it"


def test_a_session_that_is_not_a_database_is_reported_not_raised(tmp_path: Path) -> None:
    path = tmp_path / "account.session"
    path.write_bytes(b"this is not SQLite")

    view = read_session(path)

    assert view.present is True
    assert view.error is not None
    assert view.dc_id is None


def test_reading_a_session_leaves_no_journal_beside_it(tmp_path: Path) -> None:
    """`immutable=1`, like every other reader here. A drawer open must not touch a file a
    verification may be dialling with."""
    path = make_session_file(tmp_path / "account.session")
    before = sorted(p.name for p in tmp_path.iterdir())

    read_session(path)

    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_a_missing_session_is_the_ordinary_state_of_a_sold_account(tmp_path: Path) -> None:
    """Settlement archives the session into `sold/` before signing out, so the top-level file
    is gone. That is expected, not an error, and the drawer says so."""
    view = read_session(tmp_path / "account.session")

    assert view.present is False
    assert view.error is None


def test_the_table_counts_come_back(tmp_path: Path) -> None:
    """`entities` is how many peers the session has met — a blank account and a lived-in one
    read differently to a buyer, and nothing else in the app reports it."""
    path = make_session_file(tmp_path / "account.session")
    con = sqlite3.connect(path)
    try:
        con.executemany("INSERT INTO entities (id, hash) VALUES (?, ?)", [(1, 11), (2, 22)])
        con.commit()
    finally:
        con.close()

    assert read_session(path).tables["entities"] == 2


# ------------------------------------------------------- a note you can take back


def test_a_note_can_be_cleared_and_not_only_written(data_dir: Path, tmp_path: Path) -> None:
    """`if payload.notes is not None` accepted every note and refused every deletion.

    *Sent as null* and *not sent at all* arrive at Pydantic as the same value, so a handler
    that tests for `None` cannot tell "clear this" from "leave it alone" — and an operator
    could write a note and never take it back. The Note column on the inventory table is what
    made that reachable: a field you edit in place is a field you expect to be able to empty.
    """
    from sqlalchemy import select

    from app.server.api.routes.accounts import patch_account
    from app.server.api.schemas import AccountPatch
    from app.server.infra.db import session_scope
    from app.server.infra.models import Account
    from app.server.services.importing import Importer
    from tests.conftest import make_pair

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        patch_account(PHONE, AccountPatch(notes="ask again Friday"), session=session, _="operator")
    with session_scope() as session:
        assert (
            session.scalar(select(Account.notes).where(Account.phone == PHONE))
            == "ask again Friday"
        )

    # Cleared.
    with session_scope() as session:
        patch_account(PHONE, AccountPatch(notes=None), session=session, _="operator")
    with session_scope() as session:
        assert session.scalar(select(Account.notes).where(Account.phone == PHONE)) is None

    # And a body that does not mention notes leaves them alone.
    with session_scope() as session:
        patch_account(PHONE, AccountPatch(notes="second"), session=session, _="operator")
        patch_account(PHONE, AccountPatch(cost_cents=25), session=session, _="operator")
    with session_scope() as session:
        row = session.scalar(select(Account).where(Account.phone == PHONE))
        assert row.notes == "second", "an unmentioned field is untouched"
        assert row.cost_cents == 25
