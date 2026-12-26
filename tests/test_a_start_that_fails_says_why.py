"""A start that fails says why, and leaves the reason on disk (install review, startup A3).

The installed app started its server with nowhere for its console to go (`stdio: "ignore"`).
What the server says when it cannot start went nowhere with it: a part missing or blocked, a
migration that failed, the port taken, the traceback of a start that raised. uvicorn said those
on the console alone, so `app.jsonl` had none of them either. The person was told a code, under
"Saba Center stopped", about an app that had never started; the app closed, and nothing was left
for the owner or support to read.

Now the window keeps the server's console in `data\\logs\\backend-console.log` (the one before as
`.1`), and a start that fails says why in a sentence, with that file's last lines and where it
is, and offers *Open log folder*, *Try again* and *Close* (`desktop/startup.cjs`, held by
`desktop/startup.test.cjs`). The server hands what uvicorn says about the server to its own log
too, masked, and what it says about one request stays out (a request that raised is logged by
the app, scrubbed). In the installed app the console carries no second copy of the log, and no
access lines. A migration that fails is in the log with its reason.

uvicorn runs here for real: a start that raises, and a port that is taken.
"""

from __future__ import annotations

import contextlib
import gc
import json
import logging
import os
import re
import runpy
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from starlette.applications import Starlette

from app.server import schema, serving
from app.server.config import get_settings
from app.server.infra import logging as app_logging

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
PHONE = "5215512340001"
MASKED = "52155…001"


@pytest.fixture
def the_log():
    """The app's logging as `serve` sets it up, and `app.jsonl` read back. uvicorn's loggers are
    put back as they were afterwards: their handlers hold this test's captured console."""
    names = ("uvicorn", "uvicorn.error", "uvicorn.access")
    kept = {
        name: (lg.handlers[:], lg.filters[:], lg.propagate, lg.level)
        for name in names
        for lg in [logging.getLogger(name)]
    }
    app_logging.configure_logging()

    def read() -> str:
        for handler in logging.getLogger().handlers:
            handler.flush()
        written = get_settings().logs_dir / "app.jsonl"
        return written.read_text(encoding="utf-8") if written.exists() else ""

    yield read
    for name, (handlers, filters, propagate, level) in kept.items():
        lg = logging.getLogger(name)
        lg.handlers[:], lg.filters[:], lg.propagate = handlers, filters, propagate
        lg.setLevel(level)


@pytest.fixture
def installed_app(monkeypatch):
    """The server as `desktop/main.cjs` starts it."""
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()


def _an_app_whose_start_raises() -> Starlette:
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        raise RuntimeError(f"the vault of {PHONE} is not where it was")
        yield

    return Starlette(lifespan=lifespan)


# --------------------------------------------------------------------- the server's half


def test_a_start_that_raised_is_in_the_log_with_its_reason(the_log, capsys) -> None:
    with pytest.raises(SystemExit) as stopped:
        serving.run(_an_app_whose_start_raises(), host="127.0.0.1", port=0)

    assert stopped.value.code == serving.STARTUP_FAILURE
    written = the_log()
    assert "Application startup failed" in written
    assert f"RuntimeError: the vault of {MASKED} is not where it was" in written
    assert PHONE not in written, "masked, as every line of the log is"
    # On the console once, as uvicorn prints it: the app's console handler leaves it to uvicorn.
    console = capsys.readouterr()
    assert console.err.count("Application startup failed") == 1
    assert "Application startup failed" not in console.out


def test_a_port_it_could_not_listen_on_is_in_the_log(the_log) -> None:
    with socket.socket() as somebody_else:
        somebody_else.bind(("127.0.0.1", 0))
        somebody_else.listen()
        port = somebody_else.getsockname()[1]

        with pytest.raises(SystemExit) as stopped:
            serving.run(Starlette(), host="127.0.0.1", port=port)

    assert stopped.value.code != 0
    assert "error while attempting to bind" in the_log()


def _uvicorn_says(message: str, *, where: str, raised: BaseException | None = None) -> None:
    error = logging.getLogger("uvicorn.error")
    exc_info = (type(raised), raised, raised.__traceback__) if raised else None
    error.handle(
        error.makeRecord("uvicorn.error", logging.ERROR, where, 1, message, None, exc_info)
    )


