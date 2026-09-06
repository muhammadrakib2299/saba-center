@echo off
REM Start TG Sell Automations on a machine that has never run it before.
REM
REM run.cmd is the engine, and on a machine that already has the toolchain it does the right
REM thing: it builds the virtualenv, matches it to requirements.txt, and rebuilds the UI when
REM the source has moved past the build. What it does not do is establish that Python and Node
REM are installed at all -- on the two machines it was written for, they always were.
REM
REM Where they are not, the failure is worse than unhelpful, it is misleading. `python -m venv`
REM meets Windows' App Execution Alias: a stub that prints "Python was not found" and offers
REM the Microsoft Store. Nothing creates .venv\Scripts\python.exe, so every line after it fails
REM on a path that does not exist -- the pip install, both preflight checks, and finally
REM `serve`. run.cmd catches that last failure and prints the only explanation it has for it:
REM "another instance is already running". That is certainly wrong, and it is the only thing
REM the person in front of the machine is ever told.
REM
REM So this is the front door. It establishes that the toolchain is really there, names what is
REM missing and where to get it when it is not, and only then hands off to run.cmd -- which
REM keeps every decision it already owns.
setlocal
cd /d "%~dp0"
title TG Sell Automations

echo.
echo   TG Sell Automations
echo   ===================
echo.

REM --- Python ------------------------------------------------------------------------------
REM Not `where python`: the Store stub sits on PATH under Microsoft\WindowsApps and `where`
REM finds it perfectly happily. The only question worth asking a Python is whether it can run
REM Python, so that is the one that is asked. `py` is tried after it because a machine can have
REM the launcher without `python` itself being on PATH -- the installer's "Add python.exe to
REM PATH" box is not ticked by default, and most people leave it alone.
set "PYTHON="
set "PYVER="
set "PYNAME="
set "PYSEEN="

for %%C in (python py python3) do if not defined PYTHON call :try_python %%C

if not defined PYTHON goto :no_python

REM --- Node --------------------------------------------------------------------------------
REM Node builds the interface, and the interface is the app as far as the operator is concerned.
REM dist/ is gitignored, so a fresh copy of this project has never had one -- which makes Node a
REM hard requirement on exactly the machine this file exists for. Where a build is already
REM present it is only a warning: run.cmd may still decide to rebuild it, but preflight owns
REM that question and a stale interface at least starts.
set "NODEVER="
for /f "tokens=1" %%A in ('node --version 2^>nul') do set "NODEVER=%%A"

if defined NODEVER goto :node_ok
if not exist "app\web\dist\index.html" goto :no_node
echo   [!] Node.js was not found, but a built interface is already here, so this will start.
echo       If the app reports that the interface is out of date, install Node.js from
echo       https://nodejs.org and run this again.
echo.
:node_ok

echo   Python %PYNAME%  [%PYTHON%]
if defined NODEVER echo   Node.js %NODEVER%
echo.

REM CI verifies 3.12 and 3.14, and the pins were chosen against 3.12. A newer Python is not
REM refused -- it may well be fine -- but when a package that has no wheel for it tries to
REM compile and fails, this line is the difference between a puzzle and an instruction.
if %PYVER% GTR 314 (
    echo   [!] This project is tested on Python 3.12 and 3.14; this machine has %PYNAME%.
    echo       If a package fails to install below, install Python 3.12 alongside it.
    echo.
)

REM --- First run ---------------------------------------------------------------------------
REM run.cmd creates the virtualenv too, but with a bare `python` -- the very command that may be
REM the stub. Creating it here, with the interpreter that has just been proved to run Python,
REM means run.cmd's own branch is never entered and never has to be right about which Python
REM this machine has.
REM
REM The requirements are installed here as well, rather than left to run.cmd's `preflight deps`
REM to notice. Both routes work and both install the same file; the difference is what a person
REM launching this for the first time reads. preflight would greet them with twenty lines of
REM "Dependencies do not match requirements.txt", which is accurate and looks exactly like a
REM fault. On every later start the virtualenv is already there, this block is skipped, and
REM preflight goes back to being the thing that catches real drift.
if exist ".venv\Scripts\python.exe" goto :ready

echo   Setting up for the first time. This downloads roughly 200 MB and usually takes
echo   three to five minutes. It happens once.
echo.
echo   Creating the virtual environment...
%PYTHON% -m venv .venv
if not exist ".venv\Scripts\python.exe" goto :venv_failed

echo   Installing Python packages...
REM The pip a fresh virtualenv ships with is whatever `ensurepip` bundled when that Python was
REM released, and a pip a year old cannot always read a current wheel's metadata. Upgrading it
REM first costs one small download and removes a failure that reads like a broken package.
.venv\Scripts\python.exe -m pip install --upgrade pip --quiet --disable-pip-version-check
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :pip_failed
echo.

