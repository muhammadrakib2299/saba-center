# ruff: noqa: F811 — see the import of `env` below
"""A verification dials once and reads the answer. It does not let the library redial.

Found on the operator's own PC on 2026-11-17, in the first real import there — and it is review
**T5** (`docs/REVIEW-2026-11-11.md`) answered the way the review said to answer it: by counting.

**What was counted.** 204 accounts, three imports, twenty-eight minutes, and 1,169
``telegram.reconnecting`` lines. They did not fall across the stock. They fell in the minutes
when four accounts that could not finish their connect were being dialled, and nowhere else:
the import that held no such account logged one. Beside them, in the library's own words,
*"Server closed the connection: 0 bytes read on a total of 8 expected bytes"* 816 times, and
*"199 bytes read on a total of 1347703872 expected bytes"* 314 times. That second figure is
not a length. It is the four letters ``HTTP`` read as one, less the eight bytes of header
already taken off: the far end was answering in HTTP inside what should have been the tunnel
to Telegram.

**Why.** Telethon redials by itself when a connection drops, and a redial that *connects* is
not counted and not paused for (``MTProtoSender._reconnect``, 1.45.0). An exit that accepts
the connection and closes it again is therefore dialled as fast as the network answers — about
three times a second — until the caller gives up. The caller was the verification's own
forty-five seconds, twice: some two hundred and sixty connections under one account's key, to
learn what the first one had already said.

**So** a verification asks for a connection that is not redialled. A drop ends the attempt at
once — *unreachable*, never *dead*, because nothing about the account was learned — in words
that say what the far end did. The verification's own second attempt is the only retry there
is. Every other dial keeps the library's redial exactly as it was: a sale waiting on a login
code is not where to find out what a changed default costs.

No network. The adapter is the real one over a client that records how it was built; the
library's sender is the real one over a line to nowhere; Telegram is the in-memory one.
"""

from __future__ import annotations

import asyncio
import collections
import inspect
import logging
import os
import re
import types
from pathlib import Path

import pytest

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    PHONE,
    _rows_without_an_offer,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.states import Availability, Liveness
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram import telethon_gateway as adapter
from app.server.infra.telegram.gateway import (
    AccountCredential,
    CallTimedOut,
    ProxySpec,
    TelegramError,
)
from app.server.infra.telegram.telethon_gateway import TelethonGateway
from app.server.services import verification

EXIT = ProxySpec(
    kind="socks5",
    host="gate.example",
    port=1000,
    username="exit-user-7c41",
    password="exit-secret-7c41",
)

#: What the library reported 816 times on 2026-11-17: nothing came back, and the line closed.
CLOSED_AT_ONCE = asyncio.IncompleteReadError(b"", 8)

#: And 314 times: a web server's answer where a packet should have been. The transport had
#: taken the first eight bytes — ``HTTP/1.1`` — for a length and a sequence number, and was
#: left waiting for a body of ``HTTP``-as-a-number bytes, less those eight.
HTTP_AS_A_LENGTH = int.from_bytes(b"HTTP", "little")
THE_FIGURE_IN_THE_LOG = 1347703872


def _answered_in_http(status_line: bytes = b" 502 Bad Gateway") -> asyncio.IncompleteReadError:
    rest = status_line + b"\r\nContent-Type: text/html\r\nContent-Length: 0\r\n\r\n"
    return asyncio.IncompleteReadError(rest, THE_FIGURE_IN_THE_LOG)


def _credential(tmp_path: Path) -> AccountCredential:
    return AccountCredential(
        phone=PHONE,
        session_path=tmp_path / "account.session",
        api_id=12345,
        api_hash="test_api_hash_abc",
        proxy=EXIT,
    )


def _a_client_class(*, connect_raises: BaseException | None = None):
    """A stand-in for ``telethon.TelegramClient`` that writes down how it was built."""

    class _Client:
        built: list[dict] = []
        closed = 0

        def __init__(self, *args, **kwargs) -> None:
            type(self).built.append(kwargs)

        async def connect(self) -> None:
            if connect_raises is not None:
                raise connect_raises

        async def disconnect(self) -> None:
            type(self).closed += 1

    return _Client


# ------------------------------------------------------------------ the figure in the log


def test_the_length_in_the_log_is_the_word_http():
    """Where 1347703872 comes from, so the next reader does not have to work it out again."""
    assert HTTP_AS_A_LENGTH - 8 == THE_FIGURE_IN_THE_LOG


# ------------------------------------------------------------------ the adapter


async def test_a_dial_that_asks_for_no_redial_is_built_without_one(tmp_path, monkeypatch):
    import telethon

    client = _a_client_class()
    monkeypatch.setattr(telethon, "TelegramClient", client)

    await TelethonGateway().account_session(_credential(tmp_path), redial=False)

    assert len(client.built) == 1
    assert client.built[0].get("auto_reconnect") is False


