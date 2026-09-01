"""A chat's name goes in a header, and a header is latin-1.

The operator opened `@STTAR1_BOT` on 2026-09-01 and asked for its last ninety days. The
server read all 1,673 messages live from Telegram, rendered the file, and then died with
`UnicodeEncodeError` while building the response — because the bot is called `𝗕𝗢𝗧 - 𝗦𝗧𝗔𝗥`
in Mathematical Sans-Serif Bold (U+1D5D5 and friends), the filename carried those characters
verbatim, and Starlette encodes header values as latin-1.

It failed *after* the expensive part, so every retry cost another full read of the chat —
and it presented as nothing at all, because the download is an anchor navigation and a 500
problem+json lands nowhere a person can see it.

40 of the 97 chats on the first connected account have a title outside ASCII. This is the
common case. RFC 6266 answers it with two names — an ASCII one anything can read, and the
real one percent-encoded in `filename*` — which is what `api/downloads.py` now builds.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.server.api.downloads import ascii_name, attachment
from app.server.infra.db import session_scope
from app.server.infra.models import SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import ChatMessage, DialogMeta
from app.server.worker import run_once

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"
BASE = f"/api/v1/sellers/{PHONE}"
BOT = 555

#: The real title of the chat the operator could not download, character for character.
BOLD = "\U0001d5d5\U0001d5e2\U0001d5e7 - \U0001d5e6\U0001d5e7\U0001d5d4\U0001d5e5"  # 𝗕𝗢𝗧 - 𝗦𝗧𝗔𝗥


@pytest.fixture()
def fake_gateway(data_dir):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _connect() -> None:
    with session_scope() as session:
        session.add(
            SellerAccount(phone=PHONE, authorized=True, active=True, label="main", username="op")
        )


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
        ).status_code
        == 200
    )


def _chat_row(client, fake_gateway, title: str) -> dict:
    """Scan one bot chat under ``title`` and return the row the drawer holds."""
    fake_gateway.set_seller(
        PHONE,
        conversations=[
            DialogMeta(peer_id=BOT, is_user=True, is_bot=True, title=title, username="STTAR1_BOT")
        ],
    )
    assert (
        client.post(
            f"{BASE}/conversation-scan", json={"store_details": True}, headers=CSRF
        ).status_code
        == 202
    )
    for _ in range(60):
        run_once()
        if client.get(f"{BASE}/conversation-scan").json()["status"] == "completed":
            break
    return client.get(f"{BASE}/conversations").json()["items"][0]


def _messages(count: int) -> list[ChatMessage]:
    now = datetime.now(UTC)
    return [
        ChatMessage(
            id=10_000 - i,
            at=(now - timedelta(days=i, hours=1)).isoformat(),
            outgoing=i % 2 == 0,
            sender="" if i % 2 == 0 else BOLD,
            text=f"line {i} — \U0001f4b0 اطلاع",  # emoji + Persian
        )
        for i in range(count)
    ]


def test_a_chat_named_in_bold_unicode_still_downloads(client, fake_gateway) -> None:
    """The regression itself: both formats, the title that broke it, a 200 and a real file."""
    _connect()
    _unlock(client)
    row = _chat_row(client, fake_gateway, BOLD)
    fake_gateway.chat(BOT).messages = _messages(120)

    for fmt in ("txt", "json"):
        response = client.get(f"{BASE}/conversations/{row['id']}/export.{fmt}")
        assert response.status_code == 200, f"{fmt}: {response.text}"

        disposition = response.headers["content-disposition"]
        # The header must survive the encoding that raised the original error.
        disposition.encode("latin-1")

        # An ASCII spelling anything can read. The slug replaces the spaces first, then NFKD
        # folds the bold letters back to the ASCII ones they imitate — `BOT_-_STAR`, not mush.
        assert 'filename="chat-BOT_-_STAR-447700900123-90d-' in disposition
        # …and the true name, percent-encoded, for every browser since IE9.
        assert "filename*=UTF-8''" in disposition
        assert "%F0%9D%97%95" in disposition  # 𝗕, the first character of the real title

        assert response.headers["cache-control"] == "no-store"
        assert len(response.content) > 0

    # The body was never the problem and must not become one: it is UTF-8, and the title,
    # the emoji and the Persian all survive into the file.
    body = client.get(f"{BASE}/conversations/{row['id']}/export.txt").content.decode("utf-8")
    assert BOLD in body
    assert "\U0001f4b0" in body and "اطلاع" in body

    payload = client.get(f"{BASE}/conversations/{row['id']}/export.json").json()
    assert payload["conversation"]["title"] == BOLD
    assert payload["total"] == 90  # still the ninety-day window, unchanged by any of this


def test_an_ascii_title_keeps_exactly_the_header_it_had(client, fake_gateway) -> None:
    """The fix must not restyle the names that already worked."""
    _connect()
    _unlock(client)
    row = _chat_row(client, fake_gateway, "TG-Lion")
    fake_gateway.chat(BOT).messages = _messages(10)

    disposition = client.get(f"{BASE}/conversations/{row['id']}/export.txt").headers[
        "content-disposition"
    ]
    assert disposition.startswith('attachment; filename="chat-TG-Lion-447700900123-90d-')
    assert "filename*" not in disposition  # nothing to escape, so nothing appended


def test_a_title_cannot_inject_a_header() -> None:
    """A chat title is attacker-controlled text: anyone may name a Telegram bot.

    A bare carriage return in a header value splits the response, so the ASCII half drops
    control characters rather than escaping them, along with the quote and backslash that
    would end the quoted string early.
    """
    hostile = 'evil"\r\nSet-Cookie: tgsell_session=stolen\r\n\\.txt'
    header = attachment(hostile)

    # The property that matters: one header, on one line. Without this the CR/LF would end
    # the value and everything after it would arrive as headers of its own.
    assert "\r" not in header and "\n" not in header
    header.encode("latin-1")

    # The quoted ASCII half stays a single quoted string — no bare quote or backslash to
    # close it early and let the rest be read as further parameters.
    quoted = header.split('filename="', 1)[1].split('"', 1)[0]
    assert '"' not in quoted and "\\" not in quoted
    # The hostile text survives only as inert filename characters inside those quotes, which
    # is why `Set-Cookie` appearing here is harmless — it is a name, not a header.
    assert quoted == "evilSet-Cookie: tgsell_session=stolen.txt"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (BOLD, "BOT - STAR"),  # compatibility decomposition, not mush
        ("• TG-Liои | API •", "TG-Li | API"),  # Cyrillic о/и dropped
        ("Tech Universe OTP \U0001fa90", "Tech Universe OTP"),  # emoji dropped
        ("اطلاع رسانی", "download"),  # nothing left
        ("plain.txt", "plain.txt"),  # untouched
    ],
)
def test_the_ascii_spelling_of_a_name(raw: str, expected: str) -> None:
    assert ascii_name(raw) == expected
