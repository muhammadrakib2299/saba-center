"""Every check CI runs, in the same order, from one command.

    python scripts/check.py            # all of it
    python scripts/check.py --no-web   # the Python half only (no Node on this machine)
    python scripts/check.py --fix      # let ruff fix what it can first

The gate is CI; this is the same gate on the desk, so "it passed for me" and "it passed the
gate" mean the same thing. Each step prints its command and stops the run on the first
failure — the order is the order CI stops in, so the first red line here is the first red line
there. Standard library only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"


def _python() -> str:
    return sys.executable


def _npm() -> str:
    return shutil.which("npm.cmd") or shutil.which("npm") or "npm"


def _run(label: str, argv: list[str], *, cwd: Path = ROOT) -> None:
    print(f"\n== {label}\n   $ {' '.join(argv)}", flush=True)
    completed = subprocess.run(argv, cwd=str(cwd))
    if completed.returncode != 0:
        print(f"\nFAILED at: {label} (exit {completed.returncode})", flush=True)
        raise SystemExit(completed.returncode)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-web", action="store_true", help="skip the Node checks")
    parser.add_argument("--fix", action="store_true", help="ruff --fix and ruff format first")
    args = parser.parse_args(argv)
    py = _python()

    if args.fix:
        _run("ruff fix", [py, "-m", "ruff", "check", "--fix", "app/", "tests/"])
        _run("ruff format", [py, "-m", "ruff", "format", "app/", "tests/"])

    _run("secret scan", [py, "scripts/scan_secrets.py", "--tracked"])
    _run("lint", [py, "-m", "ruff", "check", "app/", "tests/"])
    _run("format", [py, "-m", "ruff", "format", "--check", "app/", "tests/"])
    _run("tests", [py, "-m", "pytest", "-q"])

    if not args.no_web:
        if not (WEB / "node_modules").is_dir():
            _run("npm ci", [_npm(), "ci"], cwd=WEB)
        _run("web unit tests", [_npm(), "test"], cwd=WEB)
        _run("web typecheck", [_npm(), "run", "typecheck"], cwd=WEB)
        _run("web style gate", [_npm(), "run", "gate"], cwd=WEB)
        _run("web build", [_npm(), "run", "build"], cwd=WEB)

    print("\nAll checks passed.", flush=True)
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    raise SystemExit(main())