@pytest.mark.parametrize(
    "where",
    [
        "/venv/lib/site-packages/uvicorn/protocols/http/h11_impl.py",
        # As PyInstaller's bundle names it on Windows.
        "uvicorn\\protocols\\http\\httptools_impl.py",
    ],
)
def test_what_uvicorn_says_about_one_request_stays_out_of_the_log(the_log, where) -> None:
    serving.config(Starlette(), host="127.0.0.1", port=8765)
    try:
        raise ValueError(f"no account {PHONE}")
    except ValueError as raised:
        _uvicorn_says("Exception in ASGI application\n", where=where, raised=raised)

    assert "Exception in ASGI application" not in the_log()


def test_what_uvicorn_says_about_the_server_is_in_the_log_masked(the_log) -> None:
    serving.config(Starlette(), host="127.0.0.1", port=8765)
    try:
        raise OSError(f"the folder of {PHONE} is gone")
    except OSError as raised:
        _uvicorn_says(
            "Exception in 'lifespan' protocol\n", where="uvicorn\\lifespan\\on.py", raised=raised
        )

    written = the_log()
    assert "Exception in 'lifespan' protocol" in written
    assert f"OSError: the folder of {MASKED} is gone" in written
    assert PHONE not in written


def test_a_migration_that_failed_is_in_the_log(the_log, monkeypatch) -> None:
    def fails(_config, _target="head") -> None:
        raise RuntimeError(f"no such column: accounts.{PHONE}")

    # One of this build's own revisions: one it does not have is data a newer build wrote,
    # refused before any upgrade is tried (D241).
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(schema.alembic_config())
    earlier = script.get_revision(script.get_current_head()).down_revision
    monkeypatch.setattr(schema, "current_revision", lambda: earlier)
    monkeypatch.setattr(schema, "run_upgrade", fails)

    with pytest.raises(RuntimeError):
        schema.ensure_schema()

    lines = [json.loads(line) for line in the_log().splitlines() if line.startswith("{")]
    failed = [line for line in lines if line["event"] == "schema.upgrade_failed"]
    assert len(failed) == 1
    assert failed[0]["from_revision"] == earlier
    # With the copy kept before it, which is what to go back to (D241).
    assert failed[0]["copy"] == str(get_settings().data_dir / f"app.pre-{earlier}.db")
    assert "RuntimeError" in failed[0]["traceback"]
    assert PHONE not in json.dumps(failed)


# ------------------------------------------------------------ the installed app's console


def _consoles() -> list[logging.Handler]:
    """The app's console handlers (pytest's own capture handlers are subclasses)."""
    return [h for h in logging.getLogger().handlers if type(h) is logging.StreamHandler]


def test_the_installed_app_s_console_carries_no_copy_of_the_log(installed_app, the_log) -> None:
    """Nobody watches it: it is a file, kept for what never reaches the log."""
    app_logging.configure_logging()
    assert _consoles() == []

    made = serving.config(Starlette(), host="127.0.0.1", port=8765)

    assert made.access_log is False, "an access line for every request, phones unmasked"
    uvicorns = logging.getLogger("uvicorn").handlers
    assert uvicorns, "uvicorn's own lines still go to the console, and so to the file"
    for handler in uvicorns:
        assert any(isinstance(gate, app_logging.ServerLinesOnly) for gate in handler.filters)


def test_started_by_start_bat_the_console_is_as_it_was(the_log) -> None:
    consoles = _consoles()
    assert len(consoles) == 1
    assert any(isinstance(gate, app_logging.LeftToUvicorn) for gate in consoles[0].filters)

    made = serving.config(Starlette(), host="127.0.0.1", port=8765)

    assert made.access_log is True
    for handler in logging.getLogger("uvicorn").handlers:
        assert not any(isinstance(gate, app_logging.ServerLinesOnly) for gate in handler.filters)


