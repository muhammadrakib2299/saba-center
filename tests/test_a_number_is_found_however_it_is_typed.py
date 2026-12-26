"""The search box finds a number and a name however a person writes them (``todo.md`` §53, 10).

It found nothing for a first and a last name together, nor for a number typed the way it is
dialled at home (*07911 …*) or from abroad (*00 44 …*). It took ``%`` and ``_`` for *anything*, so
*50%* listed every account with a 50 in it. And it took the digits out of any text: *anna22* listed
every number with 22 in it.
"""

from __future__ import annotations

import pytest

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.services import inventory
from app.server.services.inventory import AccountFilter

PEOPLE = [
    # phone, username, first, last, note, country
    ("447911123456", "anna_smith", "Anna", "Smith", "", "gb"),
    ("8801712345678", "annasmith", "Karim", "Uddin", "paid 50% in advance", "bd"),
    ("15550002200", "", "Bo", "", "50 left", "us"),
    ("491511234567", "bo22", "O'Neil", "van der Berg", "path a\\b", "de"),
]


@pytest.fixture
def session():
    from app.server.schema import ensure_schema

    ensure_schema()
    with session_scope() as opened:
        for phone, username, first, last, note, iso in PEOPLE:
            opened.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    username=username,
                    first_name=first,
                    last_name=last,
                    notes=note,
                    country_iso=iso,
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                )
            )
        opened.flush()
        yield opened


def _found(session, typed: str) -> set[str]:
    rows, total = inventory.list_accounts(session, AccountFilter(q=typed))
    assert total == len(rows)
    return {row.country_iso for row in rows}


@pytest.mark.parametrize(
    ("typed", "whose"),
    [
        # a number: as it is stored, with a plus, from abroad, at home, in groups, in part
        ("447911123456", {"gb"}),
        ("+44 7911 123456", {"gb"}),
        ("0044 7911 123456", {"gb"}),
        ("07911 123456", {"gb"}),
        ("(07911) 123-456", {"gb"}),
        ("01712345678", {"bd"}),
        ("3456", {"gb", "bd", "de"}),
        ("0002200", {"us"}),
        # a name: either, both, the other case, with the space that was typed
        ("anna", {"gb", "bd"}),
        ("Anna Smith", {"gb"}),
        ("  anna   smith ", {"gb"}),
        ("smith anna", {"gb"}),
        ("o'neil van der berg", {"de"}),
        ("@bo22", {"de"}),
        ("@anna_smith", {"gb"}),
        # what is written is what is meant
        ("anna_smith", {"gb"}),
        ("50%", {"bd"}),
        ("_", {"gb"}),
        ("%", {"bd"}),
        ("a\\b", {"de"}),
        # digits inside a word are not a number
        ("anna22", set()),
        ("bo22", {"de"}),
        ("de", {"de"}),
    ],
)
def test_it_is_found_as_it_is_typed(session, typed, whose):
    assert _found(session, typed) == whose


def test_nothing_typed_leaves_nothing_out(session):
    assert len(_found(session, "   ")) == len(PEOPLE)
