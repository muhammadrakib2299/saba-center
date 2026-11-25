"""The installer asks only what a person can answer, and the uninstaller asks what it must
(**D241**; install review, installer A5).

**Who it is installed for.** With ``perMachine`` false, electron-builder's assisted installer
still opened on *Choose Installation Options*: *Anyone who uses this computer (all users)* or
*Only for me*. A person cannot judge it, and the first answer brought a UAC prompt naming an
unknown publisher and an install in Program Files, for nothing: each Windows user's data,
sign-in and vault are their own under ``%LOCALAPPDATA%`` either way (``desktop/main.cjs``).
``desktop/build/installer.nsh`` answers it for them, for the Windows user who runs it, through
electron-builder's own ``customInstallMode``, unless a copy for all users is there already.

NSIS cannot run on CI's Linux, so the include is read, as the other installer tests read it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
INSTALLER = DESKTOP / "build" / "installer.nsh"


def _macro(name: str) -> str:
    """One macro of the installer's include, from ``!macro`` to ``!macroend``."""
    found = re.search(
        rf"^!macro {name}$(.*?)^!macroend$", INSTALLER.read_text(encoding="utf-8"), re.S | re.M
    )
    assert found, f"the include defines {name}"
    return found.group(1)


def _lines(text: str) -> list[str]:
    """What NSIS reads of it: each line stripped, without comments or blank lines."""
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith((";", "#"))
    ]


def test_the_installer_does_not_ask_who_it_is_for() -> None:
    """electron-builder's install-mode page asks for ``customInstallMode`` before it shows
    itself (its ``multiUserUi.nsh``, by a name NSIS matches without regard to case), and skips
    itself, installing for the current user, when the macro sets ``$isForceCurrentInstall``."""
    nsis = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["build"]["nsis"]
    assert nsis["oneClick"] is False and nsis["perMachine"] is False, "the page would be shown"

    assert _lines(_macro("customInstallMode")) == [
        "!ifndef BUILD_UNINSTALLER",
        '${If} $hasPerMachineInstallation == "0"',
        'StrCpy $isForceCurrentInstall "1"',
        "${EndIf}",
        "!endif",
    ]


def test_a_copy_for_all_users_is_still_asked_about() -> None:
    """Only while there is no copy for all users. electron-builder removes such a copy only
    when it installs for all users itself, so forcing one user's install over it would leave
    two Saba Centers; and the uninstaller asks with the same page which copy to remove, when
    both are there, which it still does (the macro is the installer's alone)."""
    body = _lines(_macro("customInstallMode"))

    assert body[0] == "!ifndef BUILD_UNINSTALLER" and body[-1] == "!endif"
    assert "StrCpy $isForceMachineInstall" not in "\n".join(body)
    assert body.index('${If} $hasPerMachineInstallation == "0"') < body.index(
        'StrCpy $isForceCurrentInstall "1"'
    )