def test_the_bundle_turns_on_what_its_environment_cannot() -> None:
    """PyInstaller starts the bundle's Python isolated from the environment, so PYTHONFAULTHANDLER
    and PYTHONUNBUFFERED would do nothing: the entry point does both, before the app's import.
    And it masks what nothing caught from then on."""
    entry = (ROOT / "desktop_backend.py").read_text(encoding="utf-8")
    main = entry[entry.index('if __name__ == "__main__":') :]

    assert main.index("faulthandler.enable()") < main.index("from app.server.cli import main")
    assert main.index("line_buffering=True") < main.index("from app.server.cli import main")
    assert main.index("sys.excepthook = _uncaught") < main.index("from app.server.cli import main")
    assert main.index("threading.excepthook = _uncaught_in_a_thread") < main.index(
        "from app.server.cli import main"
    )


def _the_bundles_hooks() -> dict:
    """The entry point's functions, without running it."""
    return runpy.run_path(str(ROOT / "desktop_backend.py"), run_name="desktop_backend")


def test_a_traceback_nothing_caught_is_masked_on_the_console(capsys) -> None:
    """The console is a file a person may be asked to send, and its last lines are a failed
    start's dialog: Python's own report of what nothing caught reached it raw, while the app's
    log masked the same failure (second pass)."""
    hooks = _the_bundles_hooks()
    try:
        raise RuntimeError(f"the vault of {PHONE} is not where it was")
    except RuntimeError as raised:
        hooks["_uncaught"](type(raised), raised, raised.__traceback__)

    said = capsys.readouterr().err
    assert said.startswith("Traceback (most recent call last):")
    assert f"RuntimeError: the vault of {MASKED} is not where it was" in said
    assert PHONE not in said


def test_a_thread_s_traceback_is_masked_too_and_its_exit_says_nothing(monkeypatch, capsys) -> None:
    hooks = _the_bundles_hooks()
    monkeypatch.setattr(threading, "excepthook", hooks["_uncaught_in_a_thread"])

    def fails() -> None:
        raise OSError(f"no session for {PHONE}")

    def leaves() -> None:
        raise SystemExit(0)

    for target, name in ((fails, "the-price-pass"), (leaves, "the-quiet-one")):
        thread = threading.Thread(target=target, name=name)
        thread.start()
        thread.join()

    said = capsys.readouterr().err
    assert said.startswith(
        "Exception in thread the-price-pass:\nTraceback (most recent call last):"
    )
    assert f"OSError: no session for {MASKED}" in said
    assert PHONE not in said
    assert "the-quiet-one" not in said


