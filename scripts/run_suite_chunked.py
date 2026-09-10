"""Run the whole suite in several pytest processes instead of one.

The suite is 1,806 tests across 162 files and one process walking all of them grows past what
this machine can spare — it was killed for memory at 19%, with no failures. Nothing about that
is a test problem: a long-lived pytest holds every module it imported, every SQLAlchemy engine
a fixture built, and argon2 allocates 64 MiB per hash on the way through.

So: fixed-size groups of files, one process each, exit non-zero if any group did. Same tests,
same order (``-p no:randomly``), a fraction of the peak. Deliberately a script rather than
something clever with xdist — parallel workers would raise the peak, not lower it, which is
the opposite of the problem.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
GROUP_SIZE = 30


def main() -> int:
    files = sorted(p.name for p in (ROOT / "tests").glob("test_*.py"))
    groups = [files[i : i + GROUP_SIZE] for i in range(0, len(files), GROUP_SIZE)]

    failed: list[str] = []
    passed = skipped = 0

    for index, group in enumerate(groups, start=1):
        print(f"\n=== group {index}/{len(groups)} — {len(group)} files ===", flush=True)
        result = subprocess.run(
            [
                str(PYTHON) if PYTHON.exists() else sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:randomly",
                "--no-header",
                # **No `-q` here.** `pytest.ini` already sets it in `addopts`, and a second one
                # is `-qq`, which suppresses the summary line altogether — so this reported
                # "0 passed" over a run in which 1,797 tests passed, which is a worse lie than
                # no number at all.
                "--tb=short",
                *[f"tests/{name}" for name in group],
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        tail = result.stdout.strip().splitlines()
        for line in tail:
            if line.startswith("FAILED") or " passed" in line or " failed" in line:
                print(line, flush=True)
        # Parse the summary line rather than guessing at it.
        for line in reversed(tail):
            if " passed" in line or " failed" in line:
                words = line.replace(",", " ").split()
                for i, word in enumerate(words):
                    if word == "passed" and i:
                        passed += int(words[i - 1].lstrip("="))
                    if word == "skipped" and i:
                        skipped += int(words[i - 1])
                break
        if result.returncode != 0:
            failed.append(f"group {index}")
            print(result.stdout[-4000:], flush=True)
            print(result.stderr[-2000:], flush=True)

    print(f"\n=== TOTAL: {passed} passed, {skipped} skipped ===", flush=True)
    if failed:
        print(f"=== FAILING GROUPS: {', '.join(failed)} ===", flush=True)
        return 1
    print("=== all groups green ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
