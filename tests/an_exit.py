"""A SOCKS5 exit on this PC with a Telegram data centre behind it, for the proxy check's tests.

``AnExit`` speaks the real protocol on a loopback socket and never connects anywhere: it accepts
the login, says *connected*, writes down where it was asked to go, and then behaves as told. A test
of the check can so use the app's own dial, PySocks and all, and reach no host.
"""

from __future__ import annotations

import contextlib
import os
import socket
import struct
import threading
from zlib import crc32

REQ_PQ_MULTI, RES_PQ = 0xBE7E8EF1, 0x05162463


def framed(payload: bytes) -> bytes:
    """One packet of Telegram's full transport: length, number, payload, checksum."""
    head = struct.pack("<ii", len(payload) + 12, 0) + payload
    return head + struct.pack("<I", crc32(head))


def res_pq(asked: bytes) -> bytes:
    """A data centre's answer to ``req_pq_multi``, for the number the question carried."""
    assert struct.unpack("<i", asked[:4])[0] == len(asked), "not one whole packet"
    assert struct.unpack("<I", asked[-4:])[0] == crc32(asked[:-4]), "a bad checksum"
    key, _message, length = struct.unpack("<qqi", asked[8:28])
    body = asked[28:-4]
    assert key == 0 and length == len(body) == 20, "not a plain message"
    assert struct.unpack("<I", body[:4])[0] == REQ_PQ_MULTI
    answer = (
        struct.pack("<I", RES_PQ) + body[4:] + b"\x07" * 16 + b"\x08\x17\xed\x48\x94" + bytes(18)
    )
    return framed(struct.pack("<qqi", 0, 1, len(answer)) + answer)


class AnExit:
    """``behaves``: ``answers`` · ``closes`` · ``web_page`` · ``silent`` · ``resets`` ·
    ``says_a_code`` (Telegram's own transport error) · ``other_words`` (not Telegram)."""

    def __init__(self, behaves: str = "answers") -> None:
        self.behaves = behaves
        self.asked_for: list[tuple[str, int]] = []
        self.logins: list[tuple[str, str]] = []
        self._stop = threading.Event()
        self._held: list[socket.socket] = []
        self._server = socket.socket()
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self._server.settimeout(0.1)
        self.port = self._server.getsockname()[1]
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def __enter__(self) -> AnExit:
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        for conn in self._held:
            conn.close()
        self._server.close()

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except OSError:
                continue
            conn.settimeout(5)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        with contextlib.suppress(OSError, struct.error):
            _version, count = conn.recv(2)
            methods = conn.recv(count)
            if 2 in methods:
                conn.sendall(b"\x05\x02")
                conn.recv(1)
                user = conn.recv(conn.recv(1)[0]).decode()
                self.logins.append((user, conn.recv(conn.recv(1)[0]).decode()))
                conn.sendall(b"\x01\x00")
            else:
                conn.sendall(b"\x05\x00")
            _v, _cmd, _r, kind = conn.recv(4)
            host = (
                socket.inet_ntoa(conn.recv(4)) if kind == 1 else conn.recv(conn.recv(1)[0]).decode()
            )
            self.asked_for.append((host, struct.unpack(">H", conn.recv(2))[0]))
            conn.sendall(b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x01")
            self._behave(conn)

    def _behave(self, conn: socket.socket) -> None:
        if self.behaves == "silent":
            self._held.append(conn)
            return
        if self.behaves == "closes":
            conn.recv(256)  # read first: closed with something unread, Windows sends a reset
            conn.close()
            return
        if self.behaves == "resets":
            conn.recv(256)  # read first: Windows drops an unread *connected* with the reset
            # Two shorts on Windows and two ints everywhere else. With the wrong size Linux
            # refuses the call, this thread ends, and the line is silent and not reset.
            linger = struct.pack("hh" if os.name == "nt" else "ii", 1, 0)
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
            conn.close()
            return
        asked = conn.recv(256)
        conn.sendall(
            {
                "answers": lambda: res_pq(asked),
                "web_page": lambda: b"HTTP/1.1 400 Bad Request\r\nServer: gate\r\n\r\n<html>",
                "says_a_code": lambda: struct.pack("<iii", -429, -429, -429),
                "other_words": lambda: b"SSH-2.0-OpenSSH_9.6\r\n" + bytes(40),
            }[self.behaves]()
        )
        conn.close()
