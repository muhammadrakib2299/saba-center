"""A phone number in a log line is masked however it is written, and nothing else is changed.

Found by the security audit of 2026-12-26. The rule looked for a number that stands as a word of
its own. ``phone_6281234567890`` is one word, a buyer writes ``+62 812-3456-7890``, and both went
into ``app.jsonl`` whole. Every number here is made up.
"""

from __future__ import annotations

import pytest

from app.server.infra.logging import scrub

MASKED = "62812…890"


def _logged(text: str) -> str:
    return scrub(None, "info", {"event": text})["event"]


@pytest.mark.parametrize(
    "written",
    [
        "6281234567890",
        "+6281234567890",
        "+62 812-3456-7890",
        "+62 (812) 3456.7890",
        "phone_6281234567890",
        "6281234567890_1.session",
        "accepted:6281234567890x",
    ],
)
def test_a_number_is_masked(written) -> None:
    said = _logged(f"the buyer said {written} is in")
    assert MASKED in said
    assert "6281234567890" not in said and "3456" not in said


@pytest.mark.parametrize(
    "written",
    [
        # Digests and ids: a run of digits in one is no number, and half of one finds nothing.
        "3f1c9a0b12345678901234de56789abc",
        "a" * 20 + "1234567890123" + "b" * 31,
        "at 2026-12-26T14:06:00Z",
        "+12 accounts, 34 more",
        "import 10001",
    ],
)
def test_what_is_no_number_is_left_as_it_is(written) -> None:
    assert _logged(written) == written
