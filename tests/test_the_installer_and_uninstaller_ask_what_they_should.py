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

**Which folder, and how many** (**D253**). The data folder was renamed in 0.2.4 (D251), so two
names can be there. The question was about whichever of them *was there*, the new name first,
and a Yes deleted the other as well with nothing said of it; with the program itself installed
into ``%LOCALAPPDATA%\\Saba Center`` that asked about the program's folder and deleted the data
under the old name unnamed. The data folder is now the one that holds the database, as the app
itself chooses, and when both folders are there both are named: in the question, in what is
said when they are kept, and in what could not be deleted.

**Never the program's own folder** (**D253**). The installer puts the program in a folder of the
product's name inside the one a person chooses, and since 0.2.4 that is the data folder's own
name: ``%LOCALAPPDATA%`` chosen, the program's folder *is* ``%LOCALAPPDATA%\\Saba Center``.
An update and an uninstall both empty the program's folder, whole. So neither starts on a
folder that holds the database, and the uninstaller's question never takes the program's own
folder for data.

The installer cannot run on CI's Linux, so what it does is read from the include, as the other
installer tests read it. NSIS's compiler can, and compiles the include in both of
electron-builder's passes (install review, second round): matched as text alone, a mistake in it
was first found by a tag's build. And since D253 the uninstaller's macro is walked, line by
line, over real folders (``_TheUninstaller``): a register taken for another, or a branch the
wrong way round, reads well and deletes the wrong folder.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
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


def _questions() -> list[str]:
    """Each line of the uninstaller's macro that asks Yes or No: one for one folder, one for two."""
    return [line for line in _lines(_macro("customUnInstall")) if "MessageBox MB_YESNO" in line]


def test_a_real_uninstall_asks_about_the_data_folder_the_app_uses() -> None:
    """Only on a real uninstall: electron-builder runs the installed copy's uninstaller with
    ``--updated`` (and ``/S``) before an update puts the new one in, and the data is what the new
    one opens. Only with somebody there to answer: a silent uninstall keeps it, as every
    update's does. And only when the folder is there, the one ``main.cjs`` makes, read from the
    same variable."""
    body = _lines(_macro("customUnInstall"))
    main = (DESKTOP / "main.cjs").read_text(encoding="utf-8")
    silent = body.index("${ElseIfNot} ${Silent}")

    assert body[0] == "${IfNot} ${isUpdated}" and body[-1] == "${EndIf}"
    assert len(_questions()) == 2, "for one folder, and for two"
    assert all(body.index(asked) > silent for asked in _questions())
    assert body.count("${ElseIfNot} ${Silent}") == 1
    assert "process.env.LOCALAPPDATA" in main
    assert "dataFolder(localAppData)" in main
    names = (DESKTOP / "datafolder.cjs").read_text(encoding="utf-8")
    assert 'const NAME = "Saba Center";' in names
    assert 'const NAME_BEFORE = "TG Sell Automations";' in names
    assert "ReadEnvStr $R2 LOCALAPPDATA" in body
    new = body.index('StrCpy $R2 "$R2\\Saba Center"')
    assert body.index('StrCpy $R5 "$R2\\TG Sell Automations"') == new - 1
    assert body.index('${AndIf} ${FileExists} "$R2\\*.*"') < body.index(_questions()[0])


def test_the_data_folder_is_the_one_that_holds_the_database() -> None:
    """Not the one that is there (D253). The new name's when it holds the database, or when
    neither does and it is there; else the name it had until 0.2.4, where the data still is
    while no copy that moves it has been started. The database is the file the app itself
    looks for when it chooses between the two (``datafolder.cjs``, ``DATABASE``)."""
    body = _lines(_macro("customUnInstall"))
    names = (DESKTOP / "datafolder.cjs").read_text(encoding="utf-8")
    new = body.index('StrCpy $R2 "$R2\\Saba Center"')

    assert 'const DATABASE = path.join("data", "app.db");' in names
    assert body[new + 1 : new + 19] == [
        '${IfNot} ${FileExists} "$R2\\data\\app.db"',
        '${If} ${FileExists} "$R5\\data\\app.db"',
        "!insertmacro sabaCenterTheOldNameHoldsTheData",
        '${ElseIfNot} ${FileExists} "$R2\\*.*"',
        "!insertmacro sabaCenterTheOldNameHoldsTheData",
        "${EndIf}",
        "${EndIf}",
        # The other folder is named, and deleted, only when it is there, and never when it is
        # the folder the program itself is installed in.
        '${IfNot} ${FileExists} "$R5\\*.*"',
        'StrCpy $R5 ""',
        "${ElseIf} $R5 == $INSTDIR",
        'StrCpy $R5 ""',
        "${EndIf}",
        "${If} $R2 == $INSTDIR",
        "StrCpy $R2 $R5",
        'StrCpy $R5 ""',
        "${EndIf}",
        # And with no folder left to ask about, nothing is asked and nothing deleted.
        '${If} $R2 != ""',
        '${AndIf} ${FileExists} "$R2\\*.*"',
    ]
    assert _lines(_macro("sabaCenterTheOldNameHoldsTheData")) == [
        "StrCpy $R3 $R2",
        "StrCpy $R2 $R5",
        "StrCpy $R5 $R3",
    ]
    # $R3 is free for that: the registry is read into it only afterwards.
    assert new < body.index('ReadRegStr $R3 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation')


