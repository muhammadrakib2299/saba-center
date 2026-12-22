"""One long step of ``start.bat``, shown while it runs.

A first start downloads for minutes: the Python packages, the interface's, then the interface is
built. Each of them ran silenced, under a line saying that the project would start *very soon*,
and a window that says nothing for eleven minutes looks dead (2026-12-22, a new PC). So a step
runs under this module, which

* says what is running and how long that usually takes, counts the time, and shows the step's
  newest line -- one line of the window, rewritten in place;
* keeps a click in the window from holding the step (``console.clicks_ignored``);
* keeps everything the step wrote in a log, and shows the end of it when the step fails;
* tries once more, with one argument added, when the failure is one that argument is known to
  mend (:class:`Again`) -- an install that may not read pip's cache, without the cache;
* hands the step's own exit code back, for the ``if %errorlevel%`` after it.

    python -m app.server.launch_step --say "..." --usually "..." --log FILE [--in DIR]
        [--again-if TEXT --again-with ARGUMENT --again-say WORDS] -- COMMAND

**Standard library only, and no imports from the rest of the app but ``console``**: it runs while
the packages it installs are not there yet, on whatever Python ``start.bat`` found.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple, TextIO

from . import console

#: How much of a failed step's log is shown: the reason is at its end.
LAST_LINES = 15

#: As much of a log as is read to tell which failure it was: all of any log a step here writes.
_ALL = 1 << 20

#: Colours and cursor moves a program may write even to a file.
_ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Again(NamedTuple):
    """One more try, for a step whose failure is a known one that an argument mends."""

    wrote: str
    """What the failed step's log holds when this is the failure."""
    with_: str
    """The argument the second try is given, after the step's own."""
    say: str
    """The second try in words, after *Once more,*."""


def exit_code(status: int) -> int:
    """A step's own exit code, for ``start.bat``. A crash's (0xC0000005, or a signal's negative
    one) does not fit everywhere an exit code goes, and must never come out as success."""
    return status if 0 <= status < 0x80000000 else 1


def _width() -> int:
    return shutil.get_terminal_size((80, 24)).columns


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _lines(log: Path, size: int = 8192) -> list[str]:
    """The last lines of the log, clean of colours, empty ones left out."""
    try:
        with log.open("rb") as kept:
            kept.seek(0, 2)
            kept.seek(max(0, kept.tell() - size))
            text = kept.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    found = (_ESCAPES.sub("", line).strip() for line in re.split(r"[\r\n]+", text))
    return [line for line in found if line]


def _writable(log: Path) -> Path:
    """The log to write: the one asked for, or one of its own while another start has that one
    open."""
    try:
        with log.open("wb"):
            return log
    except OSError:
        with tempfile.NamedTemporaryFile(
            prefix=f"{log.stem}-", suffix=log.suffix, delete=False
        ) as made:
            return Path(made.name)


def _once(
    command: list[str],
    *,
    say: str,
    usually: str,
    log: Path,
    folder: Path | None,
    out: TextIO,
    tick: float,
    added_to: bool = False,
) -> tuple[int | None, str]:
    """One try of the step: its status and how long it took. No status means that the window has
    been told all there is to tell -- the program is not there, or Ctrl+C ended it."""
    print(f"  [●] {say} (usually {usually})...", file=out, flush=True)

    # A name PATH knows, `npm.cmd` among them, looked up as cmd.exe would.
    program = shutil.which(command[0]) or command[0]
    started = time.monotonic()
    drawn = 0
    in_a_window = out.isatty()
    with log.open("ab" if added_to else "wb") as kept, console.clicks_ignored():
        try:
            step = subprocess.Popen(
                [program, *command[1:]],
                cwd=folder,
                # pip is a Python writing to a file: unbuffered, its lines come as it writes
                # them, not 8 KB at a time.
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
                stdin=subprocess.DEVNULL,
                stdout=kept,
                stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            print(f"  [!] {command[0]} could not be started: {exc.strerror or exc}", file=out)
            return None, ""
        while True:
            try:
                status = step.wait(timeout=tick)
                break
            except subprocess.TimeoutExpired:
                pass
            except KeyboardInterrupt:
                # Ctrl+C reached the step as well, which is in this window too: let it end.
                with contextlib.suppress(subprocess.TimeoutExpired, KeyboardInterrupt):
                    step.wait(timeout=10)
                return None, "stopped"
            if in_a_window:
                newest = (_lines(log) or [""])[-1]
                line = f"      {_clock(time.monotonic() - started)}  {newest}"[: _width() - 1]
                print("\r" + line.ljust(drawn), end="", file=out, flush=True)
                drawn = len(line)
    if drawn:
        print("\r" + " " * drawn + "\r", end="", file=out)
    return status, _clock(time.monotonic() - started)


def run(
    command: list[str],
    *,
    say: str,
    usually: str,
    log: Path,
    folder: Path | None = None,
    out: TextIO | None = None,
    tick: float = 1.0,
    again: Again | None = None,
) -> int:
    """Run ``command`` to its end, shown on ``out``; its exit code."""
    out = out if out is not None else sys.stdout
    log = _writable(log)
    shown = {"say": say, "usually": usually, "log": log, "folder": folder, "out": out, "tick": tick}
    status, took = _once(command, **shown)
    if status and again is not None and again.wrote in "\n".join(_lines(log, _ALL)):
        # One line for the try that failed, and its own words stay in the log under the second.
        print(
            f"  [!] {say} stopped after {took} ({again.wrote}). Once more, {again.say}.",
            file=out,
            flush=True,
        )
        status, took = _once([*command, again.with_], **shown, added_to=True)
    if status is None:
        return 130 if took else 1
    if status == 0:
        print(f"  [✓] {say}: done in {took}.", file=out, flush=True)
        return 0
    print(f"  [!] {say} stopped after {took} (exit {status}). The end of what it wrote:", file=out)
    for line in _lines(log)[-LAST_LINES:]:
        print(f"        {line}", file=out)
    print(f"      All of it is in {log}", file=out, flush=True)
    return exit_code(status)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ours, _, command = (
        (argv[: argv.index("--")], "--", argv[argv.index("--") + 1 :])
        if "--" in argv
        else (argv, "", [])
    )
    parser = argparse.ArgumentParser(description="Run one long step of start.bat, shown.")
    parser.add_argument("--say", required=True, help="what the step does")
    parser.add_argument("--usually", required=True, help="how long that usually takes")
    parser.add_argument("--log", required=True, type=Path, help="where all it writes is kept")
    parser.add_argument("--in", dest="folder", type=Path, help="the folder to run it in")
    parser.add_argument("--again-if", help="try once more when the failed step wrote this")
    parser.add_argument("--again-with", help="...with this argument after the step's own")
    parser.add_argument("--again-say", help="...said in these words, after 'Once more,'")
    args = parser.parse_args(ours)
    if not command:
        parser.error("nothing to run: the command goes after --")
    once_more = (args.again_if, args.again_with, args.again_say)
    if any(once_more) and not all(once_more):
        parser.error("--again-if, --again-with and --again-say go together")
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    return run(
        command,
        say=args.say,
        usually=args.usually,
        log=args.log,
        folder=args.folder,
        again=Again(*once_more) if all(once_more) else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
