"""The proxy check asks a data centre, not Telegram's web page (``bugs.md``, 2026-12-23).

``proxies.probe`` opened a TCP connection to ``api.telegram.org`` through the exit and called that
*reached Telegram*. It is the Bot API's web front: exits pass it and then close every connection to
a data centre, reset it, or answer with a web page of their own. 972 of 973 checks said *ok* on the
owner's PC while 48 dials through the same gateway failed. *Fresh exit* was mended on 2026-11-18
(``exit_carries_telegram``); this is the same question for the health check, the import's review,
the *Test* button and the connect.

The exit here is a real SOCKS5 server on this PC (``tests/an_exit.py``), and nothing leaves it.
"""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from an_exit import AnExit, framed, res_pq

from app.server.domain import telegram_hello
from app.server.domain.credential import data_centre
from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.infra.telegram.gateway import ProxySpec
from app.server.infra.telegram.telethon_gateway import _who_stalled
from app.server.infra.vault import Vault
from app.server.schema import ensure_schema
from app.server.services import proxies


@pytest.fixture(autouse=True)
def _a_database():
    ensure_schema()


def _through(exit_: AnExit, **more) -> proxies.ProxyProbe:
    value = ProxyValue(kind="socks5", host="127.0.0.1", port=exit_.port, username="u", password="p")
    return proxies.probe(value, timeout_s=1.0, **more)