def test_no_is_the_answer_enter_gives() -> None:
    for asked in _questions():
        assert asked.startswith("${If} ${Cmd} `MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 ")
        assert asked.endswith(" /SD IDNO IDYES`"), "No in a silent run too, should one ever ask"


def test_the_question_names_the_folder_and_what_is_in_it() -> None:
    question = _defined("SABA_CENTER_DELETE_DATA")
    of_both = _defined("SABA_CENTER_DELETE_BOTH")

    assert "$R2" in question, "the folder itself, as this PC spells it"
    assert "$R5" not in question
    for part in ("database", "vault", "session files", "backups", "logs", "kept sign-in"):
        assert part in question, part
        assert part in of_both, part
    assert "cannot be brought back" in question and "cannot be brought back" in of_both
    # Two folders: both by their own paths, the data folder first, and that Yes deletes both.
    assert "\n$R2\n$R5\n" in of_both
    assert "Yes deletes both" in of_both
    assert of_both.split("\n")[0] == question.split("\n")[0], "the same question"
    asked = _macro("customUnInstall")
    for name in ("SABA_CENTER_DELETE_DATA", "SABA_CENTER_DELETE_BOTH"):
        assert f'MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "${{{name}}}"' in asked
    # Which of the two is asked is whether the other folder is there.
    body = _lines(asked)
    one, two = (body.index(line) for line in _questions())
    assert body[one - 1] == '${If} $R5 == ""'
    assert body[two - 1] == "${Else}"


def test_yes_deletes_that_folder_and_says_what_it_could_not() -> None:
    body = _lines(_macro("customUnInstall"))
    deleting = _lines(_macro("sabaCenterDeleteData"))

    for asked in _questions():
        at = body.index(asked)
        assert body[at + 1 : body.index("${Else}", at)] == ["!insertmacro sabaCenterDeleteData"]
    # That folder, and the one under the app's other name when both are there: a folder a
    # person put back holds session files too. Nothing else is ever deleted.
    assert [line for line in body + deleting if line.startswith("RMDir")] == [
        'RMDir /r "$R2"',
        'RMDir /r "$R5"',
    ]
    other = deleting.index('RMDir /r "$R5"')
    assert deleting[other - 1] == '${If} $R5 != ""', "never RMDir of nothing"
    # What is left of either is said by its own path, in one box.
    assert deleting[0] == 'StrCpy $R3 ""'
    assert deleting[1:5] == [
        'RMDir /r "$R2"',
        '${If} ${FileExists} "$R2\\*.*"',
        'StrCpy $R3 "$R2"',
        "${EndIf}",
    ]
    assert deleting[other + 1] == '${If} ${FileExists} "$R5\\*.*"'
    assert 'StrCpy $R3 "$R3$R5"' in deleting
    assert deleting[-3:] == [
        '${If} $R3 != ""',
        'MessageBox MB_OK|MB_ICONEXCLAMATION "${SABA_CENTER_DATA_NOT_ALL_DELETED}" /SD IDOK',
        "${EndIf}",
    ]
    assert "$R3" in _defined("SABA_CENTER_DATA_NOT_ALL_DELETED")
    # The folders' own paths and nothing above them: no LOCALAPPDATA, no ProgramData.
    assert body.index('${If} $R2 != ""') < body.index('StrCpy $R5 "$R2\\TG Sell Automations"')
    assert body.index('${If} $R2 != ""') < body.index('StrCpy $R2 "$R2\\Saba Center"')
    saved = [line for line in body if line.startswith(("Push", "Pop"))]
    assert saved[:4] == ["Push $R2", "Push $R3", "Push $R4", "Push $R5"]
    assert saved[4:] == ["Pop $R5", "Pop $R4", "Pop $R3", "Pop $R2"]
    assert "$LOCALAPPDATA" not in _macro("customUnInstall") + _macro("sabaCenterDeleteData")