async def test_every_other_dial_keeps_the_librarys_redial(tmp_path, monkeypatch):
    """A guard on the fix: it is the verification's, and only the verification's."""
    import telethon

    client = _a_client_class()
    monkeypatch.setattr(telethon, "TelegramClient", client)

    await TelethonGateway().account_session(_credential(tmp_path))

    assert client.built[0].get("auto_reconnect", True) is True


def test_the_library_still_redials_unless_it_is_told_not_to():
    """The default the other dials stand on, read from the library that is installed."""
    import telethon

    built_with = inspect.signature(telethon.TelegramClient.__init__).parameters
    assert built_with["auto_reconnect"].default is True


# ------------------------------------------------------------------ the library itself


class _ALineToNowhere:
    """The library's connection, counting what is asked of it and carrying nothing."""

    def __init__(self) -> None:
        self.connects = 0
        self._connected = True

    async def connect(self, timeout=None) -> None:
        self.connects += 1
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def recv(self):
        await asyncio.Event().wait()

    async def send(self, data) -> None:  # pragma: no cover - nothing is sent in these tests
        return None

    def __str__(self) -> str:
        return "a line to nowhere"


def _a_sender(*, redial: bool):
    """Telethon's own sender, as a client builds it, over a line that counts its dials."""
    from telethon.crypto import AuthKey
    from telethon.network.mtprotosender import MTProtoSender

    quiet = logging.getLogger("a-test-of-the-library")
    quiet.setLevel(logging.CRITICAL)
    sender = MTProtoSender(
        AuthKey(os.urandom(256)),
        loggers=collections.defaultdict(lambda: quiet),
        retries=5,
        delay=0,
        auto_reconnect=redial,
    )
    line = _ALineToNowhere()
    sender._connection = line
    sender._user_connected = True
    return sender, line


async def test_told_not_to_redial_the_library_dials_nothing_more_and_says_why_at_once():
    """**The fact the fix stands on, asked of the library that is installed.**

    If an upgrade changes what a sender does with a dropped connection when its redial is off
    — dials anyway, or leaves the waiting call waiting — this fails, and the decision above is
    read again before the pin is moved.
    """
    sender, line = _a_sender(redial=False)
    waiting = asyncio.get_running_loop().create_future()
    sender._pending_state[1] = types.SimpleNamespace(future=waiting)

    await sender._reconnect(CLOSED_AT_ONCE)

    assert line.connects == 0, "the library redialled a connection it was told not to"
    assert not sender.is_connected()
    with pytest.raises(asyncio.IncompleteReadError):
        await asyncio.wait_for(waiting, timeout=1)


async def test_left_to_itself_the_library_does_redial():
    """A guard on the test above: the line it counts on is the line the library dials."""
    sender, line = _a_sender(redial=True)

    await sender._reconnect(CLOSED_AT_ONCE)
    try:
        assert line.connects == 1
        assert sender.is_connected()
    finally:
        await sender.disconnect()


# ------------------------------------------------------------------ what the row says


def test_a_line_closed_as_soon_as_it_opened_is_said_in_those_words():
    said = adapter._why_it_dropped(CLOSED_AT_ONCE, EXIT)

    assert "closed as soon as it opened" in said
    assert "gate.example:1000" in said
    assert "bytes" not in said, "the library's sentence is not the operator's"
    assert EXIT.password not in said and EXIT.username not in said, "the exit's own credential"


def test_an_exit_that_answers_in_http_is_said_to_have_answered_with_a_web_page():
    said = adapter._why_it_dropped(_answered_in_http(), EXIT)

    assert "web page" in said
    assert "HTTP 502 Bad Gateway" in said, "the provider's own reason is the useful part"
    assert "gate.example:1000" in said
    assert str(THE_FIGURE_IN_THE_LOG) not in said


def test_only_the_first_line_of_the_exits_answer_is_repeated():
    """The answer is the provider's, and its headers are not for a row: a realm, a session
    name, whatever it chose to send back."""
    reply = asyncio.IncompleteReadError(
        b" 407 Proxy Authentication Required\r\n"
        b'Proxy-Authenticate: Basic realm="account-9d2f"\r\n\r\n',
        THE_FIGURE_IN_THE_LOG,
    )

    said = adapter._why_it_dropped(reply, EXIT)

    assert "HTTP 407 Proxy Authentication Required" in said
    assert "realm" not in said and "9d2f" not in said


def test_an_answer_with_no_readable_first_line_is_still_a_web_page():
    said = adapter._why_it_dropped(
        asyncio.IncompleteReadError(b"\x00\xff\x10", THE_FIGURE_IN_THE_LOG), EXIT
    )

    assert "web page" in said and "HTTP" not in said.replace("web page", "")


