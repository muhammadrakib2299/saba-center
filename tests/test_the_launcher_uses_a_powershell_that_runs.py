"""The launchers and the tool setup use a PowerShell that runs, and read its answer as a number.

Found on 2026-11-09 on a machine whose Windows PowerShell 5.1 cannot load (*"Loading managed
Windows PowerShell failed with error 80070002"*, exit code -65536) while PowerShell 7 runs:

* ``start.bat status`` said the app was **running** on a machine with nothing listening, because
  ``:probe_port`` read the crash through ``if not errorlevel 1`` — true for every negative code —
  so a click printed *already running*, opened a window onto a dead port and did nothing else.
* The same test would have passed the Node archive's digest and a downloaded installer's
  signature without checking either, and reported the Administrator hand-off as done without a
  window to hand off to.
* ``tools_setup._signed_by`` would have refused every signed tool as *not validly signed
  (Windows did not say)*.
* A line of the header comment had been cut at a ``\\n`` and ran as the command ``ode``.
* Any ``node`` on the machine was accepted, while Vite 8 builds only on 20.19+ or 22.12+.

The batch files are read, as the launcher tests do: cmd.exe is not something CI's Linux runner
can run. The Python half is exercised with the machine faked.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

from app.server import tools_setup
from app.server.infra import shell

ROOT = Path(__file__).resolve().parents[1]
START_BAT = ROOT / "start.bat"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _section(text: str, label: str) -> str:
    match = re.search(rf"^:{label}\r?\n(.*?)(?=^:[A-Za-z_]+\r?\n)", text, re.S | re.M)
    assert match, f":{label} is not in the file"
    return match.group(1)


def _code(block: str) -> str:
    """The block without its REM lines — the comments describe the old fault by name."""
    return "\n".join(ln for ln in block.splitlines() if not ln.strip().upper().startswith("REM"))


# --------------------------------------------------------------------------- start.bat


def test_the_shell_is_chosen_once_and_proved_by_running_it() -> None:
    text = _text(START_BAT)
    assert text.index("call :find_powershell") < text.index('if /i "%~1"=="stop"'), (
        "resolved before any verb can need it"
    )
    block = _section(text, "find_powershell")
    assert block.index("pwsh -NoProfile") < block.index("powershell -NoProfile"), (
        "PowerShell 7 first, Windows PowerShell second"
    )
    assert block.count('if %errorlevel% EQU 0 set "PS=') == 2, (
        "proved by its exit code, as a number"
    )


def test_no_call_assumes_windows_powershell_or_reads_a_crash_as_success() -> None:
    text = _text(START_BAT)
    probe = 'powershell -NoProfile -ExecutionPolicy Bypass -Command "exit 0"'
    assert "powershell -NoProfile" not in text.replace(probe, ""), (
        "every call goes through %PS%, the shell that was proved"
    )
    for label in ("probe_port", "verify_signature", "run_as_admin", "download", "unpack_node"):
        block = _section(text, label)
        assert "%PS%" in block
        assert "if not defined PS" in block or "if defined PS (" in block, (
            f":{label} says what it cannot do without a shell"
        )
        assert "if not errorlevel 1" not in _code(block), (
            f":{label} still reads a negative code as success"
        )
    assert 'if %errorlevel% EQU 0 set "SERVER_UP=1"' in _section(text, "probe_port")
    assert 'if %errorlevel% EQU 0 set "SIGNATURE_OK=1"' in _section(text, "verify_signature")
    assert "if %errorlevel% NEQ 0 goto :run_as_admin_refused" in _section(text, "run_as_admin")


def test_the_node_digest_needs_no_powershell() -> None:
    block = _section(_text(START_BAT), "verify_sha256")
    assert "certutil.exe -hashfile" in block
    assert 'if /i "%%B"=="%DG_NAME%"' in block, (
        "the published line is matched on the exact file name"
    )
    assert 'if /i "%DG_WANT%"=="%DG_HAVE%" set "DIGEST_OK=1"' in block
    # The PowerShell line stays as the fallback, and is also read as a number.
    assert "Get-FileHash -LiteralPath $env:DG_FILE -Algorithm SHA256" in block
    assert 'if %errorlevel% EQU 0 set "DIGEST_OK=1"' in block
    # cmd strips the outer quotes of a for/f command that begins with one: the executables go bare.
    for_line = next(ln for ln in block.splitlines() if "certutil.exe -hashfile" in ln)
    assert "('%SystemRoot%" in for_line


def test_a_node_too_old_for_the_interface_build_is_not_taken() -> None:
    block = _section(_text(START_BAT), "try_node")
    assert 'if %_major% GEQ 23 set "_node_ok=1"' in block
    assert 'if %_major% EQU 22 if %_minor% GEQ 12 set "_node_ok=1"' in block
    assert 'if %_major% EQU 20 if %_minor% GEQ 19 set "_node_ok=1"' in block
    assert 'set "NODESEEN=%_nv%"' in block, "the version that was too old is named"
    assert "NODESEEN" in _section(_text(START_BAT), "offer_node")


def test_no_comment_runs_as_a_command() -> None:
    text = _text(START_BAT)
    assert not re.search(r"^ode;", text, re.M), "the header comment cut at a \\n is whole again"
    assert "unpacked into .tools\\node; then the" in text


def test_the_engine_reads_npm_and_serve_exit_codes_as_numbers() -> None:
    # run.cmd's engine, folded in on 2026-11-09, follows the file's own rule: no probe reads a
    # negative exit code as success, and serve's own code is the file's.
    text = _text(START_BAT)
    block = _code(_section(text, "find_npm"))
    assert block.count('if %errorlevel% EQU 0 set "NPM_EXEC=') == 2
    assert "if not errorlevel 1" not in block
    engine = _code(_section(text, "engine"))
    # Still so, in one statement since 2026-12-22 -- nothing of the file is read after the app
    # has run. `||` takes every code but 0, a negative one too, and the bare `exit /b` inside
    # hands serve's own code on. test_a_start_that_was_cut_short_is_mended.py asks the real
    # cmd.exe, with 0, 3 and -65536.
    assert "SERVE_STATUS" not in engine
    assert 'serve --open --local "%LOCAL_MODE%" && exit /b 0 || (' in engine


def test_every_launcher_is_still_a_windows_batch_file() -> None:
    # tunnel.bat went with the tunnel (D219): a PC opens no door.
    assert not (ROOT / "tunnel.bat").exists()
    for path in (START_BAT, ROOT / "desktop.bat"):
        raw = path.read_bytes()
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b""), f"{path.name} has a lone LF"


# --------------------------------------------------------------------------- the Python half


class _Fake:
    """A machine with the shells named in ``present``, each answering with the exit code given."""

    def __init__(self, present: dict[str, int]) -> None:
        self.present = present
        self.probed: list[str] = []

    def which(self, name: str) -> str | None:
        return f"C:\\fake\\{name}.exe" if name in self.present else None

    def run(self, argv, **_kwargs):
        exe = PureWindowsPath(argv[0]).stem  # a Windows path on every runner; CI's is Linux
        self.probed.append(exe)
        return subprocess.CompletedProcess(argv, self.present[exe])


def test_the_fake_machine_works_on_a_linux_runner_too(monkeypatch) -> None:
    # CI runs this file on Linux, where ``pathlib.Path`` does not split on a backslash. The fake
    # once read its own Windows paths with the host's rules: green on Windows, red in CI on #61,
    # #62 and #63 (a ``KeyError`` on ``C:\fake\pwsh``). Linux's rules, on whatever host runs this:
    monkeypatch.setitem(globals(), "Path", PurePosixPath)
    fake = _Fake({"pwsh": 0, "powershell": 0})
    exe = fake.which("pwsh")
    assert exe == "C:\\fake\\pwsh.exe"
    assert fake.run([exe, "-NoProfile", "-Command", "exit 0"]).returncode == 0
    assert fake.probed == ["pwsh"]


@pytest.fixture
def machine(monkeypatch):
    def install(present: dict[str, int]) -> _Fake:
        fake = _Fake(present)
        monkeypatch.setattr(shell.sys, "platform", "win32")
        monkeypatch.setattr(shell.shutil, "which", fake.which)
        monkeypatch.setattr(shell.subprocess, "run", fake.run)
        shell.reset_cache()
        return fake

    yield install
    shell.reset_cache()


def test_powershell_7_is_preferred_when_it_runs(machine) -> None:
    fake = machine({"pwsh": 0, "powershell": 0})
    assert shell.powershell_exe() == "C:\\fake\\pwsh.exe"
    assert fake.probed == ["pwsh"], "the second shell is not even asked"


def test_a_windows_powershell_that_cannot_load_is_not_chosen(machine) -> None:
    machine({"pwsh": -65536, "powershell": 0})
    assert shell.powershell_exe() == "C:\\fake\\powershell.exe"
    shell.reset_cache()
    machine({"powershell": -65536})
    assert shell.powershell_exe() is None


def test_the_answer_is_probed_once(machine) -> None:
    fake = machine({"pwsh": 0})
    shell.powershell_exe()
    shell.powershell_exe()
    assert fake.probed == ["pwsh"]


def test_a_signature_without_a_shell_is_refused_and_says_why(
    machine, tmp_path, monkeypatch
) -> None:
    machine({})
    monkeypatch.setattr(tools_setup.sys, "platform", "win32")
    installer = tmp_path / "setup.exe"
    installer.write_bytes(b"MZ")
    with pytest.raises(tools_setup.SetupError, match="no PowerShell runs"):
        tools_setup._signed_by(installer, ("Anyone",))


def test_the_signature_check_uses_the_shell_that_runs(machine, tmp_path, monkeypatch) -> None:
    machine({"pwsh": 0})
    monkeypatch.setattr(tools_setup.sys, "platform", "win32")
    seen: list[list[str]] = []

    def run(argv, **_kwargs):
        seen.append(list(argv))
        return subprocess.CompletedProcess(
            argv, 0, stdout="Valid|CN=Telegram FZ-LLC, O=Telegram FZ-LLC"
        )

    monkeypatch.setattr(tools_setup.subprocess, "run", run)
    publisher = tools_setup._signed_by(tmp_path / "Telegram.exe", ("Telegram FZ-LLC",))
    assert publisher == "Telegram FZ-LLC"
    assert seen and seen[0][0] == "C:\\fake\\pwsh.exe"
