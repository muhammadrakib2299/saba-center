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
``%APPDATA%\\tg-sell-automations-desktop``, never ``%LOCALAPPDATA%\\Saba Center``, where
all of it is. A real uninstall now asks, with No as the answer Enter gives, and says where the
data stays when it is kept; an update and a silent uninstall keep it without a word, as before,
and an uninstall run with electron-builder's ``--delete-app-data`` deletes it without asking.
While another copy stays installed, for all users or for this one, it is not offered at all:
both copies open the same folder.

The installer cannot run on CI's Linux, so what it does is read from the include, as the other
installer tests read it. NSIS's compiler can, and compiles the include in both of
electron-builder's passes (install review, second round): matched as text alone, a mistake in it
was first found by a tag's build.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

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
    guide = " ".join((ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8").split())

    assert body[0] == "!ifndef BUILD_UNINSTALLER" and body[-1] == "!endif"
    assert "StrCpy $isForceMachineInstall" not in "\n".join(body)
    assert body.index('${If} $hasPerMachineInstallation == "0"') < body.index(
        'StrCpy $isForceCurrentInstall "1"'
    )
    # The page is shown with that copy chosen, and *Only for me* still puts a second beside it:
    # the guide said that copy is replaced rather than a second one put beside it.
    assert "with that copy chosen" in guide
    assert "*Only for me* would put a second copy beside it" in guide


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
    asked = next(line for line in body if "MessageBox MB_YESNO" in line)

    assert body[0] == "${IfNot} ${isUpdated}" and body[-1] == "${EndIf}"
    assert body[body.index(asked) - 1] == "${ElseIfNot} ${Silent}"
    assert "process.env.LOCALAPPDATA" in main
    assert "dataFolder(localAppData)" in main
    names = (DESKTOP / "datafolder.cjs").read_text(encoding="utf-8")
    assert 'const NAME = "Saba Center";' in names
    assert 'const NAME_BEFORE = "TG Sell Automations";' in names
    assert "ReadEnvStr $R2 LOCALAPPDATA" in body
    # The folder the app uses; the name it had until 0.2.4 only while that is where the data
    # still is: a copy that has not been started since the update that moves it.
    new = body.index('StrCpy $R2 "$R2\\Saba Center"')
    assert body.index('StrCpy $R5 "$R2\\TG Sell Automations"') == new - 1
    assert body[new + 1 : new + 4] == [
        '${IfNot} ${FileExists} "$R2\\*.*"',
        "StrCpy $R2 $R5",
        "${EndIf}",
    ]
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
    deleting = _lines(_macro("sabaCenterDeleteData"))

    assert body[asked + 1 : otherwise] == ["!insertmacro sabaCenterDeleteData"]
    assert deleting[0] == 'RMDir /r "$R2"'
    assert deleting[1] == '${If} ${FileExists} "$R2\\*.*"'
    assert "${SABA_CENTER_DATA_NOT_ALL_DELETED}" in deleting[2]
    # That folder, and the one under the name before it when both are there: a folder a person
    # put back holds session files too. Nothing else is ever deleted.
    assert [line for line in body + deleting if line.startswith("RMDir")] == [
        'RMDir /r "$R2"',
        'RMDir /r "$R5"',
    ]
    old = deleting.index('RMDir /r "$R5"')
    assert deleting[old - 2 : old] == ["${If} $R5 != $R2", '${AndIf} ${FileExists} "$R5\\*.*"']
    # The folders' own paths and nothing above them: no LOCALAPPDATA, no ProgramData.
    assert body.index('${If} $R2 != ""') < body.index('StrCpy $R5 "$R2\\TG Sell Automations"')
    assert body.index('${If} $R2 != ""') < body.index('StrCpy $R2 "$R2\\Saba Center"')
    saved = [line for line in body if line.startswith(("Push", "Pop"))]
    assert saved[:4] == ["Push $R2", "Push $R3", "Push $R4", "Push $R5"]
    assert saved[4:] == ["Pop $R5", "Pop $R4", "Pop $R3", "Pop $R2"]
    assert "$LOCALAPPDATA" not in _macro("customUnInstall") + _macro("sabaCenterDeleteData")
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

    assert body[1:4] == ["Push $R2", "Push $R3", "Push $R4"]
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
    assert body[both + 3] == "${ElseIf} ${isDeleteAppData}", "nor deleted, though it was asked"
    assert body.index("${ElseIfNot} ${Silent}") + 1 == asked, "the question only after both"
    assert "$hasPerUserInstallation" not in _macro("customUnInstall")
    told = _defined("SABA_CENTER_DATA_STILL_USED")
    assert "$R2" in told and "Another copy" in told and "same data" in told


def test_a_scripted_uninstall_can_delete_the_data_as_electron_builder_s_flag_says() -> None:
    """``--delete-app-data`` is electron-builder's word for deleting the app's data in a
    scripted uninstall, ``"Uninstall Saba Center.exe" /S --delete-app-data``. The uninstaller
    passed over every silent run before reading it, so a PC handed on could not be cleared
    without somebody at it: the flag deleted ``%APPDATA%`` folders the app does not use, and the
    database and the vault stayed (install review, second round). Given, the folder is deleted
    without asking, silent or not, unless another copy stays installed and opens it: then it is
    kept, as when the question is not asked. Never on an update, which passes ``--updated``; an
    installer run with the flag passes it in its place to the uninstaller of the copy it
    replaces (electron-builder's ``installUtil.nsh``), so it installs on no data."""
    body = _lines(_macro("customUnInstall"))
    both = body.index('${If} $R3 != ""')
    flagged = body.index("${ElseIf} ${isDeleteAppData}")
    guide = " ".join((ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8").split())

    assert body[0] == "${IfNot} ${isUpdated}" and "${Silent}" not in body[0]
    assert both < flagged < body.index("${ElseIfNot} ${Silent}")
    assert body[flagged + 1] == "!insertmacro sabaCenterDeleteData"
    assert "${Silent}" not in "".join(body[: body.index("${ElseIfNot} ${Silent}")])
    assert '"Uninstall Saba Center.exe" /S --delete-app-data' in guide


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


# ------------------------------------------------------------- compiled, as a build compiles it

MAKENSIS = shutil.which("makensis")
ELECTRON_BUILDER = DESKTOP / "node_modules" / "app-builder-lib"

#: electron-builder's script around the include, as far as the include uses it, standing in for
#: it. What electron-builder 26.15.3 defines on makensis's command line comes as ``-D`` (see
#: ``_compile``); its flag conditions are written here as its script generator writes them, ahead
#: of the include, and only the StdUtils plugin under them, which NSIS does not carry, stands in.
#: The rest comes after the include, as electron-builder's own includes bring it: the install
#: key, the variables its install-mode page declares, the closing strings, and its macros for
#: finding and closing the app, by their own names and parameters
#: (``test_the_stand_ins_are_electron_builder_s_own``). Each macro the include defines is put
#: where electron-builder puts it, in each pass: customCheckAppRunning in the install section,
#: and in the uninstaller's un.checkAppRunning; customInstallMode in the install-mode page's
#: function; customUnInstall in the uninstall section, which only the uninstaller has.
_STUB = r"""
Unicode true
OutFile "@OUT@"
RequestExecutionLevel user
!addincludedir "@STUBS@"
!addincludedir "@BUILD@"
!include "LogicLib.nsh"

!define StdUtils.TestParameter "!insertmacro StdUtilsTestParameterStandIn"
!macro StdUtilsTestParameterStandIn _out _name
  StrCpy ${_out} "false"
!macroend

!macro _isUpdated _a _b _t _f
  ${StdUtils.TestParameter} $R9 "updated"
  StrCmp "$R9" "true" `${_t}` `${_f}`
!macroend
!define isUpdated `"" isUpdated ""`

!macro _isDeleteAppData _a _b _t _f
  ${StdUtils.TestParameter} $R9 "delete-app-data"
  StrCmp "$R9" "true" `${_t}` `${_f}`
!macroend
!define isDeleteAppData `"" isDeleteAppData ""`

!include "installer.nsh"

!define INSTALL_REGISTRY_KEY "Software\${APP_GUID}"
LoadLanguageFile "${NSISDIR}\Contrib\Language files\English.nlf"
LangString appClosing ${LANG_ENGLISH} "Closing running ${PRODUCT_NAME}..."
LangString appCannotBeClosed ${LANG_ENGLISH} "${PRODUCT_NAME} cannot be closed."
Var hasPerMachineInstallation
Var isForceCurrentInstall

!macro IS_POWERSHELL_AVAILABLE
  Var /GLOBAL IsPowerShellAvailable
  StrCpy $IsPowerShellAvailable 1
!macroend
!macro FIND_PROCESS _FILE _RETURN
  StrCpy ${_RETURN} 1
!macroend
!macro KILL_PROCESS _FILE _FORCE
  DetailPrint "${_FILE} ${_FORCE}"
!macroend
!macro CHECK_APP_RUNNING
  Var /GLOBAL CmdPath
  Var /GLOBAL PowerShellPath
  StrCpy $CmdPath "$SYSDIR\cmd.exe"
  StrCpy $PowerShellPath "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  !insertmacro customCheckAppRunning
!macroend

!ifndef BUILD_UNINSTALLER
  Function .onInit
    Call installModePre
  FunctionEnd
  Function installModePre
    StrCpy $hasPerMachineInstallation "0"
    StrCpy $isForceCurrentInstall "0"
    !insertmacro customInstallMode
  FunctionEnd
  Section "install"
    !insertmacro CHECK_APP_RUNNING
  SectionEnd
!else
  Section "install"
    WriteUninstaller "$EXEDIR\uninstaller.exe"
  SectionEnd
  Function un.onInit
    Call un.installModePre
  FunctionEnd
  Function un.installModePre
    StrCpy $hasPerMachineInstallation "0"
    StrCpy $isForceCurrentInstall "0"
    !insertmacro customInstallMode
  FunctionEnd
  Function un.checkAppRunning
    !insertmacro CHECK_APP_RUNNING
  FunctionEnd
  Section "un.install"
    Call un.checkAppRunning
    !insertmacro customUnInstall
  SectionEnd
!endif
"""

#: electron-builder's getProcessInfo.nsh, which the include brings in itself, standing in.
_GET_PROCESS_INFO = r"""
!define GetProcessInfo "!insertmacro GetProcessInfo"
!macro GetProcessInfo pid_in pid_out ppid priority name fullname
  StrCpy ${pid_out} ${pid_in}
  StrCpy ${ppid} ""
  StrCpy ${priority} ""
  StrCpy ${name} ""
  StrCpy ${fullname} ""
!macroend
"""


def _compile(folder: Path, *, uninstaller: bool) -> subprocess.CompletedProcess[str]:
    """The stub through makensis as electron-builder runs it: warnings are errors, the script is
    UTF-8, and its names are defined on the command line; the uninstaller's pass with
    ``BUILD_UNINSTALLER``."""
    assert MAKENSIS is not None
    (folder / "getProcessInfo.nsh").write_text(_GET_PROCESS_INFO, encoding="utf-8")
    script = folder / "stub.nsi"
    script.write_text(
        _STUB.replace("@OUT@", str(folder / "stub.exe"))
        .replace("@STUBS@", str(folder))
        .replace("@BUILD@", str(INSTALLER.parent)),
        encoding="utf-8",
    )
    defined = {
        "PRODUCT_NAME": "Saba Center",
        "APP_EXECUTABLE_FILENAME": "Saba Center.exe",
        "APP_GUID": "6ad3b6a0-0000-5000-8000-000000000000",
    }
    if uninstaller:
        defined["BUILD_UNINSTALLER"] = ""
    return subprocess.run(
        [
            MAKENSIS,
            "-WX",
            "-INPUTCHARSET",
            "UTF8",
            "-V2",
            *(f"-D{name}={value}" if value else f"-D{name}" for name, value in defined.items()),
            str(script),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.skipif(
    MAKENSIS is None, reason="makensis is not installed here; CI's server job has it"
)
@pytest.mark.parametrize("uninstaller", [False, True], ids=["installer", "uninstaller"])
def test_makensis_compiles_the_include_in_both_passes(uninstaller: bool, tmp_path: Path) -> None:
    """electron-builder runs makensis twice: once for the uninstaller, with ``BUILD_UNINSTALLER``,
    and once for the installer that carries it, each with ``-WX``. A LogicLib block left open, a
    macro given the wrong number of words, or a variable one pass never uses stopped the tag's
    build there, and nothing before it."""
    compiled = _compile(tmp_path, uninstaller=uninstaller)

    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    assert (tmp_path / "stub.exe").stat().st_size > 0


#: Each name the stub stands in for, as electron-builder's own files have it.
_ELECTRON_BUILDER_S_OWN = {
    "templates/nsis/include/allowOnlyOneInstallerInstance.nsh": (
        "!macro IS_POWERSHELL_AVAILABLE",
        "!macro FIND_PROCESS _FILE _RETURN",
        "!macro KILL_PROCESS _FILE _FORCE",
        "!macro CHECK_APP_RUNNING",
        "!insertmacro customCheckAppRunning",
    ),
    "templates/nsis/include/getProcessInfo.nsh": (
        "!macro GetProcessInfo pid_in pid_out ppid priority name fullname",
    ),
    "templates/nsis/multiUser.nsh": (
        "Var hasPerMachineInstallation",
        '!define /ifndef INSTALL_REGISTRY_KEY "Software\\${APP_GUID}"',
    ),
    "templates/nsis/multiUserUi.nsh": (
        "Var isForceCurrentInstall",
        "!insertmacro customInstallMode",
    ),
    "templates/nsis/uninstaller.nsh": (
        "Function un.checkAppRunning",
        "!insertmacro customUnInstall",
    ),
    "out/targets/nsis/nsisScriptGenerator.js": (
        '$\\{StdUtils.TestParameter} $R9 "${flagName}"',
        'StrCmp "$R9" "true" \\`$\\{_t}\\` \\`$\\{_f}\\`',
    ),
    "out/targets/nsis/NsisTarget.js": (
        '"updated", "force-run", "keep-shortcuts", "no-desktop-shortcut", "delete-app-data"',
        'args.push("-INPUTCHARSET", "UTF8")',
        '["-WX"]',
    ),
}


@pytest.mark.skipif(
    not ELECTRON_BUILDER.is_dir(), reason="electron-builder is not installed here (desktop: npm ci)"
)
def test_the_stand_ins_are_electron_builder_s_own() -> None:
    """Where electron-builder is installed, the stub's names are its own, so that an upgrade that
    renames one is found here as well as by the build."""
    for file, lines in _ELECTRON_BUILDER_S_OWN.items():
        text = (ELECTRON_BUILDER / file).read_text(encoding="utf-8")
        for line in lines:
            assert line in text, f"{file}: {line}"


def test_the_gate_has_the_compiler() -> None:
    """CI's server job installs NSIS before its tests, so the compile above runs at every merge
    rather than skipping."""
    gate = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    names = [step.get("name") for step in gate["jobs"]["server"]["steps"]]
    installed = "NSIS, to compile the installer's include"
    (nsis,) = [step for step in gate["jobs"]["server"]["steps"] if step.get("name") == installed]

    assert "apt-get install" in nsis["run"] and nsis["run"].endswith(" nsis")
    assert names.index(installed) < names.index("Test")