async def test_a_dropped_connect_is_a_sentence_and_the_client_is_closed(tmp_path, monkeypatch):
    import telethon

    client = _a_client_class(connect_raises=_answered_in_http())
    monkeypatch.setattr(telethon, "TelegramClient", client)

    with pytest.raises(TelegramError) as dropped:
        await TelethonGateway().account_session(_credential(tmp_path), redial=False)

    assert "web page" in str(dropped.value)
    assert PHONE in str(dropped.value)
    assert client.closed == 1, "the half-open client was left open behind the error"


def test_a_drop_in_the_middle_of_a_question_is_unreachable_and_never_a_verdict():
    """With the redial off, the same drop can meet *who am I?* instead of the connect."""
    for drop in (CLOSED_AT_ONCE, _answered_in_http()):
        answer = adapter.verdict_for_refusal(drop)
        assert answer.outcome is VerifyOutcome.UNREACHABLE
        assert "bytes" not in answer.detail


async def test_who_am_i_reads_a_drop_as_an_answer_it_can_file():
    async def ask(_request):
        raise CLOSED_AT_ONCE

    answer = await adapter._ask_who_i_am(ask)

    assert answer.outcome is VerifyOutcome.UNREACHABLE
    assert "closed as soon as it opened" in answer.detail


# ------------------------------------------------------------------ a call cancelled under us


async def test_a_call_the_library_cancelled_is_a_connection_that_ended():
    """With the redial off, the library gives a connection up without an error of its own
    when the second keep-alive goes unanswered, and *cancels* whatever was still waiting. A
    ``CancelledError`` is not an ``Exception``: it would pass every ``except Exception``
    between the call and the worker, and the task would stay leased for good."""
    call = asyncio.get_running_loop().create_future()
    asyncio.get_running_loop().call_soon(call.cancel)

    with pytest.raises(TelegramError) as ended:
        await adapter._within(call, PHONE, "who it is", seconds=5)

    assert not isinstance(ended.value, asyncio.CancelledError)
    assert "ended" in str(ended.value) and "who it is" in str(ended.value)


async def test_a_task_that_is_itself_cancelled_is_still_cancelled():
    """A guard: stopping the worker, or a ceiling, must go on stopping the call."""
    started = asyncio.Event()

    async def call() -> None:
        started.set()
        await asyncio.Event().wait()

    task = asyncio.ensure_future(adapter._within(call(), PHONE, "who it is", seconds=5))
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()


async def test_silence_is_still_a_call_that_timed_out():
    """And a guard on the deadline itself, which the same lines stand beside."""
    with pytest.raises(CallTimedOut):
        await adapter._within(asyncio.Event().wait(), PHONE, "who it is", seconds=0.05)


# ------------------------------------------------------------------ the verification


def _account(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        session.expunge(account)
        return account


async def test_a_verification_asks_for_a_connection_that_is_not_redialled(env):
    _seed(env, after_the_code=[])

    await verification.verify_account(PHONE, owner="worker-test")

    assert env["gw"].opened_with_redial == [(PHONE, False)]


async def test_the_door_itself_still_opens_with_the_redial(env):
    """What every other caller gets by saying nothing: a run, the login-code reader, the
    sign-out a sale is owed, the sign-out of other devices, a clear, the reset, a chat scan."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        credential = verification.build_credential(session, account)

    client = await verification.open_account(credential, actor="worker-test")
    await client.close()

    assert env["gw"].opened_with_redial == [(PHONE, True)]


def test_only_the_verification_asks_for_it():
    """Held the way the one door is held (`test_a_flood_wait_is_written_on_the_account.py`):
    a second caller that turns the redial off is a decision, and is made here first."""
    services = Path(verification.__file__).parent
    asks = {
        path.name: len(re.findall(r"redial\s*=\s*False", path.read_text(encoding="utf-8")))
        for path in sorted(services.glob("*.py"))
    }

    assert {name: count for name, count in asks.items() if count} == {"verification.py": 1}


async def test_a_dropped_connect_costs_two_dials_and_files_nothing_about_the_account(env):
    """The whole point, end to end: what was some two hundred and sixty connections is the
    attempt and its one retry, and the account is exactly where it was."""
    _seed(env, after_the_code=[])
    sentence = f"{PHONE}: {adapter._why_it_dropped(_answered_in_http(), EXIT)}"
    env["gw"].accounts[PHONE].connect_error = TelegramError(sentence)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == VerifyOutcome.UNREACHABLE.value
    assert "web page" in report.detail
    assert env["gw"].opened_with_redial == [(PHONE, False)] * (1 + verification.UNREACHABLE_RETRIES)
    account = _account(env)
    assert account.liveness is Liveness.ALIVE, "a drop was read as a verdict"
    assert account.availability is Availability.SELLABLE
    assert account.verify_result == VerifyOutcome.UNREACHABLE.value
    assert account.lease_owner is None
