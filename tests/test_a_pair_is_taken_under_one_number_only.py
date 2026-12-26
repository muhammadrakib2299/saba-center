"""One account is taken in under one number, and a pair that names two is held aside.

Found on 2026-12-26 with made-up accounts (``todo.md`` §52, 2 and 10). The number was the file's
name with everything but its digits dropped, and it was never held against the number written in
the ``.json``. Windows' own copy of a file, ``<number> (1).session``, became a second account with
one digit more. ``2026-12-26_07`` became the number 2026122607. Both copies hold one session, and
Telegram revokes a session it sees in use from two places.

And a pair whose name holds no number went to quarantine, although its ``.json`` names it.
"""

from __future__ import annotations

import pytest
from a_pair import held, import_folder, key_of, outcomes, pair, session_file, sidecar_file
from sqlalchemy import select

from app.server.domain.states import QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import QuarantineItem
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services.importing import preview

NUMBER = "19998887770"
OTHER = "19998887111"


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    made = tmp_path / "delivery"
    made.mkdir()
    yield made
    secret_box.lock()


@pytest.mark.parametrize(
    "copy", [f"{NUMBER} (1)", f"{NUMBER} - Copy", f"{NUMBER} - Copy (2)", f"{NUMBER}(3)"]
)
def test_windows_copy_of_a_pair_is_the_same_number(folder, copy):
    pair(folder, NUMBER)
    pair(folder, NUMBER, name=copy)

    seen = preview(folder, check_proxies=False)
    assert (seen.new, seen.duplicates) == (1, 1)

    done = outcomes(import_folder(folder))
    assert held() == [NUMBER]
    assert sorted(outcome for _, outcome, _ in done) == ["duplicate", "imported"]


def test_a_copied_session_with_no_json_is_the_same_number(folder):
    pair(folder, NUMBER)
    session_file(folder / f"{NUMBER} (1).session", key_of(NUMBER))
    import_folder(folder)
    assert held() == [NUMBER]


@pytest.mark.parametrize("name", ["2026-12-26_07", OTHER])
def test_a_pair_that_names_two_numbers_is_held_aside(folder, name):
    pair(folder, NUMBER, name=name)

    seen = preview(folder, check_proxies=False)
    (item,) = seen.items
    assert item.status == "two_numbers"
    assert NUMBER in item.detail
    assert (seen.new, seen.two_numbers) == (0, 1)

    done = outcomes(import_folder(folder))
    assert held() == []
    assert [outcome for _, outcome, _ in done] == ["quarantined"]
    assert NUMBER in done[0][2]
    with session_scope() as session:
        kept = list(session.scalars(select(QuarantineItem)))
        assert {row.reason for row in kept} == {QuarantineReason.COLLISION}
        assert sorted(row.filename for row in kept) == [f"{name}.json", f"{name}.session"]


@pytest.mark.parametrize("name", [f"{NUMBER}_1", f"{NUMBER}-1", "2026-12-26_07"])
def test_a_whole_copy_of_a_pair_that_is_taken_in_is_not_held_aside(folder, name):
    """It named two numbers and was held aside for a person to rename, although its session was
    the one just taken in. The pre-scan and the import both say whose copy it is."""
    pair(folder, NUMBER)
    pair(folder, NUMBER, name=name)

    seen = preview(folder, check_proxies=False)
    assert (seen.new, seen.duplicates, seen.two_numbers) == (1, 1, 0)

    done = outcomes(import_folder(folder))
    assert sorted(outcome for _, outcome, _ in done) == ["duplicate", "imported"]
    assert held() == [NUMBER]
    assert open_rows() == []


def open_rows() -> list[str]:
    """The files that are held aside and waiting for a person, by name."""
    with session_scope() as session:
        return sorted(
            session.scalars(
                select(QuarantineItem.filename).where(QuarantineItem.resolved_at.is_(None))
            )
        )


def test_a_pair_held_aside_is_closed_by_its_own_session_only(folder, tmp_path):
    """The session of one account with the ``.json`` of another. The other account's good pair
    came in and closed the row, and a session that was nowhere in stock was not named any more."""
    session_file(folder / f"{OTHER}.session", key_of(OTHER))
    sidecar_file(folder / f"{OTHER}.json", NUMBER)
    import_folder(folder)
    waiting = [f"{OTHER}.json", f"{OTHER}.session"]
    assert (held(), open_rows()) == ([], waiting)

    pair(tmp_path / "the other account", NUMBER)
    import_folder(tmp_path / "the other account")
    assert (held(), open_rows()) == ([NUMBER], waiting)

    pair(tmp_path / "put right", OTHER)
    import_folder(tmp_path / "put right")
    assert (held(), open_rows()) == ([OTHER, NUMBER], [])


def test_a_pair_held_aside_is_closed_when_its_files_get_the_right_name(folder, tmp_path):
    pair(folder, NUMBER, name=OTHER)
    import_folder(folder)
    assert open_rows() == [f"{OTHER}.json", f"{OTHER}.session"]

    pair(tmp_path / "renamed", NUMBER)
    import_folder(tmp_path / "renamed")
    assert (held(), open_rows()) == ([NUMBER], [])


def test_a_number_written_another_way_is_still_one_number(folder):
    """Mexico's mobile 1 after the 52, and a plus and spaces in the name."""
    session_file(folder / "+52 1 55 1234 5678.session", key_of("5215512345678"))
    sidecar_file(folder / "+52 1 55 1234 5678.json", "525512345678")
    assert preview(folder, check_proxies=False).new == 1
    import_folder(folder)
    assert held() == ["5215512345678"]


def test_a_json_with_no_number_of_its_own_goes_by_the_file_name(folder):
    session_file(folder / f"{NUMBER}.session", key_of(NUMBER))
    sidecar_file(folder / f"{NUMBER}.json", None)
    import_folder(folder)
    assert held() == [NUMBER]


def test_a_name_without_a_number_takes_the_one_in_its_json(folder):
    pair(folder, NUMBER, name="account_1")

    (item,) = preview(folder, check_proxies=False).items
    assert (item.status, item.phone) == ("new", NUMBER)

    import_folder(folder)
    assert held() == [NUMBER]


def test_a_pair_with_no_number_anywhere_keeps_both_its_files(folder):
    session_file(folder / "account_1.session", key_of(NUMBER))
    sidecar_file(folder / "account_1.json", None)
    import_folder(folder)
    assert held() == []
    with session_scope() as session:
        names = sorted(session.scalars(select(QuarantineItem.filename)))
    assert names == ["account_1.json", "account_1.session"]
