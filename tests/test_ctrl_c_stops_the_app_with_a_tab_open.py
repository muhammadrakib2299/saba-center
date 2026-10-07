"""Ctrl+C stops the app — with a browser tab open, and on a second press (bugs.md §1, §2).

`serve` was one call to `uvicorn.run`. With a tab open the live stream (`GET /events`) never
ended, uvicorn's graceful shutdown waited for it with no limit, and on Python 3.12 the force-quit
waited too: the app could not be stopped from its own window, by one press or two. With no tab
open, a second press — uvicorn's force exit — skipped the application's shutdown, and the console
printed `ERROR: Traceback … CancelledError` over a worker that was cancelled rather than stopped.

These serve the real app under `serving.Server` on a real socket, in a thread. A thread cannot
take a signal, so Ctrl+C is done the way uvicorn's own handler does it: `should_exit`, and on
the second press `force_exit` as well.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest

from app.server import serving
from app.server.services import auth, live

#: Generous for a loaded machine, and nothing like the for-ever the bug meant.
JOIN_SECONDS = 20


@pytest.fixture()
def closing(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """A shutdown flag of the test's own, so a test that stops a server cannot end the next
    test's streams before they start."""
    flag = threading.Event()
    monkeypatch.setattr(live, "_closing", flag)
    return flag


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class _Served:
    """The app on a real port in a background thread, served the way `serve` serves it."""

    def __init__(self) -> None:
        from app.server.main import create_app

        self.port = _free_port()
        self.server = serving.Server(
            serving.config(create_app(), host="127.0.0.1", port=self.port, log_level="warning")
        )
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> _Served:
        self.thread.start()
        deadline = time.monotonic() + JOIN_SECONDS
        while not self.server.started:
            assert self.thread.is_alive(), "the server stopped before it started"
            assert time.monotonic() < deadline, "the server never started"
            time.sleep(0.05)
        return self

    def __exit__(self, *_exc: object) -> None:
        # Whatever a test did, never leave a server behind for the next one.
        self.server.should_exit = self.server.force_exit = True
        self.thread.join(JOIN_SECONDS)

    def ctrl_c(self, presses: int = 1) -> float:
        """Press Ctrl+C once or twice; how long the server took to finish."""
        started = time.monotonic()
        self.server.should_exit = True
        if presses > 1:
            self.server.force_exit = True
        self.thread.join(JOIN_SECONDS)
        return time.monotonic() - started


def _open_stream(port: int, token: str) -> tuple[socket.socket, threading.Event]:
    """`GET /events` as a signed-in tab opens it. Returns the socket and an event that is set
    when the server ends the stream."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=JOIN_SECONDS)
    sock.sendall(
        (
            f"GET /api/v1/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Cookie: tgsell_session={token}\r\nAccept: text/event-stream\r\n\r\n"
        ).encode()
    )
    hello, ended = threading.Event(), threading.Event()

    def read() -> None:
        try:
            while chunk := sock.recv(65536):
                if b"event: hello" in chunk:
                    hello.set()
        except OSError:
            pass
        ended.set()

    threading.Thread(target=read, daemon=True).start()
    assert hello.wait(JOIN_SECONDS), "the stream never said hello"
    return sock, ended


def test_a_tab_left_open_does_not_hold_the_app_up(data_dir, closing) -> None:
    """The bug itself: one Ctrl+C, a tab open, and the app stops — promptly, because the stream
    ended when the shutdown began, not because the backstop timed it out."""
    with _Served() as served:
        sock, ended = _open_stream(served.port, auth.issue_token_for_tests())
        try:
            took = served.ctrl_c()

            assert not served.thread.is_alive(), "Ctrl+C left the app running behind a tab"
            assert took < serving.SHUTDOWN_TIMEOUT_SECONDS, (
                f"stopping took {took:.1f}s — the stream was cut off by the backstop instead "
                "of ending when the shutdown began"
            )
            assert ended.wait(5), "the tab's stream was never closed"
        finally:
            sock.close()


def test_a_second_ctrl_c_still_runs_the_apps_own_shutdown(data_dir, closing) -> None:
    """The pasted traceback: a forced exit used to skip the application's shutdown, and the
    cancelled lifespan was reported as `lifespan.shutdown.failed`."""
    with _Served() as served:
        served.ctrl_c(presses=2)

        assert not served.thread.is_alive()
        lifespan = served.server.lifespan
        assert lifespan.shutdown_event.is_set(), "the application was never told to shut down"
        assert not lifespan.shutdown_failed, (
            "the application's shutdown was cancelled rather than run — that is the "
            "`ERROR: Traceback … CancelledError` the console printed"
        )


def test_the_forced_path_runs_the_shutdown_only_when_uvicorn_did_not() -> None:
    """A second press that lands while the application is already shutting down sets
    `force_exit` too late to have skipped anything; that shutdown must not be asked for again."""

    class Lifespan:
        def __init__(self) -> None:
            self.shutdown_event = asyncio.Event()
            self.shutdown_event.set()

    assert serving.lifespan_finished(Lifespan())
    assert serving.lifespan_finished(object()), "a lifespan with no shutdown has none to run"


async def test_a_stream_ends_the_moment_the_server_starts_stopping(data_dir, closing) -> None:
    """The stream used to sleep the whole poll between looks; it now wakes within
    `WAKE_SECONDS` of the shutdown, which is what keeps one Ctrl+C quick."""

    async def never_gone() -> bool:
        return False

    frames = live.stream(never_gone)
    assert (await anext(frames)).startswith(b"event: hello")

    async def the_rest() -> list[bytes]:
        return [frame async for frame in frames]

    rest = asyncio.create_task(the_rest())
    await asyncio.sleep(0.5)  # a quarter of the way into the two-second quiet between polls
    started = time.monotonic()
    live.close_streams()
    await asyncio.wait_for(rest, timeout=5)

    # A stream that slept the whole quiet would notice ~1.5s from now; one that looks up every
    # `WAKE_SECONDS` notices within a quarter of a second.
    assert time.monotonic() - started < live.POLL_SECONDS / 2


def test_a_server_that_starts_again_lets_its_streams_run(data_dir, closing) -> None:
    """The flag is process-wide; a start-up clears what the last shutdown set."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app

    live.close_streams()
    with TestClient(create_app(), base_url="http://127.0.0.1:8765"):
        assert not closing.is_set()


def test_serve_runs_the_apps_own_server_and_bounds_the_wait(data_dir, monkeypatch) -> None:
    """`serve` goes through `serving.run`, and every way of serving shares the bounded stop."""
    from app.server import cli

    seen: dict = {}
    monkeypatch.setattr(serving, "run", lambda app, **options: seen.update(app=app, **options))

    assert cli.main(["serve"]) == 0
    assert seen["app"] == "app.server.main:app"
    assert seen["reload"] is False

    settings = serving.config("app.server.main:app", host="127.0.0.1", port=8765)
    assert settings.timeout_graceful_shutdown == serving.SHUTDOWN_TIMEOUT_SECONDS
