@echo off
REM Start TG Sell Automations and open the UI.
REM One process, one port, one log.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

REM Any word -- stop, open, status, tunnel, help -- is start.bat's, which keeps each one once.
REM start.bat calls this file with none, so a word here only ever comes from a person.
if not "%~1"=="" goto :forward_word

if not defined TGSELL_WINDOW_CONFIGURED (
    mode con: cols=86 lines=28
    title TG Sell Automations
    set "TGSELL_WINDOW_CONFIGURED=1"
)

REM The port, by start.bat's rule: TGSELL_PORT from this window, else from .env, else 8765.
call :resolve_port

REM If the server is already running, open its window -- through start.bat, the one place the
REM browser is looked for -- rather than starting a second one that would refuse.
set "SERVER_UP="
curl.exe -s -f -o nul http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
if not defined SERVER_UP call :probe_port
if defined SERVER_UP (
    echo.
    echo   TG Sell Automations is already running on http://127.0.0.1:%PORT%
    echo   Opening existing running project window...
    echo.
    call "%~dp0start.bat" open
    exit /b 0
)

REM A Node that start.bat fetched lives inside the project rather than on the machine, because
REM unpacking a zip here needs no installer and no administrator. run.cmd is the entry point for
REM every day after the first, so it has to know that too -- otherwise `npm run build` below
REM fails to find npm on exactly the machines start.bat has just finished setting up.
if exist ".tools\node\node.exe" set "PATH=%CD%\.tools\node;%PATH%"

REM A copied or upgraded machine can retain the venv launcher while the Python installation it
REM points to has been removed. Do not trust the file's existence: prove it can start Python,
REM otherwise the later preflight commands all fail with a misleading "path not found".
if exist ".venv\Scripts\python.exe" (
  .venv\Scripts\python.exe -c "import sys; print(sys.executable)" >nul 2>&1
  if errorlevel 1 (
    echo The project Python environment is stale; removing it so start.bat can rebuild it.
    rmdir /s /q ".venv"
  )
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment...
  python -m venv .venv
  if exist ".venv\Scripts\python.exe" .venv\Scripts\python.exe -m pip install -r requirements.txt
)

REM The pre-commit hook (the secret scan and the formatter, on what is staged) lives in
REM .githooks and is active only once the clone points at it. Pointed here, on every start,
REM so it is never opt-in: idempotent when already set, skipped where this is not a clone.
if exist ".git" git config core.hooksPath .githooks >nul 2>&1

REM The `python` on the line above is a bare name, and on a machine that has never had Python
REM it is Windows' App Execution Alias: a stub that advertises the Microsoft Store and creates
REM nothing. Nothing here used to notice. Every line below then ran an interpreter at a path
REM that does not exist -- the pip install, both preflight checks, and finally serve -- so the
REM window filled with "The system cannot find the path specified" and closed on the only
REM explanation this file has for a failing serve: "another instance is already running". That
REM was the entire account a person got of a missing Python, and it was wrong in both halves.
REM start.bat is the front door that proves the toolchain before any of this; this is the sign
REM that points at it.
if not exist ".venv\Scripts\python.exe" goto :no_python

if not defined TGSELL_BANNER_SHOWN (
    .venv\Scripts\python.exe -m app.server.banner
    set "TGSELL_BANNER_SHOWN=1"
)

REM The virtualenv must match the manifest, not merely contain something.
.venv\Scripts\python.exe -m app.server.preflight deps >nul 2>&1
if errorlevel 1 call :install_deps

REM node_modules is gitignored too, and was installed only when it was absent.
.venv\Scripts\python.exe -m app.server.preflight modules >nul 2>&1
if errorlevel 1 call :install_modules

REM dist/ is gitignored, so a fresh clone has none -- and a pull leaves an existing build behind.
.venv\Scripts\python.exe -m app.server.preflight ui >nul 2>&1
if errorlevel 1 call :build_ui

.venv\Scripts\python.exe -m app.server.preflight settings >nul 2>&1
if errorlevel 1 (
  echo   Starting with default settings.
  echo.
)

REM TG Lab's tools -- the portable Chromium for this window, Telegram Portable and its APK, ADB,
REM scrcpy and the Android emulator -- are not in git. A missing one is downloaded from its maker
REM and checked (signature or checksum) before it is used; one that is here is skipped in a
REM moment. It never stops a start: a tool that fails says why and is tried again next time.
REM TGSELL_TOOLS_AUTOSETUP=false skips it all (docs/OPERATIONS.md section 11, docs/env.md).
.venv\Scripts\python.exe -m app.server.tools_setup