def test_what_python_reports_by_itself_is_masked_too(monkeypatch, capsys) -> None:
    """Two more things Python writes to that console by itself: an error while an object was
    being cleaned up, and a log line that could not be written, with its raw arguments."""
    hooks = _the_bundles_hooks()
    monkeypatch.setattr(sys, "unraisablehook", hooks["_unraisable"])
    monkeypatch.setattr(logging.Handler, "handleError", hooks["_line_not_logged"])

    class Leaves:
        def __del__(self) -> None:
            raise OSError(f"no session for {PHONE}")

    leaves = Leaves()
    del leaves
    gc.collect()
    said = capsys.readouterr().err
    assert f"OSError: no session for {MASKED}" in said
    assert PHONE not in said

    class Broken(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            try:
                raise OSError(f"disk full at {PHONE}")
            except OSError:
                self.handleError(record)

    Broken().emit(logging.LogRecord("sale", 20, "x.py", 1, "sold %s", (PHONE,), None))
    said = capsys.readouterr().err
    assert "A line of the log could not be written (sale)" in said
    assert f"OSError: disk full at {MASKED}" in said
    assert PHONE not in said


def test_the_bundle_s_own_start_masks_what_nothing_caught() -> None:
    """Started as PyInstaller starts it, with a command line that raises what it does not
    catch (an upgrade that failed is one): the console it leaves is masked."""
    started = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, sys\n"
            "import app.server.cli as cli\n"
            "def main(args=None):\n"
            f"    raise RuntimeError('no such column: accounts.{PHONE}')\n"
            "cli.main = main\n"
            "sys.argv = [sys.argv[1]]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n",
            str(ROOT / "desktop_backend.py"),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert started.returncode == 1
    assert f"RuntimeError: no such column: accounts.{MASKED}" in started.stderr
    assert PHONE not in started.stderr


# --------------------------------------------------------------------- the window's half


def _read(name: str) -> str:
    return (DESKTOP / name).read_text(encoding="utf-8")


def test_the_window_keeps_its_servers_console_in_the_log_folder() -> None:
    main = _read("main.cjs")
    start = re.search(r"^function startBackend\(.*?^}$", main, re.S | re.M)
    assert start, "main.cjs starts the server in one function"
    body = start.group(0)

    assert "openConsoleLog(logsDirectory())" in body
    stdio = 'stdio: consoleLog.fd === null ? "ignore" : ["ignore", consoleLog.fd, consoleLog.fd]'
    assert stdio in body
    assert 'path.join(userDataDirectory(), "data", "logs")' in main, "the server's logs_dir"
    assert get_settings().logs_dir == get_settings().data_dir / "logs"


def test_a_start_that_failed_is_told_why_and_what_can_be_done() -> None:
    main = _read("main.cjs")

    # One sentence per way a start fails, from `startup.cjs`; no bare code any more.
    assert "exited unexpectedly" not in main
    assert 'showErrorBox("Saba Center could not start"' not in main
    asking = re.search(r"^function sayWhyAndAsk\(.*?^}$", main, re.S | re.M)
    assert asking, "one function asks"
    assert "whyItDidNotStart(ending" in asking.group(0)
    assert "askUntilChosen(words, {" in asking.group(0)
    assert "parent: () => mainWindow || splashWindow," in asking.group(0)
    # How it asks, and what each choice does, is `launch.cjs`'s, run by `launch.test.cjs`.
    launch = _read("launch.cjs")
    until = re.search(r"^async function askUntilChosen\(.*?^}$", launch, re.S | re.M)
    assert until and "dialog.showMessageBox(" in until.group(0)
    assert "shell.openPath(logs)" in until.group(0), "Open log folder opens it, and asks again"
    chosen = re.search(r"^function doAsChosen\(.*?^}$", launch, re.S | re.M)
    assert chosen and "app.relaunch()" in chosen.group(0)
    # Try again and Close quit the way Exit does, so a server still running is stopped first.
    assert "app.exit(" not in main and "app.exit(" not in launch


def test_the_window_s_start_is_packed_and_tested_by_the_build() -> None:
    package = json.loads(_read("package.json"))
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    for module in ("startup", "launch"):
        assert f"{module}.cjs" in package["build"]["files"]
        assert f'"{module}.test.cjs"' in script
        assert (DESKTOP / f"{module}.test.cjs").is_file()


def test_a_line_from_a_bundle_is_told_from_a_line_of_a_checkout() -> None:
    """The filter reads where a line came from; a checkout's path and a bundle's both count."""
    gate = app_logging.ServerLinesOnly()
    for where, kept in (
        ("/x/site-packages/uvicorn/server.py", True),
        ("uvicorn\\server.py", True),
        ("/x/site-packages/uvicorn/protocols/websockets/wsproto_impl.py", False),
        ("uvicorn\\protocols\\websockets\\wsproto_impl.py", False),
    ):
        record = logging.LogRecord("uvicorn.error", logging.INFO, where, 1, "said", None, None)
        assert gate.filter(record) is kept, where
    other = logging.LogRecord(
        "telethon", logging.WARNING, "uvicorn/protocols/x.py", 1, PHONE, None, None
    )
    assert gate.filter(other) is True and other.getMessage() == PHONE, "not uvicorn's: untouched"


def test_a_line_that_cannot_be_read_is_left_alone_not_raised() -> None:
    """`logging` catches what a handler's write raises, not what a filter does: raised here, it
    would come out of uvicorn's own call."""
    gate = app_logging.ServerLinesOnly()
    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, "uvicorn/server.py", 1, "%d of %s", ("x",), None
    )

    assert gate.filter(record) is True
    assert record.msg == "%d of %s" and record.args == ("x",)