def test_no_says_where_the_data_stays() -> None:
    body = _lines(_macro("customUnInstall"))
    kept = [body[body.index("${Else}", body.index(asked)) + 1] for asked in _questions()]

    assert kept == [
        'MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_KEPT}" /SD IDOK',
        'MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_BOTH_KEPT}" /SD IDOK',
    ]
    told = _defined("SABA_CENTER_DATA_KEPT")
    assert "$R2" in told and "$R5" not in told and "session files" in told
    of_both = _defined("SABA_CENTER_BOTH_KEPT")
    assert ":\n$R2\n$R5\n" in of_both and "session files" in of_both
    assert "delete both folders" in of_both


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
    asked = min(body.index(line) for line in _questions())
    per_user = 'ReadRegStr $R3 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation'
    per_machine = 'ReadRegStr $R4 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation'
    both = body.index('${If} $R3 != ""')

    found = re.search(r"^function userDataDirectory\(.*?^}$", main, re.S | re.M)
    assert found and "LOCALAPPDATA" in found.group(0), "one folder, wherever the app is"
    assert "exe" not in found.group(0) and "resourcesPath" not in found.group(0)
    assert body.index('${AndIf} ${FileExists} "$R2\\*.*"') < body.index(per_user)
    assert body.index(per_user) < both and body.index(per_machine) < both
    assert body[both + 1] == '${AndIf} $R4 != ""'
    assert body[both + 2] == (
        'MessageBox MB_OK|MB_ICONINFORMATION "${SABA_CENTER_DATA_STILL_USED}" /SD IDOK'
    )
    assert body[both + 3] == "${ElseIf} ${isDeleteAppData}", "nor deleted, though it was asked"
    assert body.index("${ElseIfNot} ${Silent}") < asked, "the question only after both"
    assert body[body.index("${ElseIfNot} ${Silent}") + 1] == '${If} $R5 == ""'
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


# ------------------------------------------------- the uninstaller's macro, walked as NSIS runs it

NEW, OLD = "Saba Center", "TG Sell Automations"


def _defined_for(name: str, *, uninstaller: bool) -> str:
    """A string the include defines one way for the uninstaller and another for the installer
    (``!ifdef BUILD_UNINSTALLER``), as it is written there."""
    source = INSTALLER.read_text(encoding="utf-8")
    halves = re.finditer(
        r"^!ifdef BUILD_UNINSTALLER$(.*?)^!else$(.*?)^!endif$", source, re.S | re.M
    )
    for both in halves:
        found = re.search(rf'^\s*!define {name} "(.*)"$', both.group(1 if uninstaller else 2), re.M)
        if found:
            return found.group(1)
    raise AssertionError(f"the include defines {name} for both passes")


class _Stopped(Exception):
    """``Quit``: nothing after it runs."""