REM Every start opens the app in its own Chromium window (TGSELL_OPEN_DESKTOP_APP) -- the portable
REM one in browser\ first -- and no browser tab: a tab opens only when no Chromium window can, or
REM with TGSELL_OPEN_BROWSER=true in .env (docs/env.md).
echo   [●] Starting project services... Opening application window very soon...
echo.
.venv\Scripts\python.exe -m app.server.cli serve --open
REM If serve exits with an error -- most often "another instance is already running", which
REM would otherwise close this window before the message can be read -- keep it open.
if errorlevel 1 (
  echo.
  echo TG Sell stopped. If the message above says another instance is already running,
  echo close that window ^(or stop that process^) first, then run this again.
  echo.
  pause
)
goto :eof

:no_python
echo.
echo   [X] Python was not found, so the virtual environment could not be created
echo       and nothing has been installed.
echo.
echo       Run start.bat instead of this file. It checks that Python and Node are
echo       really there, names what is missing and where to get it, installs the
echo       packages, and then starts the app.
echo.
echo       If Windows just offered you the Microsoft Store, close it and install from
echo       https://www.python.org/downloads/ instead -- the Store build is sandboxed
echo       and cannot reliably create the virtual environment this app needs. Tick
echo       "Add python.exe to PATH" on the first screen of the installer.
echo.
pause
exit /b 1

:install_deps
echo   [●] Preparing system dependencies... Please wait, starting project very soon...
.venv\Scripts\python.exe -m pip install -r requirements.txt --quiet --disable-pip-version-check
goto :eof

:install_modules
set "NPM_EXEC=npm.cmd"
where npm.cmd >nul 2>nul
if errorlevel 1 set "NPM_EXEC=npm"
where %NPM_EXEC% >nul 2>nul
if errorlevel 1 (
  echo   [!] The interface packages need installing, but npm was not found. https://nodejs.org
  goto :eof
)
echo   [●] Preparing web components... Please wait, starting project very soon...
pushd app\web
call %NPM_EXEC% install --silent >nul 2>&1
popd
goto :eof

:build_ui
set "NPM_EXEC=npm.cmd"
where npm.cmd >nul 2>nul
if errorlevel 1 set "NPM_EXEC=npm"
where %NPM_EXEC% >nul 2>nul
if errorlevel 1 (
  echo   [!] The interface has changed, but npm was not found to rebuild it.
  echo       Serving the existing build. Install Node from https://nodejs.org to update.
  echo.
  goto :eof
)
echo   [●] Preparing and optimizing web interface... Please wait, starting project very soon...
pushd app\web
if not exist "node_modules" (
  call %NPM_EXEC% install --silent >nul 2>&1
)
call %NPM_EXEC% run build >"%TEMP%\tgsell-web-build.log" 2>&1
set "BUILD_STATUS=%errorlevel%"
popd
if %BUILD_STATUS% neq 0 (
  echo.
  echo   [!] Build encountered an error. Build log:
  type "%TEMP%\tgsell-web-build.log"
  echo.
  echo   The API still works -- its reference is at http://127.0.0.1:%PORT%/api/docs
  echo.
)
goto :eof

:probe_port
REM start.bat's rule, kept beside it: pwsh if it runs, else powershell if it runs, else the health
REM route above was the whole answer. The exit code is read as a number -- a Windows PowerShell
REM that cannot load exits -65536, which `if not errorlevel 1` took for an open port (2026-11-09).
call :find_powershell
if not defined PS goto :eof
%PS% -NoProfile -ExecutionPolicy Bypass -Command "$tcp = New-Object Net.Sockets.TcpClient; try { $tcp.Connect('127.0.0.1', %PORT%); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if %errorlevel% EQU 0 set "SERVER_UP=1"
goto :eof

:find_powershell
set "PS="
pwsh -NoProfile -ExecutionPolicy Bypass -Command "exit 0" >nul 2>&1
if %errorlevel% EQU 0 set "PS=pwsh"
if defined PS goto :eof
powershell -NoProfile -ExecutionPolicy Bypass -Command "exit 0" >nul 2>&1
if %errorlevel% EQU 0 set "PS=powershell"
goto :eof

:forward_word
REM Outside any block on purpose: inside one, %errorlevel% is read before the call has run, and
REM `run.cmd status` answered 0 for a server that was not running.
call "%~dp0start.bat" %*
exit /b %errorlevel%

:resolve_port
REM start.bat's rule, kept beside it in both files: a run.cmd started on its own has no start.bat
REM to ask. Always resolved -- never taken from an inherited PORT, a name other programs use.
set "PORT=8765"
if defined TGSELL_PORT (
    set "PORT=%TGSELL_PORT%"
    goto :eof
)
if not exist ".env" goto :eof
for /f "usebackq eol=# tokens=1,* delims== " %%A in (".env") do if /i "%%A"=="TGSELL_PORT" set "PORT=%%~B"
goto :eof

