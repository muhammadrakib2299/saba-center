"""One account's conversations as a file: an Excel workbook, a CSV, or JSON.

Metadata only. The no-stored-content rule (P7) holds for the export exactly as it holds for
the table it reads: every column is a name, an id, a flag, a count or a date that Telegram
attaches to the *chat*. What anyone said in it is not here and cannot be — the database
never had it.

Three shapes, because three readers:

* **.xlsx** — a person in Excel. Names in any script survive (a UTF-8 CSV without a
  byte-order mark opens as mojibake in Excel on Windows), dates are real dates, ids stay
  ids, and each kind gets a sheet, so *the bots* is a tab rather than a filter.
* **.csv** — anything that eats a spreadsheet. UTF-8 with a BOM for Excel's benefit,
  formulas disarmed.
* **.json** — a program. Typed values, nothing flattened to text, with the account and the
  scan alongside.

Every row of the scan, every time. The previous export paged through the same query the
screen uses and stopped at the page bound — 200 rows of what the screen called 388.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from ..infra.models import AccountConversation
from ..infra.telegram.gateway import iso_utc

FORMATS: tuple[str, ...] = ("xlsx", "csv", "json")

MEDIA_TYPES: dict[str, str] = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json; charset=utf-8",
}

#: Column key → header, in the order every file lists them. The keys are the JSON's; the
#: headers are the spreadsheets'.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("type", "Type"),
    ("chat_kind", "Chat kind"),
    ("name", "Name"),
    ("first_name", "First name"),
    ("last_name", "Last name"),
    ("username", "Username"),
    ("link", "Link"),
    ("telegram_id", "Telegram id"),
    ("phone", "Phone"),
    ("members", "Members"),
    ("last_message_at", "Last message (UTC)"),
    ("last_message_by", "Last message by"),
    ("last_message_id", "Last message id"),
    ("unread", "Unread"),
    ("unread_mentions", "Unread mentions"),
    ("unread_reactions", "Unread reactions"),
    ("last_seen", "Last seen"),
    ("pinned", "Pinned"),
    ("archived", "Archived"),
    ("muted", "Muted"),
    ("mute_until", "Muted until (UTC)"),
    ("has_draft", "Has draft"),
    ("verified", "Verified"),
    ("premium", "Premium"),
    ("scam", "Scam"),
    ("fake", "Fake"),
    ("restricted", "Restricted"),
    ("restriction_reason", "Restriction reason"),
    ("deleted", "Deleted account"),
    ("support", "Telegram support"),
    ("contact", "Contact"),
    ("mutual_contact", "Mutual contact"),
    ("has_photo", "Has photo"),
    ("creator", "Created by you"),
    ("admin", "You are admin"),
    ("left", "Left"),
    ("joined_at", "Joined / created (UTC)"),
    ("linked_chat", "Linked chat"),
    ("protected_content", "Protected content"),
    ("slow_mode", "Slow mode"),
    ("deactivated", "Deactivated"),
    ("scan_id", "Scan"),
    ("scanned_at", "Scanned (UTC)"),
    ("row_id", "Row"),
)

KIND_ORDER: dict[str, int] = {
    "person": 0,
    "bot": 1,
    "group": 2,
    "supergroup": 3,
    "channel": 4,
    "unknown": 5,
}

KIND_LABELS: dict[str, str] = {
    "person": "People",
    "bot": "Bots",
    "group": "Groups",
    "supergroup": "Supergroups",
    "channel": "Channels",
    "unknown": "Unknown",
}

#: Which rows each workbook sheet holds after *All*. Groups and supergroups share one: an
#: operator asking "which groups am I in" does not care which wire type Telegram upgraded
#: them to. *Unknown* appears only when there is something to put on it.
SHEETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("People", ("person",)),
    ("Bots", ("bot",)),
    ("Groups", ("group", "supergroup")),
    ("Channels", ("channel",)),
    ("Unknown", ("unknown",)),
)

#: Telegram says "muted forever" with a date at the end of 32-bit time.
_FOREVER_YEAR = 2037

_LAST_SEEN_WORDS: dict[str, str] = {
    "online": "online",
    "recently": "recently",
    "within_week": "within a week",
    "within_month": "within a month",
}

_NOTE = "Metadata only: nothing anyone said in these chats is stored or exported."


@dataclass(frozen=True, slots=True)
class ExportContext:
    """Who the file is about and when it was made — the header of every shape."""

    phone: str
    generated_at: datetime
    label: str = ""
    username: str = ""
    telegram_user_id: int | None = None
    scan_id: int | None = None
    scanned_at: datetime | None = None


# ------------------------------------------------------------------ the record


def flatten(row: AccountConversation, *, scanned_at: datetime | None = None) -> dict[str, object]:
    """One conversation as the typed, ordered record every format is built from.

    A flag is ``None`` — *unknown*, not *no* — when the row predates the scan keeping
    details; a rescan fills it in. Dates are aware UTC datetimes; each format decides how
    to write them.
    """
    detail = dict(row.details or {})
    known = bool(detail)
    kind = str(getattr(row.conversation_type, "value", row.conversation_type))
    username = row.username or ""
    peer = row.external_conversation_id

    def flag(key: str) -> bool | None:
        return bool(detail.get(key)) if known else None

    def number(key: str) -> int | None:
        value = detail.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def text(key: str) -> str:
        return str(detail.get(key) or "")

    mute_until = _parse(detail.get("mute_until"))
    muted = (mute_until is not None and mute_until > datetime.now(UTC)) if known else None
    outgoing = detail.get("last_message_outgoing")
    last_by = ("you" if outgoing else "them") if known and isinstance(outgoing, bool) else ""

    if username:
        link = f"https://t.me/{username}"
    elif peer and kind in ("person", "bot"):
        link = f"tg://user?id={peer}"
    else:
        link = ""

    return {
        "type": kind,
        "chat_kind": text("chat_kind"),
        "name": row.title or "",
        "first_name": text("first_name"),
        "last_name": text("last_name"),
        "username": username,
        "link": link,
        "telegram_id": peer,
        "phone": text("phone"),
        "members": row.member_count,
        "last_message_at": row.last_activity_at,
        "last_message_by": last_by,
        "last_message_id": number("last_message_id"),
        "unread": row.unread_count,
        "unread_mentions": number("unread_mentions"),
        "unread_reactions": number("unread_reactions"),
        "last_seen": text("last_seen"),
        "pinned": bool(row.is_pinned),
        "archived": bool(row.is_archived),
        "muted": muted,
        "mute_until": mute_until,
        "has_draft": flag("has_draft"),
        "verified": flag("verified"),
        "premium": flag("is_premium"),
        "scam": flag("scam"),
        "fake": flag("fake"),
        "restricted": flag("restricted"),
        "restriction_reason": text("restriction_reason"),
        "deleted": flag("is_deleted"),
        "support": flag("is_support"),
        "contact": flag("is_contact"),
        "mutual_contact": flag("is_mutual_contact"),
        "has_photo": flag("has_photo"),
        "creator": flag("is_creator"),
        "admin": flag("is_admin"),
        "left": flag("has_left"),
        "joined_at": _parse(detail.get("joined_at")),
        "linked_chat": flag("has_linked_chat"),
        "protected_content": flag("protected_content"),
        "slow_mode": flag("slow_mode"),
        "deactivated": flag("is_deactivated"),
        "scan_id": row.scan_id,
        "scanned_at": scanned_at,
        "row_id": row.id,
    }


def _parse(value: object) -> datetime | None:
    """An ISO-8601 string out of the stored record, as an aware datetime — or nothing."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _ordered(rows: Iterable[AccountConversation]) -> list[AccountConversation]:
    """People, then bots, groups, supergroups, channels — and by name within each."""

    def key(row: AccountConversation) -> tuple[int, str, int]:
        kind = str(getattr(row.conversation_type, "value", row.conversation_type))
        return KIND_ORDER.get(kind, 9), (row.title or row.username or "").casefold(), row.id

    return sorted(rows, key=key)