:ready
REM Everything from here is run.cmd's: matching the virtualenv to requirements.txt, building the
REM UI when the source has moved past it, opening the browser and serving. None of it is
REM repeated here -- preflight is where those questions are answered, on every start.
REM
REM Called by full path, not by bare name. cmd normally searches the current directory before
REM PATH, which is why `call run.cmd` reads as though it would work -- but that search is off
REM whenever NoDefaultCurrentDirectoryInExePath is set in the environment, and then the bare
REM name resolves to nothing and the app never starts. It is set on this project's own
REM workstation, so this is not a hypothetical. %~dp0 already ends in a backslash.
call "%~dp0run.cmd"
exit /b %errorlevel%


REM =========================================================================================
REM   Subroutines, and the ways this can stop
REM =========================================================================================

:try_python
REM %1 is a command to try. It is accepted only if it genuinely runs Python and is new enough.
REM Two invocations rather than one line with two tokens: the answer has to be parsed before it
REM is trusted, and keeping each `for /f` out of a parenthesised block keeps the parentheses in
REM `print(...)` away from cmd's block matching.
set "_ver="
set "_name="
for /f "tokens=1" %%A in ('%1 -c "import sys;print(sys.version_info[0]*100+sys.version_info[1])" 2^>nul') do set "_ver=%%A"
if not defined _ver goto :eof

REM A bare number is the only answer that means anything. The Store stub writes its
REM advertisement to stderr, which is redirected away, but a banner on stdout would arrive here
REM looking like a version -- so anything carrying a non-digit is discarded, not compared.
for /f "delims=0123456789" %%X in ("%_ver%") do set "_ver="
if not defined _ver goto :eof

for /f "tokens=1" %%A in ('%1 -c "import sys;print(sys.version.split()[0])" 2^>nul') do set "_name=%%A"

REM Remember the first working Python even when it is too old, so the refusal can name it.
if not defined PYSEEN set "PYSEEN=%_name%"

if %_ver% GEQ 312 (
    set "PYTHON=%1"
    set "PYVER=%_ver%"
    set "PYNAME=%_name%"
)
goto :eof


:no_python
if defined PYSEEN goto :python_too_old
echo   [X] Python is not installed, or is not on PATH.
echo.
echo       If Windows just offered you the Microsoft Store, close it. Install from
echo       python.org instead -- the Store build is sandboxed and cannot reliably create
echo       the virtual environment this app needs.
goto :python_help

:python_too_old
echo   [X] Python %PYSEEN% is installed, and this app needs 3.12 or newer.
echo.
echo       Installing 3.12 does not remove the version already here; the two live side
echo       by side and this script will pick the one it can use.

:python_help
echo.
echo       Download Python 3.12:  https://www.python.org/downloads/
echo.
echo       IMPORTANT: on the first screen of the installer, tick
echo       "Add python.exe to PATH" before pressing Install. Without it this script
echo       cannot find Python afterwards, and will say exactly this again.
echo.
echo       Then close this window, open the folder again, and run start.bat.
echo.
pause
exit /b 1


:no_node
echo   [X] Node.js is not installed, and the interface has never been built here.
echo.
echo       The interface is built from source the first time this runs, and that needs
echo       Node. Without it the app would start with no screens at all -- only the raw
echo       API at http://127.0.0.1:8765/api/docs
echo.
echo       Download Node.js LTS:  https://nodejs.org
echo       The default options are correct; nothing needs changing in that installer.
echo.
echo       Then close this window, open the folder again, and run start.bat.
echo.
pause
exit /b 1


:venv_failed
echo.
echo   [X] The virtual environment could not be created.
echo.
echo       Python %PYNAME% runs, so this is usually one of:
echo         - the folder is still inside the .zip. Extract it first, to a real folder
echo           such as C:\TG_Sell, and run start.bat from there.
echo         - antivirus is blocking writes into this folder.
echo         - the disk is full, or the folder is read-only.
echo.
pause
exit /b 1


:pip_failed
echo.
echo   [X] The Python packages could not be installed.
echo.
echo       Usually no internet connection, or a package with no ready-made build for
echo       Python %PYNAME%. If the errors above mention a compiler or "Microsoft Visual
echo       C++", installing Python 3.12 from python.org and running this again is a
echo       quicker fix than installing build tools.
echo.
echo       Nothing is broken by this: sort it out, run start.bat again, and it will
echo       carry on from here.
echo.
pause
exit /b 1
