"""The PowerShell this app shells out to, chosen once.

Three things here are done through PowerShell because Windows offers them nowhere else from a
process: the Authenticode verdict on a downloaded tool (``tools_setup._signed_by``), a PE file's
version string, and the command lines of the Telegram processes TG Lab runs. Every call site used
to name ``powershell`` — Windows PowerShell 5.1 — and assume it ran. On 2026-11-09 a machine's 5.1
was found unable to load at all (*"Loading managed Windows PowerShell failed with error
80070002"*, exit code -65536) while PowerShell 7 (``pwsh``) ran, so every signed tool would have
been refused as *not validly signed (Windows did not say)*, and ``start.bat`` read the same crash
as success. The shell is now proved before it is trusted: ``pwsh`` if it is installed and answers,
else ``powershell`` if it answers, else nothing — and each caller says what it cannot do without
one. ``start.bat`` applies the same rule in cmd (its ``:find_powershell``).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from functools import lru_cache

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: In order of preference. PowerShell 7 first: where both run it starts faster, and where 5.1 is
#: broken it is the one that works. Both carry the cmdlets the callers use on Windows.
CANDIDATES: tuple[str, ...] = ("pwsh", "powershell")


@lru_cache(maxsize=1)
def powershell_exe() -> str | None:
    """The path of a PowerShell that runs, or ``None``. Probed once per process."""
    if sys.platform != "win32":
        return None
    for name in CANDIDATES:
        exe = shutil.which(name)
        if not exe:
            continue
        try:
            completed = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-Command", "exit 0"],
                capture_output=True,
                timeout=60,
                creationflags=_NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if completed.returncode == 0:
            return exe
    return None


def reset_cache() -> None:
    """Forget the probe — for a test that fakes the machine."""
    powershell_exe.cache_clear()
