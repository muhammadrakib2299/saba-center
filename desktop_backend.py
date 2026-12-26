"""Entry point for the bundled local Saba Center backend."""

import contextlib
import faulthandler
import logging
import sys
import threading
import traceback


def _masked(text: str) -> str:
    """``text`` with phone numbers masked, as the app's own log masks them (D239). Before the app
    could be loaded there is nothing to mask them with, and a traceback from then is about the
    code (where it stopped, and which part could not be loaded), not about anybody's accounts."""
    try:
        from app.server.infra.logging import _mask_phones
    except Exception:
        return text
    return _mask_phones(text)


def _uncaught(kind, value, tb) -> None:
    """``sys.excepthook``: a traceback nothing caught, masked on its way to the console.

    The window keeps this console in a file a person may be asked to send, and shows its last
    lines when a start fails (`desktop/startup.cjs`). uvicorn's lines there were masked; Python's
    own report of an exception nothing caught was not, an upgrade that failed in ``cli.main``
    among them, though the app's own log masks the same failure (install review, second pass).
    A report that cannot be written this way is written as Python would have.
    """
    try:
        sys.stderr.write(_masked("".join(traceback.format_exception(kind, value, tb))))
        sys.stderr.flush()
    except Exception:
        sys.__excepthook__(kind, value, tb)


def _uncaught_in_a_thread(args) -> None:
    """``threading.excepthook``, as Python's own but masked: a thread that ends with
    ``SystemExit`` says nothing, and any other is reported under the thread's name."""
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread is not None else threading.get_ident()
    try:
        sys.stderr.write(
            f"Exception in thread {name}:\n"
            + _masked(
                "".join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                )
            )
        )
        sys.stderr.flush()
    except Exception:
        threading.__excepthook__(args)


def _unraisable(args) -> None:
    """``sys.unraisablehook``: an error Python could not hand to anybody, as while an object was
    cleaned up. Masked like the rest; the object itself is not printed, as its own ``repr`` may
    hold what it likes."""
    try:
        what = args.err_msg or "Exception ignored in an object being cleaned up"
        trace = traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        sys.stderr.write(_masked(f"{what}:\n" + "".join(trace)))
        sys.stderr.flush()
    except Exception:
        sys.__unraisablehook__(args)


def _line_not_logged(self, record) -> None:
    """``logging.Handler.handleError``: a log line that could not be written. Python's own prints
    the line's raw arguments to the console; this says which logger and why, masked."""
    with contextlib.suppress(Exception):
        sys.stderr.write(
            _masked(
                f"A line of the log could not be written ({record.name}):\n"
                + traceback.format_exc()
            )
        )
        sys.stderr.flush()


if __name__ == "__main__":
    # The window keeps this console in a file for a start that fails (`desktop/startup.cjs`):
    # a crash in native code should leave its traceback there, and a line printed should be in
    # it at once, not a block of lines later. PYTHONFAULTHANDLER and PYTHONUNBUFFERED would say
    # so, and do nothing here: PyInstaller starts this Python isolated from the environment.
    # Both before the app is imported, since a part that cannot be loaded fails in its import.
    with contextlib.suppress(Exception):  # a console that is not there must not stop the start
        faulthandler.enable()
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(line_buffering=True)
    # And what reaches that file is masked as the app's own log is: an exception nothing caught,
    # in this thread or another. faulthandler's dump of a crash is not, as it is written by the
    # runtime itself, and it names files, lines and functions, not what they held.
    sys.excepthook = _uncaught
    threading.excepthook = _uncaught_in_a_thread
    sys.unraisablehook = _unraisable
    logging.Handler.handleError = _line_not_logged

    from app.server.cli import main

    # A command, when one is given, as `tgsell` takes it: `tgsell-backend.exe backup --restore`
    # is how a backup is restored with the installed app alone (OPERATIONS §5, the vault review's
    # A5). The window starts it with none, and then it serves.
    raise SystemExit(main(sys.argv[1:] or ["serve"]))
