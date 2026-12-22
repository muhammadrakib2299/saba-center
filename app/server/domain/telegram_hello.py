"""The first question of any Telegram sign-in, as bytes: *are you there?* (``req_pq_multi``).

A data centre answers it to anybody, without an account and without a key, and nothing else
answers it at all. So it is how an exit shows that it carries Telegram: a connection that opens
shows only that something accepted it (``bugs.md``, 2026-11-18 and 2026-12-23).

The gateway asks it through Telethon for one account (``exit_carries_telegram``). The proxy check
runs outside any event loop, over PySocks, and only ``infra/telegram`` may import Telethon, so the
twenty bytes are written out here. A test holds them to Telethon's own.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable
from dataclasses import dataclass
from zlib import crc32

_REQ_PQ_MULTI = 0xBE7E8EF1
_RES_PQ = 0x05162463

#: The longest answer worth reading. ``res_pq`` is about a hundred bytes.
_LONGEST = 4096

_HTTP_STATUS = re.compile(rb"HTTP/\d(?:\.\d)? +(\d{3}[ -~]{0,48})")


@dataclass(frozen=True, slots=True)
class DataCentre:
    """Where an account lives at Telegram: its session file names it."""

    id: int
    address: str
    port: int = 443


#: The one Telethon starts a new sign-in at. For an exit with no account on it yet.
FIRST = DataCentre(2, "149.154.167.51")


class NoAnswer(Exception):
    """What came back was not Telegram's answer. The message says what it was."""


def question(nonce: bytes, *, now: float) -> bytes:
    """``req_pq_multi`` in one packet of the full transport: length, number, message, checksum."""
    body = struct.pack("<I", _REQ_PQ_MULTI) + nonce
    message = struct.pack("<qqi", 0, int(now) << 32, len(body)) + body
    packet = struct.pack("<ii", len(message) + 12, 0) + message
    return packet + struct.pack("<I", crc32(packet))


def hear(receive: Callable[[int], bytes], nonce: bytes) -> None:
    """Read the answer to :func:`question`. Returns when it is Telegram's, else raises
    :class:`NoAnswer`. ``receive(n)`` gives at most ``n`` bytes, and none once the line is closed.

    A transport error code (*too many requests* is one) is Telegram's own word, so it counts: it
    came back through the exit.
    """
    head = _read(receive, 8)
    if head.startswith(b"HTTP"):
        said = _HTTP_STATUS.match(head + receive(64))
        status = f" (HTTP {said[1].decode('ascii').strip()})" if said else ""
        raise NoAnswer(f"a web page{status} came back instead")
    length, number = struct.unpack("<ii", head)
    if length < 0 and number < 0:
        return
    if not 16 <= length <= _LONGEST:
        raise NoAnswer("what came back was not Telegram's")
    rest = _read(receive, length - 8)
    body, checksum = rest[:-4], struct.unpack("<I", rest[-4:])[0]
    if crc32(head + body) != checksum:
        raise NoAnswer("what came back was not Telegram's")
    if len(body) == 4 and struct.unpack("<i", body)[0] < 0:
        return
    if body[20:40] != struct.pack("<I", _RES_PQ) + nonce:
        raise NoAnswer("what came back was not Telegram's answer to the question")


def _read(receive: Callable[[int], bytes], count: int) -> bytes:
    out = b""
    while len(out) < count:
        some = receive(count - len(out))
        if not some:
            raise NoAnswer("it closed the connection")
        out += some
    return out
