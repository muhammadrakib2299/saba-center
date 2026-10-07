"""The live stream ends with the session that opened it (bugs.md §6, **D80**).

`GET /events` was authorised once, when it connected, and then ran until the client hung up. A
sign-out elsewhere, an idle expiry, a deactivation, a revoked key or a locked screen did not end
a stream already open. The browser closes its own when it notices; a program holding a stream on
a key or cookie that has since been revoked never had to.

The stream now asks again on every poll, by the rules the request that opened it was judged by —
and the asking only reads: it must not keep an idle session alive, nor count as a use of a key.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.server.api.deps import SESSION_COOKIE, still_signed_in
from app.server.infra.db import session_scope
from app.server.infra.models import ApiKey
from app.server.services import api_keys, auth, live
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
PASSWORD = "Keeper-Pass-2026-x1"
PIN = "48170"


def _request(*, cookie: str | None = None, key: str | None = None) -> SimpleNamespace:
    """The two things the check reads off a request: its cookie and its headers."""
    headers = {"host": "127.0.0.1:8765"}
    if key:
        headers["authorization"] = f"Bearer {key}"
    return SimpleNamespace(cookies={SESSION_COOKIE: cookie} if cookie else {}, headers=headers)


async def _frames(still_allowed, *, polls_before_change: int, change) -> list[bytes]:
    """Run the stream to its end, changing the answer after a few polls."""
    seen = {"polls": 0}

    async def never_gone() -> bool:
        seen["polls"] += 1
        if seen["polls"] == polls_before_change:
            change()
        return False

    return await asyncio.wait_for(
        _collect(live.stream(never_gone, still_allowed=still_allowed)), timeout=10
    )


async def _collect(frames) -> list[bytes]:
    return [frame async for frame in frames]


async def _never_disconnected() -> bool:
    return False


@pytest.fixture()
def quick(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(live, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(live, "PING_SECONDS", 0.02)


async def test_the_stream_ends_when_its_caller_may_no_longer_have_it(data_dir, quick) -> None:
    """Ending at all is the assertion: before the fix this stream ran until the ten-second
    `wait_for` gave up on it."""
    allowed = {"now": True}

    frames = await _frames(
        lambda: allowed["now"], polls_before_change=3, change=lambda: allowed.update(now=False)
    )

    assert frames[0].startswith(b"event: hello")


async def test_a_question_that_cannot_be_answered_ends_the_stream(data_dir, quick) -> None:
    """Fail closed. The browser reconnects through the front door, which asks properly."""

    def broken() -> bool:
        raise RuntimeError("database is locked")

    frames = await asyncio.wait_for(
        _collect(live.stream(_never_disconnected, still_allowed=broken)), timeout=10
    )
    assert len(frames) == 1, "only the hello — nothing after a check that could not be made"


def test_a_signed_out_session_may_no_longer_stream(data_dir) -> None:
    token = auth.issue_token_for_tests()
    allowed = still_signed_in(_request(cookie=token))
    assert allowed()

    with session_scope() as session:
        auth.logout(session, token)

    assert not allowed()


def test_asking_does_not_keep_an_idle_session_alive(data_dir) -> None:
    """An open tab is not activity: the stream asks every two seconds, and an expiry that slid
    on each ask would never arrive."""
    token = auth.issue_token_for_tests()
    expires = auth._tokens[token].expires_at

    for _ in range(3):
        assert still_signed_in(_request(cookie=token))()

    assert auth._tokens[token].expires_at == expires


def test_a_locked_screen_may_no_longer_stream(client: TestClient) -> None:
    """The curtain covers the whole API (D80) — a stream opened before it was drawn included."""
    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert unlocked.status_code == 200, unlocked.text
    owner = {
        "username": "Rakib",
        "email": "rakib@example.com",
        "phone": "+44 7911 123456",
        "password": PASSWORD,
        "full_name": "Md Rakib",
    }
    claimed = client.post("/api/v1/auth/claim", json=owner, headers=CSRF)
    assert claimed.status_code == 200, claimed.text
    pin = client.put(
        "/api/v1/auth/screen/pin", json={"password": PASSWORD, "pin": PIN}, headers=CSRF
    )
    assert pin.status_code == 200, pin.text

    allowed = still_signed_in(_request(cookie=client.cookies[SESSION_COOKIE]))
    assert allowed()

    assert client.post("/api/v1/auth/screen/lock", headers=CSRF).status_code == 200
    assert not allowed()


def test_a_revoked_key_may_no_longer_stream_and_asking_is_not_a_use(data_dir) -> None:
    with session_scope() as session:
        minted = api_keys.mint(session, name="price board")
        key_id, token = minted.row.id, minted.token

    allowed = still_signed_in(_request(key=token))
    assert allowed()
    assert allowed()

    with session_scope() as session:
        row = session.get(ApiKey, key_id)
        assert (row.calls or 0, row.last_used_at) == (0, None), (
            "the stream's asking was counted as a use of the key"
        )
        api_keys.revoke(session, key_id)

    assert not allowed()


def test_the_events_route_hands_the_stream_its_question(client: TestClient, monkeypatch) -> None:
    """The wiring: `/events` gives the stream a check built from its own request."""
    handed: dict = {}

    async def stream(is_disconnected, still_allowed=None):
        handed["still_allowed"] = still_allowed
        yield b"event: hello\ndata: {}\n\n"

    monkeypatch.setattr(live, "stream", stream)
    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert unlocked.status_code == 200, unlocked.text

    assert client.get("/api/v1/events").status_code == 200
    assert handed["still_allowed"] is not None and handed["still_allowed"]()
