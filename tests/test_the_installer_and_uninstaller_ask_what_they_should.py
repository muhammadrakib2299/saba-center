"""The installer asks only what a person can answer, and the uninstaller asks what it must
(**D241**; install review, installer A5 and A1).

**Who it is installed for.** With ``perMachine`` false, electron-builder's assisted installer
still opened on *Choose Installation Options*: *Anyone who uses this computer (all users)* or
*Only for me*. A person cannot judge it, and the first answer brought a UAC prompt naming an
unknown publisher and an install in Program Files, for nothing: each Windows user's data,
sign-in and vault are their own under ``%LOCALAPPDATA%`` either way (``desktop/main.cjs``).
``desktop/build/installer.nsh`` answers it for them, for the Windows user who runs it, through
electron-builder's own ``customInstallMode``, unless a copy for all users is there already.

**What becomes of the data.** The uninstaller removed the program, said *Saba Center has been
uninstalled from your computer*, and left the data folder as it was, with nothing to say so:
the database, the vault with the Telegram accounts' session files, which sign straight into the
accounts, the backups, the logs and the kept sign-in. electron-builder's
``deleteAppDataOnUninstall`` deletes ``%APPDATA%\\Saba Center`` and
``%APPDATA%\\tg-sell-automations-desktop``, never ``%LOCALAPPDATA%\\TG Sell Automations``, where
all of it is. A real uninstall now asks, with No as the answer Enter gives, and says where the
data stays when it is kept; an update and a silent uninstall keep it without a word, as before.
While another copy stays installed, for all users or for this one, it is not offered at all:
both copies open the same folder.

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


# --------------------------------------------------------------------- the data, on uninstall


def _defined(name: str) -> str:
    """A string the include defines, as NSIS reads it: ``$\\n`` is a new line."""
    found = re.search(rf'^!define {name} "(.*)"$', INSTALLER.read_text(encoding="utf-8"), re.M)
    assert found, f"the include defines {name}"
    return found.group(1).replace("$\\n", "\n")


def test_a_real_uninstall_asks_about_the_data_folder_the_app_uses() -> None:
    """Only on a real uninstall: electron-builder runs the installed copy's uninstaller with
    ``--updated`` (and ``/S``) before an update puts the new one in, and the data is what the new
    one opens. Only with somebody there to answer: a silent uninstall keeps it, as every
    update's does. And only when the folder is there, the one ``main.cjs`` makes, read from the
    same variable."""
    body = _lines(_macro("customUnInstall"))
    main = (DESKTOP / "main.cjs").read_text(encoding="utf-8")

    assert body[:2] == ["${IfNot} ${isUpdated}", "${AndIfNot} ${Silent}"]
    assert "process.env.LOCALAPPDATA" in main
    assert 'path.join(localAppData, "TG Sell Automations")' in main
    assert "ReadEnvStr $R2 LOCALAPPDATA" in body
    assert 'StrCpy $R2 "$R2\\TG Sell Automations"' in body
    asked = next(line for line in body if "MessageBox MB_YESNO" in line)
    assert body.index('${If} ${FileExists} "$R2\\*.*"') < body.index(asked)


def test_no_is_the_answer_enter_gives() -> None:
    asked = next(line for line in _lines(_macro("customUnInstall")) if "MB_YESNO" in line)

    assert asked.startswith("${If} ${Cmd} `MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 ")
    assert asked.endswith(" /SD IDNO IDYES`"), "No in a silent run too, should one ever ask"


def test_the_question_names_the_folder_and_what_is_in_it() -> None:
    question = _defined("SABA_CENTER_DELETE_DATA")

    assert "$R2" in question, "the folder itself, as this PC spells it"
    for part in ("database", "vault", "session files", "backups", "logs", "kept sign-in"):
        assert part in question, part
    assert "cannot be brought back" in question
    assert 'MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "${SABA_CENTER_DELETE_DATA}"' in (
        _macro("customUnInstall")
    )


def test_yes_deletes_that_folder_and_says_what_it_could_not() -> None:
    body = _lines(_macro("customUnInstall"))
    asked = next(i for i, line in enumerate(body) if "MB_YESNO" in line)
    otherwise = body.index("${Else}", asked)

    deleting = body[asked + 1 : otherwise]
    assert deleting[0] == 'RMDir /r "$R2"'
    assert deleting[1] == '${If} ${FileExists} "$R2\\*.*"'
    assert "${SABA_CENTER_DATA_NOT_ALL_DELETED}" in deleting[2]
    assert [line for line in body if line.startswith("RMDir")] == ['RMDir /r "$R2"']
    # The folder's own path and nothing above it: no LOCALAPPDATA, no ProgramData.
    assert body.index('${If} $R2 != ""') < body.index('StrCpy $R2 "$R2\\TG Sell Automations"')
    assert "$LOCALAPPDATA" not in _macro("customUnInstall")
    assert "$R2" in _defined("SABA_CENTER_DATA_NOT_ALL_DELETED")


def test_no_says_where_the_data_stays() -> None:
    body = _lines(_macro("customUnInstall"))
    asked = next(i for i, line in enumerate(body) if "MB_YESNO" in line)
    kept = body[body.index("${Else}", asked) + 1]

    assert kept.startswith('MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_KEPT}"')
    told = _defined("SABA_CENTER_DATA_KEPT")
    assert "$R2" in told and "session files" in told


def test_the_registers_it_uses_are_given_back() -> None:
    body = _lines(_macro("customUnInstall"))

    assert body[2:5] == ["Push $R2", "Push $R3", "Push $R4"]
    assert body[-4:] == ["Pop $R4", "Pop $R3", "Pop $R2", "${EndIf}"]


def test_with_another_copy_installed_the_data_is_not_offered() -> None:
    """A copy for all users and one for this Windows user can both be installed: the installer
    leaves the question to the person when the first is there. Both open the same folder, as
    ``main.cjs`` reads it from ``LOCALAPPDATA`` wherever it is installed, and the uninstaller
    removes one of them. Deleting the data then took the database, the vault and the kept
    sign-in from under the copy that stays (install review, second pass). Each copy files where
    it is installed under the same key, in HKCU or HKLM, and its own is removed only after this
    has run; the uninstaller's ``$hasPerUserInstallation`` and ``$hasPerMachineInstallation``
    are narrowed to the one copy it was started for, so the key is read itself."""
    body = _lines(_macro("customUnInstall"))
    main = (DESKTOP / "main.cjs").read_text(encoding="utf-8")
    asked = next(i for i, line in enumerate(body) if "MB_YESNO" in line)
    per_user = 'ReadRegStr $R3 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation'
    per_machine = 'ReadRegStr $R4 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation'
    both = body.index('${If} $R3 != ""')

    found = re.search(r"^function userDataDirectory\(.*?^}$", main, re.S | re.M)
    assert found and "LOCALAPPDATA" in found.group(0), "one folder, wherever the app is"
    assert "exe" not in found.group(0) and "resourcesPath" not in found.group(0)
    assert body.index('${If} ${FileExists} "$R2\\*.*"') < body.index(per_user)
    assert body.index(per_user) < both and body.index(per_machine) < both
    assert body[both + 1] == '${AndIf} $R4 != ""'
    assert body[both + 2] == (
        'MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_STILL_USED}" /SD IDOK'
    )
    assert body[both + 3] == "${Else}"
    assert both + 4 == asked, "the question only when no other copy stays"
    assert "$hasPerUserInstallation" not in _macro("customUnInstall")
    told = _defined("SABA_CENTER_DATA_STILL_USED")
    assert "$R2" in told and "Another copy" in told and "same data" in told


def test_the_installer_speaks_the_app_s_one_language() -> None:
    """electron-builder made an installer in twenty-six languages and let Windows' own choose
    among them, while what this include says, and the app itself, are English only. On a German
    Windows the installer's own lines were German, and the box beside them, about closing the
    app, was English (install review, second pass). One language, on purpose: the app's."""
    nsis = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["build"]["nsis"]
    page = (ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")

    assert nsis["multiLanguageInstaller"] is False
    assert "installerLanguages" not in nsis
    assert '<html lang="en"' in page


def test_the_guide_says_what_the_uninstaller_asks() -> None:
    """The guide said the folder "is not removed by the uninstaller", and named
    ``deleteAppDataOnUninstall`` as though it could change that. It stays off: it deletes
    ``%APPDATA%`` folders the app does not use, and would do it on every uninstall without
    asking."""
    nsis = json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["build"]["nsis"]
    guide = " ".join((ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8").split())
    question = _defined("SABA_CENTER_DELETE_DATA").split("\n")[0]

    assert nsis["deleteAppDataOnUninstall"] is False
    assert "is not removed by the uninstaller" not in guide
    assert f"*{question.replace('${PRODUCT_NAME}', 'Saba Center')}*" in guide
    assert "`deleteAppDataOnUninstall` stays off" in guide
