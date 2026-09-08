"""The browser opens when the app is ready to answer, not when the launcher feels like it.

`run.cmd` opened the UI on the line *before* the one that starts the server:

    start "" http://127.0.0.1:8765
    .venv\\Scripts\\python.exe -m app.server.cli serve

which is a race, and on a cold start it lost every time. Uvicorn imports FastAPI, SQLAlchemy
and Telethon; `lifespan` then applies any pending migration, reclaims stale leases, runs
settlement recovery, seeds the buyers and backfills channel handles -- and only after all of
that is the port bound. The browser had been at the address for seconds by then and showed
*connection refused*.

Nothing was broken, which is what made it bad. The app's first impression was an error page,
and the remedy is to already know to press F5. On the machine `start.bat` exists for, nobody
does.

So the wait moved into `serve`, which is the only thing that can know the answer, and these
are the four things that have to stay true about it: it does not open early, it does open once
the port answers, a bind address is not always somewhere a browser can visit, and a server
that never comes up says so rather than going quiet.
"""

from __future__ import annotations

import socket
import time

import pytest

from app.server import cli


def _free_port() -> int:
    """A port nothing is listening on, so the wait has something real to wait for."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _watch(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every URL the code tried to open, in order."""
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url, *a, **k: bool(opened.append(url)))
    return opened


def test_the_browser_is_not_opened_at_an_address_that_refuses_connections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole bug in one assertion: nothing is listening, so nothing may be opened."""
    opened = _watch(monkeypatch)
    port = _free_port()

    cli._open_when_listening("127.0.0.1", port, timeout=20.0)

    time.sleep(1.0)
    assert opened == [], "the browser was sent to a port that was still refusing connections"


def test_the_browser_opens_as_soon_as_the_port_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """And it does not wait any longer than that -- a listening socket is enough."""
    opened = _watch(monkeypatch)
    port = _free_port()

    cli._open_when_listening("127.0.0.1", port, timeout=20.0)
    assert opened == []

    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", port))
        server.listen(1)

        deadline = time.monotonic() + 15.0
        while not opened and time.monotonic() < deadline:
            time.sleep(0.05)

    assert opened == [f"http://127.0.0.1:{port}"]


@pytest.mark.parametrize(
    ("bind", "visit"),
    [
        ("127.0.0.1", "127.0.0.1"),
        # Where a server listens is not always somewhere a browser can go. 0.0.0.0 means
        # *every interface*; a browser handed it does something unhelpful rather than refusing.
        ("0.0.0.0", "127.0.0.1"),
        ("::", "127.0.0.1"),
        ("", "127.0.0.1"),
        # A concrete address is left exactly as it is. Nothing in the app binds one today
        # -- `allow_remote` was removed in §193 -- but the helper is about turning a bind
        # address into somewhere a browser can go, and that answer does not depend on it.
        ("192.168.1.10", "192.168.1.10"),
    ],
)
def test_a_bind_address_is_not_always_somewhere_to_visit(bind: str, visit: str) -> None:
    assert cli.browser_target(bind) == visit


def test_a_server_that_never_answers_says_so_rather_than_going_quiet(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A browser that never opened is otherwise indistinguishable from one that was closed."""
    opened = _watch(monkeypatch)
    port = _free_port()

    cli._open_when_listening("127.0.0.1", port, timeout=0.5)

    out = ""
    deadline = time.monotonic() + 15.0
    while "by hand" not in out and time.monotonic() < deadline:
        out += capsys.readouterr().out
        time.sleep(0.05)

    assert opened == []
    assert f"http://127.0.0.1:{port}" in out
    assert "by hand" in out


def test_serve_leaves_the_desktop_alone_unless_it_is_asked(
    data_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--open` is the launcher's intent, not the server's default.

    The suite, a remote shell and `--reload` all want a `serve` that is only a server. Only
    the *timing* of opening a browser had to move into the process; wanting one did not.
    """
    seen: list[bool] = []
    monkeypatch.setattr(cli, "cmd_serve", lambda args: seen.append(args.open) or 0)

    assert cli.main(["serve"]) == 0
    assert cli.main(["serve", "--open"]) == 0
    assert seen == [False, True]
