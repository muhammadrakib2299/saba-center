"""A copied ``.session`` is never a second account, and never takes its own pair's place.

Found by a review on 2026-12-26, before the change that caused it was pushed. A ``.session`` with
no ``.json`` beside it is taken in with a ``.json`` built here, and its number is what its file's
name holds. Two copies of one file showed what that costs:

* ``<number>_1.session`` beside the pair became a second account, with one digit more. An account
  that has no exit is now given one, so the copy was dialled through an exit of its own while the
  original was open. Telegram revokes a session it sees in use from two places.
* ``<number> (1).session`` comes before ``<number>.session`` in a list of names. The copy was
  taken in first, and the whole pair was then *already in inventory*: its cloud password and its
  own exit were dropped, and Telegram was asked for a seven-day reset of a password that was in
  the folder.

A copy is told by its key, which no name changes.
"""

from __future__ import annotations

import pytest
from a_pair import held, import_folder, key_of, outcomes, pair, session_file
from sqlalchemy import func, select

from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy, QuarantineItem, Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services.importing import preview

NUMBER = "19998887770"
OTHER = "19998887111"
WORD = "a-made-up-word"
EXIT = {
    "proxy_type": "socks5",
    "addr": "203.0.113.7",
    "port": 1080,
    "username": "made-up-user",
    "password": "made-up-pass",
}

#: The names a copy of ``<number>.session`` is given: by Windows, by 7-Zip and by browsers, by
#: hand, and by a program that names a file by something other than the number.
COPIES = [
    f"{NUMBER} (1)",
    f"{NUMBER} - Copy",
    f"{NUMBER}_1",
    f"{NUMBER}-1",
    f"{NUMBER}.1",
    f"{NUMBER} 2",
    f"1_{NUMBER}",
    f"copy1_{NUMBER}",
    "7000000001",
]


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    made = tmp_path / "delivery"
    made.mkdir()
    yield made
    secret_box.lock()


def copy_of(folder, number: str, name: str) -> None:
    session_file(folder / f"{name}.session", key_of(number))


