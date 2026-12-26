"""One note, two writers: the person who types it, and the app that adds its own lines.

Pure. The app appends what a check or a buyer said about a number, at any moment (**D73**). A
person's save is typed over the note as they last saw it, so the two are put together here: what
was typed, and under it every line the note has gained since.
"""

from __future__ import annotations


def with_what_was_added(typed: str | None, *, seen: str | None, now: str | None) -> str | None:
    """The note after a save: ``typed`` over ``seen``, where the note reads ``now`` by this time.

    A line that was in ``seen`` and is not in ``typed`` was taken out by the person, and stays
    out. ``None`` is a note with nothing left in it.
    """
    typed = (typed or "").strip()
    known = {line.strip() for line in f"{seen or ''}\n{typed}".splitlines()}
    gained = [
        line.strip()
        for line in (now or "").splitlines()
        if line.strip() and line.strip() not in known
    ]
    return "\n".join([typed, *gained] if typed else gained) or None
