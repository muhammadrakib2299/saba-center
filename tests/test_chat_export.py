"""The drawer's download reads one chat's last ninety days live, and keeps none of it.

The icon used to save the page on screen. The operator asked (2026-08-31) for at least three
months of a buyer conversation in the file — so the server pages the chat back to the window
and streams it, through the same no-store door the drawer's page read already uses.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server import config
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import ChatMessage, DialogMeta
from app.server.worker import run_once

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"
BASE = f"/api/v1/sellers/{PHONE}"
BOT = 555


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
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
    )
    assert response.status_code == 200


def _chat_row(client, fake_gateway) -> dict:
    """Scan one bot chat into the table and return its row — the id the drawer holds."""
    fake_gateway.set_seller(
        PHONE,
        conversations=[
            DialogMeta(
                peer_id=BOT, is_user=True, is_bot=True, title="TG-Lion", username="TGLionAPI_bot"
            )
        ],
    )
    accepted = client.post(f"{BASE}/conversation-scan", json={"store_details": True}, headers=CSRF)
    assert accepted.status_code == 202, accepted.text
    for _ in range(60):
        run_once()
        if client.get(f"{BASE}/conversation-scan").json()["status"] == "completed":
            break
    return client.get(f"{BASE}/conversations").json()["items"][0]


def _one_a_day(now: datetime, count: int) -> list[ChatMessage]:
    """``count`` messages, one a day back from ``now``, newest id highest. Ours and theirs
    alternate, so both sides of the layout are exercised."""
    return [
        ChatMessage(
            id=10_000 - i,
            at=(now - timedelta(days=i, hours=1)).isoformat(),
            outgoing=i % 2 == 0,
            sender="" if i % 2 == 0 else "TG-Lion",
            text=f"line {i}",
        )
        for i in range(count)
    ]


def test_the_download_reads_ninety_days_and_keeps_nothing(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    row = _chat_row(client, fake_gateway)
    now = datetime.now(UTC)
    fake_gateway.chat(BOT).messages = _one_a_day(now, 200)

    text = client.get(f"{BASE}/conversations/{row['id']}/export.txt")
    assert text.status_code == 200, text.text
    assert text.headers["cache-control"] == "no-store"
    assert text.headers["content-disposition"].startswith(
        'attachment; filename="chat-TG-Lion-447700900123-90d-'
    )
    body = text.content.decode("utf-8")
    assert body.startswith(
        "TG-Lion\n@TGLionAPI_bot\ntype: bot\nread through +447700900123 (main)\n"
    )
    assert "last 90 days" in body
    assert "90 messages · read live from Telegram, nothing stored" in body
    assert "line 0" in body and "line 89" in body
    assert "line 90" not in body  # a day outside the window
    assert body.index("line 89") < body.index("line 0")  # oldest first, like a chat is read
    assert "] You: line 0" in body
    assert "] TG-Lion: line 1" in body
    assert "stopped early" not in body

    payload = client.get(f"{BASE}/conversations/{row['id']}/export.json").json()
    assert payload["total"] == 90
    assert payload["window"]["days"] == 90
    assert payload["truncated"] is False
    assert payload["messages"][0]["text"] == "line 89"
    assert payload["messages"][-1]["text"] == "line 0"
    assert payload["messages"][-1]["outgoing"] is True
    assert payload["conversation"] == {
        "id": row["id"],
        "title": "TG-Lion",
        "username": "TGLionAPI_bot",
        "type": "bot",
    }

    # The window is the request's to choose: a year reaches everything, a week a week.
    year = client.get(f"{BASE}/conversations/{row['id']}/export.json", params={"days": 365})
    assert year.json()["total"] == 200
    week = client.get(f"{BASE}/conversations/{row['id']}/export.json", params={"days": 7})
    assert week.json()["total"] == 7

    # Paged through the port a hundred at a time — a handful of reads, not one per line.
    reads = [call for call in fake_gateway.calls if call[0] == "read"]
    assert 4 <= len(reads) <= 12

    # Nothing kept; the audit row says a read happened and how many — never what was said.
    with session_scope() as session:
        events = list(
            session.scalars(
                select(AuditEvent).where(AuditEvent.action == "seller.conversation_exported")
            )
        )
        assert len(events) == 4
        assert events[0].after["messages"] == 90
        assert events[0].after["format"] == "txt"
        assert "line 0" not in json.dumps([event.after for event in events])


def test_the_cap_ends_the_read_and_the_file_says_so(client, fake_gateway, monkeypatch) -> None:
    _connect()
    _unlock(client)
    row = _chat_row(client, fake_gateway)
    fake_gateway.chat(BOT).messages = _one_a_day(datetime.now(UTC), 200)
    monkeypatch.setenv("TGSELL_CHAT_EXPORT_MAX_MESSAGES", "100")
    config.reset_settings_cache()

    payload = client.get(f"{BASE}/conversations/{row['id']}/export.json", params={"days": 365})
    body = payload.json()
    assert body["total"] == 100
    assert body["truncated"] is True
    assert "cap" in body["note"]
    text = client.get(
        f"{BASE}/conversations/{row['id']}/export.txt", params={"days": 365}
    ).content.decode("utf-8")
    assert text.rstrip().endswith("]")
    assert "[stopped early: the 100-message cap" in text


def test_a_chat_that_is_not_this_accounts_is_not_read(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    _chat_row(client, fake_gateway)
    assert client.get(f"{BASE}/conversations/99999/export.txt").status_code == 404
    assert client.get("/api/v1/sellers/447700900999/conversations/1/export.txt").status_code == 404
    assert not any(call[0] == "read" for call in fake_gateway.calls)