def the_account(number: str) -> tuple[bool, str | None, str]:
    """``(is its password kept, which exit it dials through, where it is)``."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == number))
        exit_ = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        return (
            account.twofa_password_enc is not None,
            exit_.host if exit_ else None,
            account.availability.value,
        )


@pytest.mark.parametrize("name", COPIES)
def test_a_copy_beside_its_pair_is_not_taken_in(folder, name):
    pair(folder, NUMBER, twoFA=WORD, proxy=EXIT)
    copy_of(folder, NUMBER, name)

    seen = preview(folder, check_proxies=False)
    assert (seen.new, seen.duplicates) == (1, 1)
    (said,) = [item.detail for item in seen.items if item.status == "duplicate"]
    assert f"{NUMBER}.session" in said  # which file it is a copy of

    done = outcomes(import_folder(folder, verify=True))
    assert sorted(outcome for _, outcome, _ in done) == ["duplicate", "imported"]
    assert [detail for _, outcome, detail in done if outcome == "duplicate"] == [said]
    assert held() == [NUMBER]
    assert the_account(NUMBER) == (True, "203.0.113.7", "unverified")
    with session_scope() as session:
        dials = session.scalar(select(func.count(Task.id)).where(Task.kind == "verify_account"))
        assert dials == 1


@pytest.mark.parametrize("name", COPIES)
def test_the_same_folder_a_second_time_brings_nothing(folder, name):
    """Importing a folder again is the documented way to work (**B1**)."""
    pair(folder, NUMBER, twoFA=WORD, proxy=EXIT)
    copy_of(folder, NUMBER, name)
    import_folder(folder)

    assert preview(folder, check_proxies=False).new == 0
    done = outcomes(import_folder(folder))
    assert [outcome for _, outcome, _ in done] == ["duplicate", "duplicate"]
    assert held() == [NUMBER]


@pytest.mark.parametrize("name", COPIES[:-1])
@pytest.mark.parametrize("with_another_pair", [True, False])
def test_a_copy_that_comes_later_is_known_by_the_session_already_held(
    folder, tmp_path, name, with_another_pair
):
    """On its own, or beside a pair whose api credentials a lone session would be given. A name
    that holds nothing of the number is not among these: ``todo.md`` §56."""
    pair(folder, NUMBER, twoFA=WORD, proxy=EXIT)
    import_folder(folder)

    later = tmp_path / "later"
    copy_of(later, NUMBER, name)
    if with_another_pair:
        pair(later, OTHER)

    seen = preview(later, check_proxies=False)
    assert (seen.new, seen.duplicates) == (int(with_another_pair), 1)
    done = outcomes(import_folder(later))
    assert sorted(outcome for _, outcome, _ in done) == (
        ["duplicate", "imported"] if with_another_pair else ["duplicate"]
    )
    assert held() == ([OTHER, NUMBER] if with_another_pair else [NUMBER])
    with session_scope() as session:
        assert session.scalar(select(func.count(QuarantineItem.id))) == 0


def test_of_two_lone_copies_the_one_whose_name_has_no_mark_is_taken(folder):
    pair(folder, OTHER)  # what a lone session is given its api credentials from
    copy_of(folder, NUMBER, f"{NUMBER}-1")
    copy_of(folder, NUMBER, NUMBER)

    seen = preview(folder, check_proxies=False)
    assert (seen.new, seen.duplicates) == (2, 1)
    import_folder(folder)
    assert held() == [OTHER, NUMBER]


def test_a_lone_session_with_a_key_of_its_own_is_taken_in(folder):
    pair(folder, NUMBER)
    copy_of(folder, OTHER, OTHER)

    assert preview(folder, check_proxies=False).new == 2
    import_folder(folder)
    assert held() == [OTHER, NUMBER]


@pytest.mark.parametrize("name", COPIES[:-1])
def test_a_copy_does_not_take_a_number_out_of_2fa_waiting(folder, tmp_path, name):
    """Saved at the password wall: only a pair the registrator made anew replaces it, and a copy
    of the same session, with a ``.json`` built here that says nothing of the wall, is not one."""
    pair(folder, NUMBER, twofa_state="wall_only")
    pair(folder, OTHER)
    copy_of(folder, NUMBER, name)
    import_folder(folder)
    assert the_account(NUMBER)[2] == Availability.LOCKED_2FA.value

    later = tmp_path / "later"
    copy_of(later, NUMBER, name)
    pair(later, OTHER)
    assert preview(later, check_proxies=False).new == 0
    import_folder(later)
    assert held() == [OTHER, NUMBER]
    assert the_account(NUMBER)[2] == Availability.LOCKED_2FA.value


def test_a_session_made_anew_does(folder, tmp_path):
    """…with no ``.json`` as with one. The import took it, and the pre-scan had said that the
    number was *already in inventory*."""
    pair(folder, NUMBER, twofa_state="wall_only")
    import_folder(folder)

    later = tmp_path / "later"
    session_file(later / f"{NUMBER}.session", key_of("made anew"))
    pair(later, OTHER)
    seen = preview(later, check_proxies=False)
    assert sorted(item.status for item in seen.items) == ["new", "reimport"]
    import_folder(later)
    assert the_account(NUMBER)[2] == Availability.UNVERIFIED.value


def test_a_lone_session_that_cannot_be_read_is_said_before_the_import(folder):
    """The pre-scan promised it as *new*, and the import then found it broken."""
    pair(folder, NUMBER)
    (folder / f"{OTHER}.session").write_bytes(b"not a database")

    seen = preview(folder, check_proxies=False)
    assert (seen.new, seen.unreadable) == (1, 1)
    done = outcomes(import_folder(folder))
    assert sorted(outcome for _, outcome, _ in done) == ["imported", "quarantined"]
