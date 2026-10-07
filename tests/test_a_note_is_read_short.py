"""A note on Inventory reads short, and every line the app writes has a short reading (§267).

**Asked**, 2026-09-18, from `/inventory`: *"every table had Note column — there showing note,
but the note text are too much long, too much big text like paragraph … make all note shortly
with meaningful"*. On the laptop 2,258 accounts carry a note; 2,214 are the same 55-character
sentence, and the longest runs to 384 characters over five lines.

The note is not rewritten — every line is a record, some of them evidence — so the *cell* reads
it short: `components/notes.ts` turns each line the app wrote into a few words and a day, and
leaves a line the operator typed as typed. Which only works while the reader knows every shape
the writers produce, and they live in two languages in two halves of the tree. These hold the
halves together:

* **the lines themselves** — made by the server's own writers wherever a writer is a pure
  function (`outcomes.note_line`, `inventory.refusal_note`, `scrubbing._sentence`,
  `cloud_password._note`), and otherwise in the exact shape the writer's f-string gives — are
  read by the browser's own `readLine`, run under Node, and **none may come back as typed** (a
  paragraph again) or longer than a tag;
* **the anchors** — the words each writer starts its line with are still in its source, so a
  writer that changes them turns this red instead of quietly turning its lines back into
  paragraphs on the screen.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.server.domain.buyer_messages import EventKind
from app.server.infra.telegram.gateway import ScrubReport
from app.server.services import (
    cloud_password,
    importing,
    inventory,
    outcomes,
    scrubbing,
    verification,
)
from tests.conftest import run_typescript

ROOT = Path(__file__).resolve().parents[1]
NOTES_TS = ROOT / "app/web/src/components/notes.ts"
SERVER = ROOT / "app/server/services"
WHEN = datetime(2026, 9, 18, 10, 45, tzinfo=UTC)
STAMP = f"{WHEN:%Y-%m-%d %H:%M}Z"

#: What a tag may cost: the Note column is 220px, about thirty characters of a day beside it.
LONGEST = 34


def _cloud(said: str) -> str:
    account = SimpleNamespace(notes=None)
    cloud_password._note(account, said)  # the writer itself, onto a row of our own
    return account.notes


def _lines() -> dict[str, str | None]:
    """Every shape of line the app writes onto a note, mapped to the short reading it must get
    (or `None` where only its being read at all is asserted)."""
    quoted = SimpleNamespace(raw="👎 Number already exists")
    return {
        # outcomes.note_line — a buyer's answer, in our words and then quoted.
        outcomes.note_line(
            "TG-LioN | API", outcomes.Outcome("already sent — not yet: TG GET"), quoted, when=WHEN
        ): "TG-LioN: duplicate",
        outcomes.note_line(
            "TG GET",
            outcomes.Outcome("already sent — nobody else prices this country"),
            None,
            when=WHEN,
        ): "TG GET: duplicate · sole buyer",
        outcomes.note_line(
            "TG GET",
            outcomes.Outcome("already sent — every buyer for this country has seen it"),
            None,
            when=WHEN,
        ): "TG GET: duplicate · no buyer left",
        outcomes.note_line(
            "TG GET",
            outcomes.Outcome("already sent — by hand only: NewOne Receiver"),
            None,
            when=WHEN,
        ): "TG GET: duplicate · by hand only",
        outcomes.note_line(
            "TG GET", outcomes._NOT_THE_NUMBER[EventKind.FULL], None, when=WHEN
        ): "TG GET: country full",
        outcomes.note_line(
            "TG GET", outcomes._NOT_THE_NUMBER[EventKind.BLOCKED], None, when=WHEN
        ): "TG GET: blocked · our session live",
        outcomes.note_line(
            "TG GET", outcomes._NOT_THE_NUMBER[EventKind.UNAVAILABLE], None, when=WHEN
        ): "TG GET: maintenance",
        outcomes.note_line("TG-LioN | API", outcomes._FROZEN, None, when=WHEN): "TG-LioN: frozen",
        outcomes.note_line("TG GET", outcomes._SPAM, None, when=WHEN): "TG GET: spam-limited",
        outcomes.note_line("TG GET", outcomes._DELETED, None, when=WHEN): "TG GET: deleted",
        outcomes.note_line("TG GET", outcomes._TWO_FA, None, when=WHEN): "TG GET: 2FA in the way",
        # the wording before §239, still on rows written then
        f'{STAMP} — TG-LioN | API: this buyer has seen it before — 2 buyers left to try — "👎 Number already exists"': "TG-LioN: duplicate · 2 left",
        # inventory.refusal_note — a spam refusal after the hand-over
        inventory.refusal_note(
            "TG GET", SimpleNamespace(code="ixTSBr"), signed_out=True, when=WHEN
        ): "TG GET: spam · sale void",
        inventory.refusal_note(
            "TG-LioN | API", SimpleNamespace(code=None), signed_out=False, when=WHEN
        ): "TG-LioN: spam · sale void",
        # scrubbing._record's line, around scrubbing._sentence
        f"{STAMP} — Cleared: {scrubbing._sentence(ScrubReport(still_signed_in=True, chats_cleared=3, chats_left=1, contacts_removed=15))}; re-reading the chats": "Cleared · 3 chats, 15 contacts",
        f"{STAMP} — Cleared: {scrubbing._sentence(ScrubReport(still_signed_in=True))}; re-reading the chats": "Cleared · already clean",
        f"{STAMP} — Cleared: {scrubbing._sentence(ScrubReport(still_signed_in=True, chats_cleared=1, sessions_too_young_until=WHEN))}; re-reading the chats": "Cleared · 1 chat",
        f"{STAMP} — Cleared: {scrubbing._sentence(ScrubReport(still_signed_in=False))}; re-reading the chats": "Clear · session gone",
        # cloud_password._note, with every sentence the 2FA path passes it
        _cloud("found at verification; reset queued"): "2FA found · reset queued",
        _cloud(
            "found at verification; the automatic reset is switched off"
        ): "2FA found · auto-reset off",
        _cloud(
            "found at verification; a reset is already queued"
        ): "2FA found · reset already queued",
        _cloud("found on the row; moved to 2FA Waiting"): "2FA found · moved to Waiting",
        _cloud("removed; back in stock, clearing data"): "2FA removed · back in stock",
        _cloud(f"reset asked; Telegram completes {WHEN:%d %b %H:%M}Z"): "2FA reset → 18 Sep",
        # todo.md §2a: Telegram's own password step, no longer filed dead
        _cloud(cloud_password.password_step_said(held=True)): "Stopped at 2FA · password held",
        _cloud(cloud_password.password_step_said(held=False)): "Stopped at 2FA · no password",
        # writers inside database work, in the exact shape of their f-strings (anchored below)
        f"{STAMP} — Import: {importing.WALL_NOTE}": "Password wall · never signed in",
        # todo.md §3: a password the registrator kept, parked in 2FA Waiting without a dial
        f"{STAMP} — Import: {importing.PROTECTED_NOTE}": "2FA · password not handed over",
        f"{STAMP} — Telegram: You tried to use a method that is not available for frozen accounts": "Frozen by Telegram",
        f"{STAMP} — Marked dead by rakib06: no answer from Telegram in 8 days, 4 attempts through fresh exits": "Dead · no answer in 8d",
        f"{STAMP} — {verification.UNDIALABLE[0].upper()}{verification.UNDIALABLE[1:]}": "No API keys · can't dial",
        "Telegram answered dead: Telegram holds no authorisation": "Dead · not signed in",
        "Telegram answered dead: the auth key is not registered": "Dead · key revoked",
        "Telegram answered banned": "Banned",
        "Sidecar rebuilt on import (2026-09-16): the registrator wrote none. Number and country read from the file name, api_id 6 borrowed from this delivery. No cloud password — if this account has one, it will show as 2FA once Telegram is asked.": "Sidecar rebuilt · api_id 6",
        "Handed over before: a sale of $0.85 is on the books from 2026-09-08. Imported again 2026-09-15.": "Sold before · $0.85",
        "Handed over before: a sale of $0.00 is on the books from 2026-09-08. Imported again 2026-09-15.": "Sold before",
        "Handed over before: TG GET credited it on 2026-09-07 10:00Z; a sale of $0.60 is on the books from 2026-09-07. Imported again 2026-09-15.": "Sold before · TG GET paid",
        "Handed over before: TG GET refused it on 2026-09-07 10:00Z (🔓 : Rz12Db). Imported again 2026-09-15.": "Refused before · TG GET",
        # §271: the importer's *refused it as frozen* read past as a sale whenever one stood by.
        "Handed over before: TG GET refused it as frozen on 2026-09-07 10:00Z; a sale of $0.60 is on the books from 2026-09-07. Imported again 2026-09-15.": "Frozen before · TG GET",
    }


def _read(lines: list[str], tmp_path: Path, *, tz: str | None = None) -> list[dict]:
    return run_typescript(
        NOTES_TS, "input.map((line) => mod.readLine(line))", lines, tmp_path, tz=tz
    )


def test_every_line_the_app_writes_has_a_short_reading(tmp_path: Path) -> None:
    lines = _lines()
    read = _read(list(lines), tmp_path)
    for (line, expected), got in zip(lines.items(), read, strict=True):
        assert not got["typed"], f"read as the operator's own, so drawn whole: {line!r}"
        assert len(got["short"]) <= LONGEST, (got["short"], line)
        if expected is not None:
            assert got["short"] == expected, (line, got["short"])


def test_a_line_the_operator_typed_is_theirs(tmp_path: Path) -> None:
    """Their words are not the app's to shorten: shown as typed (the cell clamps them to two
    lines, and the hover and the edit box carry every word)."""
    typed = "hold for the Dhaka client — ask before selling"
    (got,) = _read([typed], tmp_path)
    assert got["typed"] is True
    assert got["short"] == typed


def test_the_day_is_the_day_the_line_was_written(tmp_path: Path) -> None:
    (dated, undated) = _read(
        [
            f"{STAMP} — Import: {importing.WALL_NOTE}",
            "Telegram answered dead: Telegram holds no authorisation",
        ],
        tmp_path,
    )
    assert dated["day"] == "18 Sep"
    assert undated["day"] is None


def test_the_day_is_the_operators_day_not_utcs(tmp_path: Path) -> None:
    """§271. The stamps are UTC; every other date on the row is the operator's own. Read as
    written, a line from 20:30Z carried the day before at UTC+6 — six hours of every day."""
    late = [
        f"2026-09-18 20:30Z — Import: {importing.WALL_NOTE}",
        "2026-09-18 10:45Z — Cloud password: reset asked; Telegram completes 18 Sep 20:05Z",
    ]
    (wall, reset) = _read(late, tmp_path, tz="Asia/Dhaka")
    assert wall["day"] == "19 Sep"
    assert reset["short"] == "2FA reset → 19 Sep"
    (wall, reset) = _read(late, tmp_path, tz="UTC")
    assert wall["day"] == "18 Sep"
    assert reset["short"] == "2FA reset → 18 Sep"


def test_telegrams_verdict_keeps_its_written_place(tmp_path: Path) -> None:
    """§271. The verdict is the line that says *why* a row is on the Dead tab, and it carries
    no date. Sorted as the oldest of all, it fell under the cell's `+N more` on any row with
    two dated lines — two 2FA lines and then the dead verification, say."""
    note = "\n".join(
        [
            _cloud("found at verification; reset queued"),
            _cloud(f"reset asked; Telegram completes {WHEN:%d %b %H:%M}Z"),
            "Telegram answered dead: the auth key is not registered",
        ]
    )
    shown = run_typescript(
        NOTES_TS, "mod.readNote(input).map((line) => line.short)", note, tmp_path
    )
    assert shown[0] == "Dead · key revoked", shown


def test_a_clipped_line_never_ends_in_half_a_character(tmp_path: Path) -> None:
    """§271. A slice counts UTF-16 units: an emoji on the edge kept one half and drew as `�`,
    and a flag — two characters that draw as one — could keep one of its two."""
    cut = run_typescript(
        NOTES_TS,
        "input.map(([text, max]) => mod.clip(text, max))",
        [["A" * 23 + "🎉🎉 tail", 24], ["pressed " + "🇹🇭" * 7 + " 0.20$", 17]],
        tmp_path,
    )
    for text in cut:
        assert "�" not in text
        assert not any(0xD800 <= ord(ch) <= 0xDFFF for ch in text), repr(text)
    assert cut[1] == "pressed 🇹🇭🇹🇭…", "a flag is two characters and one picture"


#: The words each writer begins its line with, in the source that writes them — the half the
#: reader cannot see. (file, the words in the writer, the words the reader matches on)
ANCHORS = [
    ("inventory.py", 'f"Telegram answered {result}"', "Telegram answered"),
    (
        "inventory.py",
        "refused this number as spam after the hand-over",
        "refused this number as spam after the hand-over",
    ),
    (
        "importing.py",
        'WALL_NOTE = "saved at the cloud-password wall',
        "Import: saved at the cloud-password wall",
    ),
    ("importing.py", 'Z — Import: {WALL_NOTE}"', "Import: saved at the cloud-password wall"),
    (
        "importing.py",
        '"a cloud password is set and the registrator did not hand it over',
        "Import: a cloud password is set",
    ),
    ("importing.py", 'Z — Import: {PROTECTED_NOTE}"', "Import: a cloud password is set"),
    (
        "cloud_password.py",
        "the session stopped at the password step",
        "stopped at the password step",
    ),
    ("importing.py", 'f"Sidecar rebuilt on import (', "Sidecar rebuilt on import"),
    ("importing.py", "api_id {api_id} borrowed", "api_id"),
    ("importing.py", 'note = "Handed over before: "', "Handed over before:"),
    ("importing.py", 'f". Imported again {utcnow():%Y-%m-%d}."', "Imported again"),
    ("cloud_password.py", "Z — Cloud password: ", "Cloud password:"),
    ("outcomes.py", "Z — Telegram: {said}", "Telegram:"),
    ("outcomes.py", 'Z — {buyer_name}: {outcome.words}{quoted}"', "([^:]{1,40}): (.*)"),
    ("scrubbing.py", "Z — Cleared: {_sentence(report)}; re-reading the chats", "Cleared:"),
    ("scrubbing.py", "chat(s) cleared", "chat\\(s\\) cleared"),
    ("scrubbing.py", "contact(s) removed", "contact\\(s\\) removed"),
    ("scrubbing.py", "nothing was left to clear", "nothing was left to clear"),
    ("unreachable.py", "Z — Marked dead by {actor}: no answer from Telegram in", "Marked dead by"),
    ("verification.py", 'UNDIALABLE = "has no API credentials', "Has no API credentials"),
]


@pytest.mark.parametrize(("file", "written", "read"), ANCHORS)
def test_each_writer_still_says_what_the_reader_reads(file: str, written: str, read: str) -> None:
    assert written in (SERVER / file).read_text(encoding="utf-8"), (
        f"services/{file} no longer writes {written!r} — say it the new way in "
        "app/web/src/components/notes.ts too, or its lines go back to being paragraphs"
    )
    assert read in NOTES_TS.read_text(encoding="utf-8"), f"notes.ts no longer reads {read!r}"
