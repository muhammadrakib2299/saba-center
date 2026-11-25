"""Entry point for the bundled local Saba Center backend."""

import sys

from app.server.cli import main

if __name__ == "__main__":
    # A command, when one is given, as `tgsell` takes it: `tgsell-backend.exe backup --restore`
    # is how a backup is restored with the installed app alone (OPERATIONS §5, the vault review's
    # A5). The window starts it with none, and then it serves.
    raise SystemExit(main(sys.argv[1:] or ["serve"]))