@dataclass
class _TheUninstaller:
    """What the include has the uninstaller do, walked line by line over real folders: the check
    electron-builder makes first of all (as far as it is the include's own: that the data is not
    in the program's folder), and then ``customUnInstall`` with the macros it inserts. With
    ``installing``, the installer's pass instead, which makes the same check first and has no
    ``customUnInstall``.

    Not NSIS. It knows the few statements those macros are written in, each as NSIS means it,
    and stops at any line it does not know: the include cannot grow past what is walked here
    without this being taught it first. What NSIS does with them is ordinary: ``${If}`` runs the
    first branch whose condition holds; ``==`` compares without regard to case; ``${FileExists}
    "folder\\*.*"`` is whether the folder is there; a message box with ``/SD`` is not shown in a
    silent run, which takes its ``/SD`` answer; ``Quit`` ends everything. And it touches nothing
    outside the test's ``%LOCALAPPDATA%``: a path that is empty, or anywhere else, fails the test.
    """

    local: Path
    """``%LOCALAPPDATA%``, a folder of the test's."""
    installed_in: Path | None = None
    """The folder the program is installed in, ``$INSTDIR``: ``Programs\\Saba Center`` under
    ``%LOCALAPPDATA%``, where the installer puts it, unless the test says another."""
    installing: bool = False
    stopped: bool = False
    """Whether it ended at a ``Quit``."""
    updated: bool = False
    silent: bool = False
    delete_app_data: bool = False
    answer: str = "No"
    """What the person clicks when asked Yes or No. Enter gives No."""
    copies: tuple[str, ...] = ("HKCU",)
    """Where a copy of the app is filed as installed: this one alone, unless another is too."""
    held: tuple[Path, ...] = ()
    """Folders a program still has a file open in: asked to delete one, NSIS leaves it there."""
    asked: list[tuple[str, str]] = field(default_factory=list)
    """Each Yes-or-No question shown: its flags, and its words as the person reads them."""
    said: list[tuple[str, str]] = field(default_factory=list)
    """Each box shown that only says something."""
    deleted: list[Path] = field(default_factory=list)
    """Each folder ``RMDir /r`` was given, in order."""

    def run(self) -> _TheUninstaller:
        source = INSTALLER.read_text(encoding="utf-8")
        self._defines = {"PRODUCT_NAME": "Saba Center"}
        self._defines.update(re.findall(r'^!define (SABA_CENTER_\w+) "(.*)"$', source, re.M))
        self._defines["SABA_CENTER_DATA_IS_HERE"] = _defined_for(
            "SABA_CENTER_DATA_IS_HERE", uninstaller=not self.installing
        )
        # What the registers held before, which is the uninstaller's own, and is put back.
        self._registers = {f"R{n}": f"electron-builder's own $R{n}" for n in range(10)}
        program = self.installed_in or self.local / "Programs" / NEW
        self._registers["INSTDIR"] = _shown(program, under=self.local)
        before = dict(self._registers)
        self._stack: list[str] = []
        try:
            self._run(_lines(_macro("sabaCenterDataIsNotHere")))
            if not self.installing:
                self._run(_lines(_macro("customUnInstall")))
        except _Stopped:
            self.stopped = True
            return self
        assert self._stack == [], "everything pushed was popped"
        assert self._registers == before, "every register it used holds what it held"
        return self

    # ------------------------------------------------------------------ what a line means

    def _words(self, raw: str) -> str:
        """A string as NSIS reads it where it is used: its defines, its new lines, its registers."""
        for _ in range(3):
            raw = re.sub(r"\$\{(\w+)\}", lambda name: self._defines[name.group(1)], raw)
        raw = raw.replace("$\\n", "\n")
        return re.sub(r"\$(R\d|INSTDIR)", lambda name: self._registers[name.group(1)], raw)

    def _value(self, written: str) -> str:
        if re.fullmatch(r'".*"', written):
            return self._words(written[1:-1])
        if re.fullmatch(r"\$(R\d|INSTDIR)", written):
            return self._registers[written[1:]]
        raise AssertionError(f"a value this walk does not know: {written}")

    def _on_disk(self, shown: str) -> Path:
        folder = Path(shown.replace("\\", "/"))
        assert folder.is_absolute() and self.local in folder.parents, (
            f"the include reached outside %LOCALAPPDATA%, or for a path that is none: {shown!r}"
        )
        return folder

    def _is_there(self, shown: str) -> bool:
        if shown.endswith("\\*.*"):
            return self._on_disk(shown[: -len("\\*.*")]).is_dir()
        return self._on_disk(shown).exists()

    def _holds(self, condition: str) -> bool:
        if condition == "${isUpdated}":
            return self.updated
        if condition == "${isDeleteAppData}":
            return self.delete_app_data
        if condition == "${Silent}":
            return self.silent
        if found := re.fullmatch(r'\$\{FileExists\} "(.*)"', condition):
            return self._is_there(self._words(found.group(1)))
        if found := re.fullmatch(r'\$\{Cmd\} `MessageBox (\S+) "(.*)" /SD IDNO IDYES`', condition):
            if self.silent:
                return False
            self.asked.append((found.group(1), self._words(found.group(2))))
            return self.answer == "Yes"
        if found := re.fullmatch(r"(\S+) (==|!=) (\S+)", condition):
            same = self._value(found.group(1)).casefold() == self._value(found.group(3)).casefold()
            return same if found.group(2) == "==" else not same
        raise AssertionError(f"a condition this walk does not know: {condition}")

    def _do(self, line: str) -> None:
        if found := re.fullmatch(r"Push \$(R\d)", line):
            self._stack.append(self._registers[found.group(1)])
        elif found := re.fullmatch(r"Pop \$(R\d)", line):
            self._registers[found.group(1)] = self._stack.pop()
        elif line == "ReadEnvStr $R2 LOCALAPPDATA":
            self._registers["R2"] = str(self.local)
        elif found := re.fullmatch(r"StrCpy \$(R\d) (\S.*)", line):
            self._registers[found.group(1)] = self._value(found.group(2))
        elif found := re.fullmatch(
            r'ReadRegStr \$(R\d) (HKCU|HKLM) "\$\{INSTALL_REGISTRY_KEY\}" InstallLocation', line
        ):
            filed = found.group(2) in self.copies
            self._registers[found.group(1)] = self._registers["INSTDIR"] if filed else ""
        elif found := re.fullmatch(r'RMDir /r "(.*)"', line):
            folder = self._on_disk(self._words(found.group(1)))
            self.deleted.append(folder)
            if folder not in self.held:
                shutil.rmtree(folder, ignore_errors=True)
        elif found := re.fullmatch(r'MessageBox (\S+) "(.*)" /SD IDOK', line):
            if not self.silent:
                self.said.append((found.group(1), self._words(found.group(2))))
        elif found := re.fullmatch(r"!insertmacro (\w+)", line):
            self._run(_lines(_macro(found.group(1))))
        elif line == "Quit":
            raise _Stopped
        else:
            raise AssertionError(f"a line this walk does not know: {line}")

    # ------------------------------------------------------------------ ${If} ... ${EndIf}

    def _run(self, lines: list[str]) -> None:
        at = 0
        while at < len(lines):
            if lines[at].startswith(("${If} ", "${IfNot} ")):
                at = self._if(lines, at)
            else:
                self._do(lines[at])
                at += 1

    def _if(self, lines: list[str], at: int) -> int:
        """One ``${If}`` to its ``${EndIf}``: the first branch whose conditions hold is run.
        Answers where the line after it is."""
        branches: list[tuple[list[str] | None, list[str]]] = []
        conditions: list[str] | None = [lines[at]]
        at += 1
        while lines[at].startswith(("${AndIf} ", "${AndIfNot} ")):
            conditions.append(lines[at])
            at += 1
        body: list[str] = []
        inside = 0
        while True:
            line = lines[at]
            at += 1
            if inside == 0 and line == "${EndIf}":
                branches.append((conditions, body))
                break
            if inside == 0 and line.startswith(("${ElseIf} ", "${ElseIfNot} ")):
                branches.append((conditions, body))
                conditions, body = [line], []
            elif inside == 0 and line == "${Else}":
                branches.append((conditions, body))
                conditions, body = None, []
            else:
                if line.startswith(("${If} ", "${IfNot} ")):
                    inside += 1
                elif line == "${EndIf}":
                    inside -= 1
                body.append(line)
        for conditions, body in branches:
            if conditions is None or all(self._one(condition) for condition in conditions):
                self._run(body)
                break
        return at

    def _one(self, line: str) -> bool:
        word, _, condition = line.partition(" ")
        if word in ("${If}", "${AndIf}", "${ElseIf}"):
            return self._holds(condition)
        if word in ("${IfNot}", "${AndIfNot}", "${ElseIfNot}"):
            return not self._holds(condition)
        raise AssertionError(f"a branch this walk does not know: {line}")


