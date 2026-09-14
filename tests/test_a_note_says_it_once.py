"""A note on a row says what happened, once, in as few words as carry it.

**Asked for**, 2026-09-15: *"every table Note column automatically added notes, but too much
big text make it short and meaning full note"*.

Measured before changing anything, on this installation's own 1,006 noted accounts: **1,011
lines, median 55 characters, and 39 over eighty.** The median was never the problem. The tail
was, and the tail is one buyer — TG GET answers a cloud password with a hundred characters of
apology while the verdict written immediately before it already says *a cloud password is in
the way*. That line was **163 characters to say one thing twice**.

So the buyer's reply is quoted **whole or not at all**, and only when it fits. Truncation was
tried first and rejected: a half-sentence ending in an ellipsis is still long, no longer exact,
and no longer the thing a marker could be written against.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.server.domain.states import Availability
from app.server.services.outcomes import _SAID_MAX, Outcome, note_line

WHEN = datetime(2026, 9, 14, 21, 54, tzinfo=UTC)


class _Event:
    """Only ``raw`` is read by :func:`note_line`."""

    def __init__(self, raw: str) -> None:
        self.raw = raw


#: The real sentence, from TG GET, that the operator was looking at when they asked.
BOILERPLATE = (
    "❕- Sorry, you must cancel two-step verification before adding the account "
    "due to tight restrictions."
)


def test_a_reply_that_only_repeats_the_verdict_is_not_quoted() -> None:
    line = note_line(
        "TG GET",
        Outcome("a cloud password is in the way", Availability.LOCKED_2FA),
        _Event(BOILERPLATE),
        when=WHEN,
    )

    assert line == "2026-09-14 21:54Z — TG GET: a cloud password is in the way"
    assert len(line) < 80, f"{len(line)} characters: {line}"
    assert "Sorry" not in line, "the apology is in buyer_messages, not on the row"


def test_a_reply_that_is_the_whole_message_is_kept_exactly() -> None:
    """The other half, and the reason this is a budget rather than a ban.

    These two are the verdict itself — no paraphrase of them would be shorter or clearer, and
    they are what a marker gets written against.
    """
    for said in ("👎 Number already exists", "🔴 Deleted +584248712668 No Add"):
        line = note_line(
            "TG-LioN | API", Outcome("this buyer has seen it before"), _Event(said), when=WHEN
        )
        assert f'"{said}"' in line, line


def test_a_reply_is_never_cut_in_half() -> None:
    """Whole or nothing: no note ends in a truncated quotation."""
    for said in (BOILERPLATE, "x" * (_SAID_MAX + 1), "y" * _SAID_MAX):
        line = note_line("TG GET", Outcome("refused"), _Event(said), when=WHEN)
        assert not line.endswith('…"'), line
        if len(said) > _SAID_MAX:
            assert '"' not in line, line
        else:
            assert line.endswith(f'"{said}"'), line


def test_a_buyer_that_said_nothing_reads_as_the_verdict_alone() -> None:
    line = note_line("TG GET", Outcome("the buyer was under maintenance"), None, when=WHEN)
    assert line == "2026-09-14 21:54Z — TG GET: the buyer was under maintenance"
