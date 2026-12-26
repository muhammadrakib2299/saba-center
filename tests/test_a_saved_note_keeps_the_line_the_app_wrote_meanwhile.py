"""A note that a person saves never deletes a line the app wrote while they were typing.

Two write into one note. The person types; the app appends what a check or a buyer said about the
number. The save replaced the whole note, so it deleted every line the page had not read yet, and
the page had always missed the one that matters most: a check that comes back dead writes its line
and moves the number to another tab in the same moment, the row goes, and the box in it is saved
as it goes. The line that says why the number is dead was gone (2026-12-26, `bugs.md`).

So a save says which note it was typed over (``notes_seen``), and the server keeps what the note
has gained since.
"""

from __future__ import annotations

from app.server.api.routes.accounts import patch_account
from app.server.api.schemas import AccountPatch
from app.server.domain.notes import with_what_was_added
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.schema import ensure_schema
from app.server.services import inventory

PHONE = "380500000001"
LINE = "Telegram answered dead: the session is revoked"


def _a_number(note: str | None) -> None:
    ensure_schema()
    with session_scope() as session:
        number = Account(phone=PHONE, vault_path=f"vault/{PHONE}", notes=note)
        number.availability = Availability.SELLABLE
        session.add(number)


def _the_app_writes(line: str) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        account.notes = f"{account.notes}\n{line}" if account.notes else line


def _saved(**body) -> str | None:
    with session_scope() as session:
        return patch_account(PHONE, AccountPatch(**body), session=session, _="operator").notes


def test_the_line_written_while_the_note_was_typed_is_kept_under_it():
    _a_number("ask Rahim")
    _the_app_writes(LINE)
    assert _saved(notes="ask Rahim at 5", notes_seen="ask Rahim") == f"ask Rahim at 5\n{LINE}"


def test_a_line_the_person_was_shown_and_took_out_stays_out():
    _a_number(f"ask Rahim\n{LINE}")
    assert _saved(notes="ask Rahim", notes_seen=f"ask Rahim\n{LINE}") == "ask Rahim"


def test_an_emptied_note_keeps_only_the_line_it_had_not_shown():
    _a_number("ask Rahim")
    _the_app_writes(LINE)
    assert _saved(notes=None, notes_seen="ask Rahim") == LINE


def test_a_note_over_an_empty_one_and_an_emptied_note_are_what_was_typed():
    _a_number(None)
    assert _saved(notes="ask Rahim", notes_seen=None) == "ask Rahim"
    assert _saved(notes=None, notes_seen="ask Rahim") is None


def test_a_program_that_does_not_say_what_it_saw_still_replaces_the_note():
    _a_number(f"ask Rahim\n{LINE}")
    assert _saved(notes="only this") == "only this"


def test_the_same_line_is_not_written_twice():
    """The save that was refused, sent again after it had reached the server after all."""
    assert with_what_was_added("a\nb", seen="a", now="a\nb") == "a\nb"
    # The spaces a line ends in do not make it another line.
    assert with_what_was_added("a", seen="a  ", now="a \n\nc") == "a\nc"