def _records(
    rows: Iterable[AccountConversation], context: ExportContext
) -> list[dict[str, object]]:
    return [flatten(row, scanned_at=context.scanned_at) for row in _ordered(rows)]


def _counts(records: Sequence[dict[str, object]]) -> dict[str, int]:
    counts = dict.fromkeys(KIND_ORDER, 0)
    for record in records:
        kind = str(record["type"])
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def _human(key: str, value: object) -> object:
    """A record value as a spreadsheet cell: yes/no for a flag, blank for unknown, words for
    presence, and dates kept as dates for the writer to shape."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        if key == "mute_until" and value.year >= _FOREVER_YEAR:
            return "forever"
        return value
    if key == "last_seen" and isinstance(value, str):
        return _LAST_SEEN_WORDS.get(value) or _parse(value) or value
    return value


# ------------------------------------------------------------------ the shapes


def to_csv(rows: Iterable[AccountConversation], context: ExportContext) -> bytes:
    """UTF-8 with a byte-order mark — without it, Excel on Windows reads a Bengali or
    Cyrillic chat name as line noise. Formulas disarmed, like every CSV the app writes."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([label for _key, label in COLUMNS])
    for record in _records(rows, context):
        writer.writerow([_csv_cell(key, record[key]) for key, _label in COLUMNS])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def _csv_cell(key: str, value: object) -> str:
    shaped = _human(key, value)
    if isinstance(shaped, datetime):
        return iso_utc(shaped) or ""
    text = "" if shaped is None else str(shaped)
    # Excel evaluates a leading = + - @ as a formula. A chat named "=HYPERLINK(...)" stays a name.
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def to_json(rows: Iterable[AccountConversation], context: ExportContext) -> bytes:
    """Typed and nested: flags are booleans, unknowns are null, dates are ISO-8601 UTC."""
    records = _records(rows, context)
    payload = {
        "format": "tgsell.conversations/1",
        "generated_at": iso_utc(context.generated_at),
        "account": {
            "phone": context.phone,
            "label": context.label,
            "username": context.username,
            "telegram_user_id": context.telegram_user_id,
        },
        "scan": {"id": context.scan_id, "scanned_at": iso_utc(context.scanned_at)},
        "note": _NOTE,
        "total": len(records),
        "counts": _counts(records),
        "columns": [key for key, _label in COLUMNS],
        "conversations": [
            {key: _json_value(record[key]) for key, _label in COLUMNS} for record in records
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _json_value(value: object) -> object:
    return iso_utc(value) if isinstance(value, datetime) else value


def to_xlsx(rows: Iterable[AccountConversation], context: ExportContext) -> bytes:
    """A workbook: *Summary*, then *All*, then one sheet per kind. Header row frozen and
    filterable, columns sized to their contents, links clickable, dates real dates."""
    from openpyxl import Workbook

    records = _records(rows, context)
    book = Workbook()
    _summary_sheet(book.active, records, context)
    _table_sheet(book.create_sheet("All"), records)
    for title, kinds in SHEETS:
        subset = [record for record in records if record["type"] in kinds]
        if subset or title != "Unknown":
            _table_sheet(book.create_sheet(title), subset)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _table_sheet(sheet, records: Sequence[dict[str, object]]) -> None:
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head = Font(bold=True)
    fill = PatternFill("solid", fgColor="EDEFF3")
    widths = [len(label) for _key, label in COLUMNS]
    for col, (_key, label) in enumerate(COLUMNS, start=1):
        cell = sheet.cell(row=1, column=col, value=label)
        cell.font = head
        cell.fill = fill
        cell.alignment = Alignment(vertical="center")

    for line, record in enumerate(records, start=2):
        for col, (key, _label) in enumerate(COLUMNS, start=1):
            value = _human(key, record[key])
            shown = 0
            if isinstance(value, datetime):
                cell = sheet.cell(
                    row=line, column=col, value=value.astimezone(UTC).replace(tzinfo=None)
                )
                cell.number_format = "yyyy-mm-dd hh:mm"
                shown = 16
            elif isinstance(value, str):
                text = ILLEGAL_CHARACTERS_RE.sub("", value)
                if text:
                    cell = _string_cell(sheet, line, col, text)
                    if key == "link":
                        cell.hyperlink = text
                        cell.style = "Hyperlink"
                    shown = len(text)
            elif value != "":
                sheet.cell(row=line, column=col, value=value)
                shown = len(str(value))
            widths[col - 1] = max(widths[col - 1], shown)

    for col, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(col)].width = min(max(width + 2, 8), 60)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(len(records), 1) + 1}"


