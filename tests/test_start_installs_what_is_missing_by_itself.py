"""``start.bat`` fetches, checks and installs what a new machine lacks — without asking.

Asked on 2026-11-03: *"when user click that file then automatically download all the things to run
the project download, install and setup and run the project."* Until then a machine with no
Python or no Node was **offered** them — *Press Enter to install, or C to cancel* — and a first
start waited on that keypress twice. The click is the instruction now; the one question that
survives is Windows' own Administrator prompt, and ``TGSELL_AUTO_INSTALL=false``, set in the
window before the click, brings the old question back for anyone who wants it.

An unattended installer is the one download that must never run unchecked, so the file also
pins the checks: the Python installer is run only with the Python Software Foundation's
Authenticode signature on it, and the Node archive only when its SHA-256 matches the
``SHASUMS256.txt`` nodejs.org publishes beside it — the rule ``tools_setup.py`` applies to every
tool it fetches. This test reads the file, as the launcher tests do: cmd.exe is not something
the suite can run on CI's Linux runner.
"""

from __future__ import annotations

import re
from pathlib import Path

START_BAT = Path(__file__).resolve().parents[1] / "start.bat"


def _text() -> str:
    return START_BAT.read_text(encoding="utf-8", errors="replace")


def _section(text: str, label: str) -> str:
    """The lines of one ``:label`` block, up to the next label."""
    match = re.search(rf"^:{label}\r?\n(.*?)(?=^:[A-Za-z_]+\r?\n)", text, re.S | re.M)
    assert match, f":{label} is not in start.bat"
    return match.group(1)


def test_nothing_is_asked_unless_the_operator_turned_asking_on() -> None:
    text = _text()
    # The two offers no longer carry a prompt of their own; both go through one gate.
    for label in ("offer_python_ask", "offer_node"):
        block = _section(text, label)
        assert "set /p" not in block, f":{label} still asks"
        assert "call :ask_to_continue" in block
        assert "if defined INSTALL_DECLINED goto :eof" in block
    # The gate asks only when TGSELL_AUTO_INSTALL is off, and the setting is this window's or
    # it is on. It was also read from `.env` until 2026-11-12; nothing reads that file now
    # (`test_there_is_no_env_file.py`), and on the machine this matters to there is no app
    # yet to choose it in.
    gate = _section(text, "ask_to_continue")
    assert 'for %%V in (false 0 no off) do if /i "%AUTO_INSTALL%"=="%%V"' in gate
    resolve = _section(text, "resolve_auto_install")
    assert 'set "AUTO_INSTALL=true"' in resolve
    assert "if defined TGSELL_AUTO_INSTALL" in resolve
    assert '(".env")' not in resolve
    # And it is resolved before either offer can run.
    assert text.index("call :resolve_auto_install") < text.index("call :offer_python")
    # The only prompt left in the file is the gate's own.
    prompts = [line for line in text.splitlines() if "set /p" in line]
    assert len(prompts) == 1 and "Press Enter to continue, or C to cancel" in prompts[0]


def test_the_python_installer_runs_only_with_its_makers_signature() -> None:
    block = _section(_text(), "offer_python_ask")
    download = block.index("call :download")
    verify = block.index('call :verify_signature "%PY_SETUP%" "Python Software Foundation"')
    run = block.index('"%PY_SETUP%" /passive')
    assert download < verify < run, "downloaded, checked, then run — in that order"
    assert "if not defined SIGNATURE_OK goto :unverified_download" in block
    check = _section(_text(), "verify_signature")
    assert "Get-AuthenticodeSignature" in check
    assert "$s.Status -eq 'Valid'" in check
    assert "SignerCertificate.Subject -like" in check
    refusal = _section(_text(), "unverified_download")
    assert 'del /q "%SIG_FILE%"' in refusal, "a download that fails the check is deleted"


def test_the_node_archive_is_checked_against_the_published_digest() -> None:
    block = _section(_text(), "offer_node")
    assert "SHASUMS256.txt" in block
    download = block.index("call :download")
    verify = block.index("call :verify_sha256")
    unpack = block.index("Unpacking Node")
    assert download < verify < unpack
    assert "if not defined DIGEST_OK goto :unverified_node" in block
    check = _section(_text(), "verify_sha256")
    assert "Get-FileHash -LiteralPath $env:DG_FILE -Algorithm SHA256" in check
    refusal = _section(_text(), "unverified_node")
    assert 'del /q "%NODE_ZIP%"' in refusal


def test_the_installer_still_needs_no_click_and_no_elevation() -> None:
    block = _section(_text(), "offer_python_ask")
    line = next(ln for ln in block.splitlines() if '"%PY_SETUP%" /passive' in ln)
    # /passive shows the installer's own progress and asks nothing; per-user, so no UAC of its
    # own; PrependPath, the box nobody ticks.
    for flag in ("/passive", "InstallAllUsers=0", "InstallLauncherAllUsers=0", "PrependPath=1"):
        assert flag in line


def test_the_file_is_still_a_windows_batch_file() -> None:
    raw = START_BAT.read_bytes()
    # CRLF throughout: a lone LF line in a .bat is a silent misparse, and the file is
    # rewritten by scripts that could easily normalise it.
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_offer_node_runs_before_falling_back_to_stale_dist() -> None:
    block = _section(_text(), "after_running_check")
    offer = block.index("call :offer_node")
    stale = block.index('if exist "app\\web\\dist\\index.html" goto :node_stale')
    assert offer < stale, "fetch portable Node before falling back to a stale build"
    find_npm = _section(_text(), "find_npm")
    assert "if not defined NODE goto :eof" in find_npm


def test_venv_and_runtime_probes_read_exit_codes_as_numbers() -> None:
    text = _text()
    node_ok = _section(text, "node_ok")
    assert "if %errorlevel% EQU 0 goto :ready" in node_ok
    assert "if not errorlevel 1" not in node_ok
    assert "if %errorlevel% NEQ 0 goto :pip_failed" in _section(text, "create_venv")
    engine = _section(text, "engine")
    assert "if %errorlevel% NEQ 0 call :install_deps" in engine
    assert "if %errorlevel% NEQ 0 call :install_modules" in engine
    assert "if %errorlevel% NEQ 0 call :build_ui" in engine
    assert "if %errorlevel% NEQ 0 goto :try_python_done" in _section(text, "try_python")
    assert "if %errorlevel% NEQ 0 goto :try_node_done" in _section(text, "try_node")


def test_install_deps_and_install_modules_report_failures() -> None:
    text = _text()
    deps = _section(text, "install_deps")
    assert "if %errorlevel% NEQ 0" in deps
    assert "Could not update Python dependencies" in deps
    modules = _section(text, "install_modules")
    assert 'set "NPM_STATUS=%errorlevel%"' in modules
    assert "if %NPM_STATUS% NEQ 0" in modules
    assert "Could not install interface packages" in modules
