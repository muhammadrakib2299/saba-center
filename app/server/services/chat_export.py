"""One chat's history as a file — read live from Telegram, built here, kept nowhere.

The drawer's download used to save what was on screen: one page of fifty, or however many
the reader had scrolled up through. The operator wants the record of a buyer conversation —
three months of it at least — and paging a busy bot chat by hand is not how anyone gets
that. So the server reads it: newest first, back to the day the request names, bounded by a
message cap so a request always ends, and streams a file the browser saves.

This is the one other place message content crosses the API (the drawer's page read is the
first), and it crosses the same way: ``Cache-Control: no-store``, nothing written to a table,
an audit row that says a read happened and how many lines — never what they said.

Two shapes:

* **.txt** — what the drawer shows, as text: a header, a line per day, ``[HH:MM] Who: text``,
  attachments named by kind, system lines marked. Times are UTC and the header says so.
* **.json** — every field of every message as the port hands it over, with the window and
  whether the cap cut it short.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from ..infra.telegram.gateway import ChatMessage, iso_utc

FORMATS: tuple[str, ...] = ("txt", "json")

MEDIA_TYPES: dict[str, str] = {
    "txt": "text/plain; charset=utf-8",
    "json": "application/json; charset=utf-8",
}

#: How many messages one port read asks for. Telegram's own page is a hundred.
PAGE = 100

MEDIA_LABELS: dict[str, str] = {
    "photo": "Photo",
    "video": "Video",
    "video_note": "Video message",
    "voice": "Voice message",
    "audio": "Audio",
    "sticker": "Sticker",
    "file": "File",
    "contact": "Contact",
    "location": "Location",
    "poll": "Poll",
    "other": "Attachment",
}

_NOTE = "Read live from Telegram and built for this download; nothing is stored."


@dataclass(frozen=True, slots=True)
class ChatExport:
    """What one export read: the chat, the window, and the messages — oldest first."""

    conversation_id: int
    title: str
    username: str
    kind: str
    account_phone: str
    account_label: str
    days: int
    since: datetime
    until: datetime
    messages: list[ChatMessage] = field(default_factory=list)
    truncated: bool = False
    """The read stopped before the window was covered — the cap, or Telegram."""
    note: str = ""
    """Why it stopped, in one sentence for the foot of the file. Empty when it did not."""

    @property
    def display_title(self) -> str:
        return self.title or (f"@{self.username}" if self.username else "Chat")


def message_stamp(message: ChatMessage) -> datetime | None:
    """When a message was sent, as an aware datetime — or ``None`` when the port gave no
    usable date (the fake stamps nothing by default; Telegram always stamps)."""
    if not message.at:
        return None
    try:
        stamp = datetime.fromisoformat(message.at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


# ------------------------------------------------------------------ the shapes


def to_text(export: ChatExport) -> bytes:
    """The chat as the drawer shows it, in text — and as the drawer's own download wrote it,
    so a file from either reads the same."""
    title = export.display_title
    head = [
        title,
        f"@{export.username}" if export.username else "",
        f"type: {export.kind}",
        f"read through +{export.account_phone}"
        + (f" ({export.account_label})" if export.account_label else ""),
        f"last {export.days} days · {_day(export.since)} → {_day(export.until)} · times in UTC",
        f"{len(export.messages)} messages · read live from Telegram, nothing stored",
        "=" * 48,
        "",
    ]
    lines: list[str] = [line for line in head if line != "" or line is head[-1]]

    last_day = ""
    for message in export.messages:
        day = _day(message_stamp(message))
        if day != last_day:
            lines.extend(["", f"— {day} —", ""])
            last_day = day
        if message.service:
            lines.append(f"   * {message.text or 'system message'}")
            continue
        who = "You" if message.outgoing else (message.sender or title)
        media = ""
        if message.media:
            label = message.media_label or MEDIA_LABELS.get(message.media, "Attachment")
            media = f"[{message.media}: {label}] " if message.media_label else f"[{label}] "
        lines.append(f"[{_clock(message_stamp(message))}] {who}: {media}{message.text}".rstrip())

    if export.truncated:
        lines.extend(["", "…", f"[stopped early: {export.note}]"])
    return ("\n".join(lines) + "\n").encode("utf-8")


def to_json(export: ChatExport) -> bytes:
    payload = {
        "format": "tgsell.chat/1",
        "generated_at": iso_utc(export.until),
        "account": {"phone": export.account_phone, "label": export.account_label},
        "conversation": {
            "id": export.conversation_id,
            "title": export.title,
            "username": export.username,
            "type": export.kind,
        },
        "window": {
            "days": export.days,
            "since": iso_utc(export.since),
            "until": iso_utc(export.until),
        },
        "truncated": export.truncated,
        "note": export.note or _NOTE,
        "total": len(export.messages),
        "messages": [asdict(message) for message in export.messages],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def render(export: ChatExport, fmt: str) -> tuple[bytes, str]:
    if fmt == "txt":
        return to_text(export), MEDIA_TYPES[fmt]
    if fmt == "json":
        return to_json(export), MEDIA_TYPES[fmt]
    raise ValueError(f"No such chat export format: {fmt!r}")


def filename(export: ChatExport, fmt: str) -> str:
    slug = re.sub(r"[^\w.-]+", "_", export.display_title, flags=re.UNICODE).strip("_")[:40]
    stamp = export.until.astimezone(UTC).strftime("%Y%m%d-%H%M")
    return f"chat-{slug or 'chat'}-{export.account_phone}-{export.days}d-{stamp}.{fmt}"


# ------------------------------------------------------------------ time, in words


def _day(stamp: datetime | None) -> str:
    return stamp.astimezone(UTC).strftime("%Y-%m-%d") if stamp is not None else "undated"


def _clock(stamp: datetime | None) -> str:
    return stamp.astimezone(UTC).strftime("%H:%M") if stamp is not None else "--:--"