def _a_folder(local: Path, name: str, holding: str | None) -> Path:
    """One of the two folders, as asked: ``None`` for not there, ``"data"`` for one that holds
    the database and a session file, ``"files"`` for one with files and no database, ``"empty"``."""
    folder = local / name
    if holding is None:
        return folder
    folder.mkdir(parents=True)
    if holding == "data":
        (folder / "data" / "vault" / "15550001111").mkdir(parents=True)
        (folder / "data" / "app.db").write_text("the database")
        (folder / "data" / "vault" / "15550001111" / "credential.enc").write_text("sealed")
    elif holding == "files":
        (folder / "data" / "backups").mkdir(parents=True)
        (folder / "data" / "backups" / "key-20261129-120000.json").write_text("{}")
    return folder


def _shown(folder: Path, *, under: Path | None = None) -> str:
    """A folder as the uninstaller spells it: ``%LOCALAPPDATA%`` as the system gave it, and
    Windows' own separator below that."""
    local = under or folder.parent
    return "\\".join([str(local), *folder.relative_to(local).parts])


@pytest.mark.parametrize(
    ("new", "old", "named"),
    [
        ("data", None, [NEW]),
        (None, "data", [OLD]),
        ("data", "data", [NEW, OLD]),
        # The data is where the database is, whichever name that is: named first.
        ("files", "data", [OLD, NEW]),
        ("empty", "data", [OLD, NEW]),
        ("data", "files", [NEW, OLD]),
        ("data", "empty", [NEW, OLD]),
        # No database anywhere: the new name, as the app would open it.
        ("files", None, [NEW]),
        (None, "files", [OLD]),
        ("files", "files", [NEW, OLD]),
    ],
)
def test_walked_the_question_names_every_folder_a_yes_deletes(tmp_path, new, old, named) -> None:
    """Whatever is there, what is asked about is what goes: each folder by its own path, the
    data folder first, and nothing that is not named."""
    folders = {NEW: _a_folder(tmp_path, NEW, new), OLD: _a_folder(tmp_path, OLD, old)}
    there = [folder for folder in folders.values() if folder.exists()]
    paths = "\n".join(_shown(folders[name]) for name in named)

    kept = _TheUninstaller(tmp_path, answer="No").run()

    ((flags, question),) = kept.asked
    assert flags == "MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2", "No is the answer Enter gives"
    assert question.startswith(f"Also delete Saba Center's data from this PC?\n\n{paths}\n\n")
    assert ("There are two folders" in question) is (len(named) == 2), "in the words for as many"
    assert kept.deleted == [] and all(folder.exists() for folder in there)
    ((_, told),) = kept.said
    assert told.startswith(f"Saba Center's data was kept, in:\n{paths}\n\n")
    assert ("delete both folders" in told) is (len(named) == 2)

    gone = _TheUninstaller(tmp_path, answer="Yes").run()

    assert [text for _, text in gone.asked] == [question], "the same question"
    assert gone.deleted == [folders[name] for name in named]
    assert not any(folder.exists() for folder in there), "what was named is gone"
    assert gone.said == [], "and nothing is left to say"
    assert sorted(path.name for path in tmp_path.iterdir()) == [], "nothing else was there"