def _a_session(path: Path, dc: int, address: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sessions (dc_id, server_address, port, auth_key, takeout_id)")
    con.execute("INSERT INTO sessions VALUES (?, ?, 443, ?, NULL)", (dc, address, bytes(256)))
    con.commit()
    con.close()


# --------------------------------------------------------------------------- the question


def test_an_exit_telegram_answers_through_is_reachable():
    with AnExit("answers") as exit_:
        result = _through(exit_)

    assert (result.ok, result.code) == (True, "reachable"), result.detail
    assert exit_.asked_for == [("149.154.167.51", 443)], "a data centre, not the web front"
    assert exit_.logins == [("u", "p")]


@pytest.mark.parametrize(
    ("behaves", "words"),
    [
        ("closes", "closed the connection"),
        ("resets", "the connection broke"),
        ("web_page", "web page (HTTP 400 Bad Request)"),
        ("silent", "no answer within 1 s"),
        ("other_words", "not Telegram"),
    ],
)
def test_an_exit_that_only_opens_a_connection_is_not(behaves: str, words: str):
    with AnExit(behaves) as exit_:
        result = _through(exit_)

    assert (result.ok, result.code) == (False, "no_telegram"), result.detail
    assert "data centre 2" in result.detail and words in result.detail
    assert len(exit_.asked_for) == 1, "the exit was reached: the other protocol cannot help"


def test_telegrams_own_refusal_came_through_the_exit():
    """*Too many requests* is Telegram's word, and the exit carried it."""
    with AnExit("says_a_code") as exit_:
        assert _through(exit_).code == "reachable"


async def test_the_question_is_the_librarys_own_byte_for_byte():
    """What a sign-in through Telethon sends first, and how it reads the answer."""
    import asyncio

    from telethon.extensions import BinaryReader
    from telethon.network.connection.tcpfull import FullPacketCodec
    from telethon.tl.functions import ReqPqMultiRequest
    from telethon.tl.types import ResPQ

    nonce = bytes(range(16))
    asked = telegram_hello.question(nonce, now=1_700_000_000.0)
    reader = asyncio.StreamReader()
    reader.feed_data(asked)
    packet = await FullPacketCodec(None).read_packet(reader)

    assert packet[20:] == bytes(ReqPqMultiRequest(int.from_bytes(nonce, "little", signed=True)))
    assert int.from_bytes(packet[8:16], "little") % 4 == 0, "a client's message number"

    theirs = bytes(
        ResPQ(
            nonce=int.from_bytes(nonce, "little", signed=True),
            server_nonce=7,
            pq=b"\x17\xed\x48\x94\x1a\x08\xf9\x81",
            server_public_key_fingerprints=[1],
        )
    )
    plain = bytes(8) + (1).to_bytes(8, "little") + len(theirs).to_bytes(4, "little") + theirs
    stream = [FullPacketCodec(None).encode_packet(plain)]
    telegram_hello.hear(lambda n: _some(stream, n), nonce)
    assert isinstance(BinaryReader(theirs).tgread_object(), ResPQ)


def _some(stream: list[bytes], count: int) -> bytes:
    """At most ``count`` bytes, and never more than five at once: a line gives what it has."""
    count = min(count, 5)
    out, stream[0] = stream[0][:count], stream[0][count:]
    return out


def test_an_answer_to_another_question_is_not_ours():
    asked = telegram_hello.question(bytes(16), now=1.0)
    with pytest.raises(telegram_hello.NoAnswer):
        stream = [res_pq(asked)]
        telegram_hello.hear(lambda n: _some(stream, n), b"\x01" * 16)


def test_an_answer_that_was_changed_on_the_way_is_not_telegrams():
    answer = bytearray(res_pq(telegram_hello.question(bytes(16), now=1.0)))
    answer[-10] ^= 1  # in the list of keys, which nothing else looks at
    stream = [bytes(answer)]
    with pytest.raises(telegram_hello.NoAnswer):
        telegram_hello.hear(lambda n: _some(stream, n), bytes(16))


def test_telegrams_refusal_in_a_whole_packet_came_through_the_exit_too():
    stream = [framed(struct.pack("<i", -429))]
    telegram_hello.hear(lambda n: _some(stream, n), bytes(16))
    assert stream == [b""]


# ------------------------------------------------------------------ whose data centre


def test_the_check_asks_the_data_centre_of_the_account_on_the_exit():
    with AnExit("answers") as exit_, session_scope() as session:
        row = Proxy(kind="socks5", host="127.0.0.1", port=exit_.port, health="unknown")
        session.add(row)
        session.flush()
        session.add(
            Account(
                phone="351910000001",
                vault_path="351910000001",
                availability=Availability.SELLABLE,
                proxy_id=row.id,
            )
        )
        session.flush()
        _a_session(Vault().session_path("351910000001"), 5, "91.108.56.130")

        for check in (
            lambda: [proxies.check_one(session, row)],
            lambda: proxies.check_ids(session, [row.id]),
            lambda: proxies.check_all(session),
        ):
            exit_.asked_for.clear()
            (health,) = check()
            assert health.ok, health.detail
            assert "data centre 5" in health.detail
            assert exit_.asked_for == [("91.108.56.130", 443)]


@pytest.mark.parametrize("session_file", [None, b"not a database"])
def test_an_exit_with_no_readable_account_is_asked_all_the_same(session_file: bytes | None):
    with AnExit("answers") as exit_, session_scope() as session:
        row = Proxy(kind="socks5", host="127.0.0.1", port=exit_.port, health="unknown")
        session.add(row)
        session.flush()
        if session_file is not None:
            session.add(
                Account(
                    phone="351910000001",
                    vault_path="351910000001",
                    availability=Availability.SELLABLE,
                    proxy_id=row.id,
                )
            )
            session.flush()
            path = Vault().session_path("351910000001")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(session_file)

        assert proxies.check_one(session, row).ok
    assert exit_.asked_for == [("149.154.167.51", 443)]


# ----------------------------------------------------------------- what the check then files


def test_three_misses_in_a_row_call_the_exit_dead_and_one_answer_clears_it():
    """One miss is a bad minute of the exit, and most were reached on a later try."""
    with AnExit("closes") as exit_, session_scope() as session:
        row = Proxy(kind="socks5", host="127.0.0.1", port=exit_.port, health="ok")
        session.add(row)
        session.flush()

        seen = []
        for _ in range(3):
            proxies.check_one(session, row)
            seen.append(row.health)
        assert seen == ["degraded", "degraded", "dead"]
        assert row.last_code == "no_telegram"

        exit_.behaves = "answers"
        proxies.check_one(session, row)
        assert (row.health, row.last_code) == ("ok", "reachable")


def test_the_import_s_review_asks_the_data_centre_of_the_account_it_brings(tmp_path: Path):
    import json

    from app.server.services import importing

    _a_session(tmp_path / "351910000001.session", 4, "149.154.167.91")
    with AnExit("closes") as exit_:
        (tmp_path / "351910000001.json").write_text(
            json.dumps(
                {
                    "phone": "351910000001",
                    "app_id": 12345,
                    "app_hash": "0123456789abcdef0123456789abcdef",
                    "proxy": [2, "127.0.0.1", exit_.port, True, "u", "p"],
                }
            )
        )
        (item,) = importing.preview(tmp_path).items

    assert exit_.asked_for == [("149.154.167.91", 443)]
    assert item.proxy_code == "no_telegram", item.proxy_detail
    assert "data centre 4" in item.proxy_detail


@pytest.mark.parametrize("address", ["", "2001:67c:4e8:f002::a"])
def test_an_address_the_library_replaces_is_not_asked(address: str, tmp_path: Path):
    """Telethon dials its first data centre over IPv4 for a file that names none, or an IPv6 one."""
    _a_session(tmp_path / "a.session", 2, address)

    assert data_centre(tmp_path / "a.session") is None


# ---------------------------------------------------------- a dial that never finished


@pytest.mark.parametrize(
    ("behaves", "says"),
    [
        ("answers", "the exit is fine"),
        ("closes", "opens a connection, and Telegram did not answer through it"),
    ],
)
async def test_a_stalled_dial_is_explained_by_the_accounts_own_data_centre(
    behaves: str, says: str, tmp_path: Path
):
    _a_session(tmp_path / "a.session", 5, "91.108.56.130")
    with AnExit(behaves) as exit_:
        credential = _dialled_through(exit_, tmp_path / "a.session")
        said = await _who_stalled(credential, 45)

    assert exit_.asked_for == [("91.108.56.130", 443)]
    assert says in said, said


async def test_asking_a_silent_exit_does_not_hold_up_everything_else(tmp_path: Path, monkeypatch):
    import asyncio

    monkeypatch.setitem(proxies.probe.__kwdefaults__, "timeout_s", 0.6)
    beats = 0

    async def beat() -> None:
        nonlocal beats
        while True:
            await asyncio.sleep(0.02)
            beats += 1

    with AnExit("silent") as exit_:
        beating = asyncio.create_task(beat())
        await _who_stalled(_dialled_through(exit_, tmp_path / "none.session"), 45)
        beating.cancel()

    assert beats > 3, "the loop stood still while the exit kept quiet"


def _dialled_through(exit_: AnExit, session_path: Path) -> SimpleNamespace:
    spec = ProxySpec("socks5", "127.0.0.1", exit_.port, username="u", password="p")
    return SimpleNamespace(phone="351910000001", session_path=session_path, proxy=spec)
