"""Entry point for the bundled local Saba Center backend."""

import contextlib
import faulthandler
import sys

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

    from app.server.cli import main

    raise SystemExit(main(["serve"]))