def test_walked_with_no_folder_there_nothing_is_asked(tmp_path) -> None:
    walked = _TheUninstaller(tmp_path, answer="Yes").run()

    assert (walked.asked, walked.said, walked.deleted) == ([], [], [])


def test_walked_two_folders_are_told_apart_from_one(tmp_path) -> None:
    """One folder is asked about as it always was. Two are asked about in words of their own:
    which is the one in use, and that a Yes deletes both."""
    one = tmp_path / "one"
    _a_folder(one, NEW, "data")
    two = tmp_path / "two"
    _a_folder(two, NEW, "data")
    _a_folder(two, OLD, "data")

    ((_, of_one),) = _TheUninstaller(one).run().asked
    ((_, of_two),) = _TheUninstaller(two).run().asked

    assert "That folder holds the database" in of_one and "two folders" not in of_one
    assert "There are two folders: the one Saba Center uses, named first" in of_two
    assert "Yes deletes both." in of_two
    for box in (of_one, of_two):
        assert "${" not in box and "$R" not in box, "nothing left for NSIS to fill in"
        assert len(box) < 900, "well inside the 1024 characters NSIS gives a string"


def test_walked_neither_folder_is_touched_on_an_update_or_a_silent_uninstall(tmp_path) -> None:
    """An update runs the installed copy's uninstaller with ``--updated``, and the data is what
    the new one opens. A silent uninstall has nobody to ask."""
    folders = [_a_folder(tmp_path, NEW, "data"), _a_folder(tmp_path, OLD, "data")]

    for walked in (
        _TheUninstaller(tmp_path, updated=True, silent=True, answer="Yes").run(),
        _TheUninstaller(tmp_path, updated=True, delete_app_data=True, answer="Yes").run(),
        _TheUninstaller(tmp_path, silent=True, answer="Yes").run(),
    ):
        assert (walked.asked, walked.said, walked.deleted) == ([], [], [])
    assert all((folder / "data" / "app.db").read_text() == "the database" for folder in folders)


@pytest.mark.parametrize("silent", [True, False], ids=["silent", "with somebody there"])
def test_walked_the_flag_deletes_both_folders_without_asking(tmp_path, silent) -> None:
    folders = [_a_folder(tmp_path, NEW, "data"), _a_folder(tmp_path, OLD, "data")]

    walked = _TheUninstaller(tmp_path, silent=silent, delete_app_data=True).run()

    assert walked.asked == [] and walked.said == []
    assert walked.deleted == folders
    assert not any(folder.exists() for folder in folders)


def test_walked_with_another_copy_installed_nothing_is_deleted_whatever_is_asked(tmp_path) -> None:
    folders = [_a_folder(tmp_path, NEW, "data"), _a_folder(tmp_path, OLD, "data")]

    for walked in (
        _TheUninstaller(tmp_path, copies=("HKCU", "HKLM"), answer="Yes").run(),
        _TheUninstaller(tmp_path, copies=("HKCU", "HKLM"), delete_app_data=True).run(),
    ):
        assert walked.asked == [] and walked.deleted == []
        ((_, told),) = walked.said
        assert told.startswith(f"Saba Center's data was kept, in:\n{_shown(folders[0])}\n\n")
        assert "Another copy of Saba Center is still installed" in told
    assert all(folder.exists() for folder in folders)