def _summary_sheet(sheet, records: Sequence[dict[str, object]], context: ExportContext) -> None:
    from openpyxl.styles import Font

    sheet.title = "Summary"
    counts = _counts(records)
    lines: list[tuple[str, object]] = [
        ("Account", context.label or context.phone),
        ("Phone", f"+{context.phone}"),
        ("Username", f"@{context.username}" if context.username else ""),
        ("Telegram id", context.telegram_user_id),
        ("Conversations", len(records)),
        *[(KIND_LABELS[kind], n) for kind, n in counts.items() if n or kind != "unknown"],
        ("Scan", context.scan_id),
        ("Scanned (UTC)", context.scanned_at),
        ("Generated (UTC)", context.generated_at),
        ("", ""),
        (
            "Sheets",
            "Every conversation on All, and the same rows by kind on the sheets after it.",
        ),
        ("Note", _NOTE),
        (
            "Blank flags",
            "A flag left blank means the scan that found the chat predates the detail "
            "columns — rescan to fill them in.",
        ),
    ]
    bold = Font(bold=True)
    for line, (label, value) in enumerate(lines, start=1):
        if label:
            sheet.cell(row=line, column=1, value=label).font = bold
        if isinstance(value, datetime):
            cell = sheet.cell(row=line, column=2, value=value.astimezone(UTC).replace(tzinfo=None))
            cell.number_format = "yyyy-mm-dd hh:mm"
        elif isinstance(value, str):
            if value:
                _string_cell(sheet, line, 2, value)
        elif value is not None:
            sheet.cell(row=line, column=2, value=value)
    sheet.column_dimensions["A"].width = 18
    sheet.column_dimensions["B"].width = 88


def _string_cell(sheet, row: int, column: int, text: str):
    """A cell that is a string whatever it starts with. openpyxl reads a leading ``=`` as a
    formula; a chat named ``=1+1`` is a name, and Excel must never evaluate it."""
    cell = sheet.cell(row=row, column=column, value=text)
    cell.data_type = "s"
    return cell


# ------------------------------------------------------------------ the front door


def render(
    rows: Iterable[AccountConversation], context: ExportContext, fmt: str
) -> tuple[bytes, str]:
    """The file and its media type, for ``fmt`` in :data:`FORMATS`."""
    if fmt == "xlsx":
        return to_xlsx(rows, context), MEDIA_TYPES[fmt]
    if fmt == "csv":
        return to_csv(rows, context), MEDIA_TYPES[fmt]
    if fmt == "json":
        return to_json(rows, context), MEDIA_TYPES[fmt]
    raise ValueError(f"No such export format: {fmt!r}")


def filename(context: ExportContext, fmt: str) -> str:
    stamp = context.generated_at.astimezone(UTC).strftime("%Y%m%d-%H%M")
    return f"telegram-conversations-{context.phone}-{stamp}.{fmt}"