@pytest.mark.parametrize(
    "open_in",
    [(NEW,), (OLD,), (NEW, OLD)],
    ids=["the data folder", "the other folder", "both"],
)
def test_walked_what_could_not_be_deleted_is_said_by_its_own_path(tmp_path, open_in) -> None:
    folders = {NEW: _a_folder(tmp_path, NEW, "data"), OLD: _a_folder(tmp_path, OLD, "data")}
    held = tuple(folders[name] for name in open_in)

    walked = _TheUninstaller(tmp_path, answer="Yes", held=held).run()

    assert walked.deleted == [folders[NEW], folders[OLD]], "both were tried"
    ((flags, told),) = walked.said
    assert flags == "MB_OK|MB_ICONEXCLAMATION"
    left = "\n".join(_shown(folder) for folder in held)
    assert told.startswith(f"Some of Saba Center's data could not be deleted:\n{left}\n\n")
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(open_in)


def test_walked_only_the_two_folders_are_ever_deleted(tmp_path) -> None:
    """Whatever else is beside them under ``%LOCALAPPDATA%``, the installed program among it."""
    _a_folder(tmp_path, NEW, "data")
    _a_folder(tmp_path, OLD, "data")
    (tmp_path / "Programs" / NEW).mkdir(parents=True)
    (tmp_path / "Programs" / NEW / "Saba Center.exe").write_text("the program")
    (tmp_path / "TG Sell Automations-old").mkdir()

    walked = _TheUninstaller(tmp_path, delete_app_data=True).run()

    assert walked.deleted == [tmp_path / NEW, tmp_path / OLD]
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "Programs",
        "TG Sell Automations-old",
    ]
    assert (tmp_path / "Programs" / NEW / "Saba Center.exe").exists()


# ------------------------------------------- the program's own folder is never the data folder


def _the_program_in(folder: Path) -> Path:
    """A folder as the installer leaves one: the program and its resources."""
    (folder / "resources" / "backend").mkdir(parents=True, exist_ok=True)
    (folder / "Saba Center.exe").write_text("the program")
    return folder


def test_neither_starts_on_a_folder_that_holds_the_data() -> None:
    """The check electron-builder's install section and its uninstaller make before anything
    else (``CHECK_APP_RUNNING``, which is this include's ``customCheckAppRunning``) begins with
    it: a database in the folder to install into, or to uninstall from, and nothing is put in or
    taken out. Unless ``--delete-app-data`` asks for the data to go."""
    first = _lines(_macro("customCheckAppRunning"))[0]
    check = _lines(_macro("sabaCenterDataIsNotHere"))

    assert first == "!insertmacro sabaCenterDataIsNotHere"
    assert check == [
        '${If} ${FileExists} "$INSTDIR\\data\\app.db"',
        "${AndIfNot} ${isDeleteAppData}",
        'MessageBox MB_OK|MB_ICONSTOP "${SABA_CENTER_DATA_IS_HERE}" /SD IDOK',
        "Quit",
        "${EndIf}",
    ]
    names = (DESKTOP / "datafolder.cjs").read_text(encoding="utf-8")
    assert 'const DATABASE = path.join("data", "app.db");' in names, "the file the app looks for"
    assert "isTheSameFolder(program, now) && !holdsADatabase(now)" in names, "the app's own half"
    for uninstaller in (True, False):
        said = _defined_for("SABA_CENTER_DATA_IS_HERE", uninstaller=uninstaller)
        assert "$INSTDIR" in said and "Nothing was changed." in said


def test_walked_the_installer_stops_before_it_installs_into_the_data_folder(tmp_path) -> None:
    """The folder chosen was ``%LOCALAPPDATA%``, the installer added the product's name, and that
    is the folder the data is in. An update would empty it."""
    data = _a_folder(tmp_path, NEW, "data")

    walked = _TheUninstaller(tmp_path, installing=True, installed_in=data).run()

    assert walked.stopped
    ((flags, told),) = walked.said
    assert flags == "MB_OK|MB_ICONSTOP"
    assert told.startswith(f"Saba Center keeps its data in this folder:\n{_shown(data)}\n\n")
    assert "Nothing was changed." in told and "choose another" in told
    assert walked.deleted == [] and (data / "data" / "app.db").read_text() == "the database"


def test_walked_the_installer_goes_on_into_any_other_folder(tmp_path) -> None:
    _a_folder(tmp_path, NEW, "data")
    usual = _TheUninstaller(tmp_path, installing=True).run()
    # A copy from before 0.2.4 installed where the data folder now would be: its data is under
    # the old name, and the update that brings 0.2.4 goes on.
    earlier = tmp_path / "earlier"
    _a_folder(earlier, OLD, "data")
    over_it = _TheUninstaller(
        earlier, installing=True, installed_in=_the_program_in(earlier / NEW), updated=True
    ).run()

    for walked in (usual, over_it):
        assert not walked.stopped
        assert (walked.asked, walked.said, walked.deleted) == ([], [], [])


def test_walked_a_silent_update_stops_too_and_says_nothing(tmp_path) -> None:
    data = _the_program_in(_a_folder(tmp_path, NEW, "data"))

    walked = _TheUninstaller(
        tmp_path, installing=True, installed_in=data, updated=True, silent=True
    ).run()

    assert walked.stopped and walked.said == [] and walked.deleted == []
    assert (data / "data" / "app.db").read_text() == "the database"


def test_walked_the_uninstaller_stops_before_it_empties_the_data_folder(tmp_path) -> None:
    """The data inside the program's folder: a No could not keep it, since the program's folder
    goes whole. So nothing is asked, and nothing goes."""
    data = _the_program_in(_a_folder(tmp_path, NEW, "data"))
    other = _a_folder(tmp_path, OLD, "data")

    walked = _TheUninstaller(tmp_path, installed_in=data, answer="Yes").run()

    assert walked.stopped and walked.asked == [] and walked.deleted == []
    ((flags, told),) = walked.said
    assert flags == "MB_OK|MB_ICONSTOP"
    inside = f"{_shown(data)}\\data"
    assert told.startswith(
        f"Saba Center's data is inside the folder the program is installed in:\n{inside}\n\n"
    )
    assert "Move the data folder out of it first" in told
    assert (data / "data" / "app.db").exists() and (other / "data" / "app.db").exists()


def test_walked_the_flag_still_clears_a_pc_whose_data_is_in_the_programs_folder(tmp_path) -> None:
    """``--delete-app-data`` asks for the data to go: the check lets it by, the folder under the
    other name is deleted here, and the program's own goes with the program."""
    data = _the_program_in(_a_folder(tmp_path, NEW, "data"))
    other = _a_folder(tmp_path, OLD, "data")

    walked = _TheUninstaller(tmp_path, installed_in=data, delete_app_data=True, silent=True).run()

    assert not walked.stopped
    assert walked.deleted == [other], "the program's own folder is electron-builder's to remove"
    assert not other.exists()


@pytest.mark.parametrize("answer", ["No", "Yes"])
def test_walked_the_programs_own_folder_is_never_asked_about_as_data(tmp_path, answer) -> None:
    """Installed into ``%LOCALAPPDATA%\\Saba Center`` by a copy from before 0.2.4, with its data
    under the old name. The question was about the program's folder; the data went unnamed."""
    program = _the_program_in(tmp_path / NEW)
    data = _a_folder(tmp_path, OLD, "data")

    walked = _TheUninstaller(tmp_path, installed_in=program, answer=answer).run()

    ((_, question),) = walked.asked
    assert question.startswith(
        f"Also delete Saba Center's data from this PC?\n\n{_shown(data)}\n\nThat folder holds"
    )
    assert _shown(program) not in question
    if answer == "Yes":
        assert walked.deleted == [data] and not data.exists()
        assert walked.said == []
    else:
        assert walked.deleted == [] and (data / "data" / "app.db").exists()
        ((_, told),) = walked.said
        assert told.startswith(f"Saba Center's data was kept, in:\n{_shown(data)}\n\n")
        assert _shown(program) not in told
    assert (program / "Saba Center.exe").exists(), "the program is not this macro's to remove"


def test_walked_with_only_the_programs_own_folder_there_nothing_is_asked(tmp_path) -> None:
    program = _the_program_in(tmp_path / NEW)

    walked = _TheUninstaller(tmp_path, installed_in=program, delete_app_data=True).run()

    assert (walked.asked, walked.said, walked.deleted) == ([], [], [])
    assert (program / "Saba Center.exe").exists()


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
    not ELECTRON_BUILDER.is_dir() and not os.environ.get("TGSELL_NEEDS_ELECTRON_BUILDER"),
    reason="electron-builder is not installed here (desktop: npm ci)",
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
