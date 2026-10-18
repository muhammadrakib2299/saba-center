@echo off
REM Start TG Sell Automations and open the UI.
REM One process, one port, one log.
setlocal
cd /d "%~dp0"

REM If the server is already running, open the existing project window directly.
set "PORT=8765"
set "SERVER_UP="
curl.exe -s -f -o nul http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
if not defined SERVER_UP call :probe_port
if defined SERVER_UP (
    echo.
    echo   TG Sell Automations is already running on http://127.0.0.1:%PORT%
    echo   Opening existing running project window...
    echo.
    call :open_existing
    exit /b 0
)

REM A Node that start.bat fetched lives inside the project rather than on the machine, because
REM unpacking a zip here needs no installer and no administrator. run.cmd is the entry point for
REM every day after the first, so it has to know that too -- otherwise `npm run build` below
REM fails to find npm on exactly the machines start.bat has just finished setting up.
if exist ".tools\node\node.exe" set "PATH=%CD%\.tools\node;%PATH%"

if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment...
  python -m venv .venv
  if exist ".venv\Scripts\python.exe" .venv\Scripts\python.exe -m pip install -r requirements.txt
)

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

REM The virtualenv must match the manifest, not merely contain something.
REM This used to be `python -c "import telethon"`, which cannot notice a dependency that a
REM pull *added*: segno arrived that way and would only have surfaced as a crash at 2FA
REM enrolment. preflight compares every pin in requirements.txt against what is installed.
.venv\Scripts\python.exe -m app.server.preflight deps
if errorlevel 1 call :install_deps

REM node_modules is gitignored too, and was installed only when it was absent -- so a pull that
REM moved a package in app\web\package-lock.json left the old one installed for good. On
REM 2026-10-07 that was a security fix (source-map-js 1.2.2, bugs.md section 7) that would have
REM reached no machine that had installed once already. preflight compares node_modules with
REM the lockfile package by package, as it compares the virtualenv with requirements.txt. Before
REM the build, not after: a build against the old packages would be called fresh and served.
.venv\Scripts\python.exe -m app.server.preflight modules
if errorlevel 1 call :install_modules

REM dist/ is gitignored, so a fresh clone has none -- and a pull leaves an existing build
REM behind the source it serves. Both need building; only the first case used to get one,
REM because the test was "does dist\index.html exist". A 14-commit-old UI is not absent.
.venv\Scripts\python.exe -m app.server.preflight ui
if errorlevel 1 call :build_ui

REM The browser is opened by `serve` itself, once the port answers, not from here. This
REM used to be a `start` on the line above the server, which is a race it lost on every
REM cold start: uvicorn imports Telethon, migrates, recovers and seeds before it binds, so
REM the browser reached the address seconds early and showed connection refused. Only the
REM server knows when it is ready; a fixed wait here would be slower when it is fast and
REM still wrong when it is slow.
REM
REM A settings file saved as `env` (Explorer will not start a name with a dot) or `.env.txt`
REM (Notepad) is read by nobody, without a word -- on 2026-10-07 that left a machine's kookeey
REM identity unused while a dozen imported accounts failed on auth_failed. Said here, and in the
REM bell; never renamed for the operator.
.venv\Scripts\python.exe -m app.server.preflight settings
if errorlevel 1 (
  echo   Starting with the defaults.
  echo.
)

REM Every start opens a tab. Whoever keeps one open already can set TGSELL_OPEN_BROWSER=false
REM in .env, and serve starts without opening another (docs/env.md).
REM
REM serve also brings the database up to date before it binds -- every migration a pull
REM brought runs here, in order, with nothing to type -- so a new schema needs no step of its
REM own in this file.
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
echo Updating dependencies to match requirements.txt...
.venv\Scripts\python.exe -m pip install -r requirements.txt
goto :eof

:install_modules
REM Without Node there is nothing to install with. A built interface still starts, and the
REM build step below says what is missing if it has to build.
where npm >nul 2>nul
if errorlevel 1 (
  echo The interface's packages need installing, and npm was not found. https://nodejs.org
  goto :eof
)
echo Installing the interface's packages to match package-lock.json...
pushd app\web
call npm install
popd
goto :eof

:build_ui
echo Building the interface, this takes a moment...
pushd app\web
if not exist "node_modules" call npm install
call npm run build
popd
.venv\Scripts\python.exe -m app.server.preflight ui
if errorlevel 1 (
  echo.
  echo The interface could not be built. Is Node installed?  https://nodejs.org
  echo The API still works at http://127.0.0.1:8765/api/docs
  echo.
)
goto :eof

:open_existing
set "CHROMIUM="
if defined TGSELL_CHROMIUM_PATH if exist "%TGSELL_CHROMIUM_PATH%" set "CHROMIUM=%TGSELL_CHROMIUM_PATH%"
if not defined CHROMIUM if exist "D:\chromium.exe" if exist "D:\chrome.dll" set "CHROMIUM=D:\chromium.exe"
if not defined CHROMIUM if exist "D:\chromium\chrome.exe" set "CHROMIUM=D:\chromium\chrome.exe"
for %%C in (
    "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
    "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
    "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
) do if not defined CHROMIUM if exist "%%~fC" set "CHROMIUM=%%~fC"

for %%E in (
    "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
    "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
    "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"
) do if not defined CHROMIUM if exist "%%~fE" set "CHROMIUM=%%~fE"

for %%B in (
    "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"
    "%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"
) do if not defined CHROMIUM if exist "%%~fB" set "CHROMIUM=%%~fB"

if defined CHROMIUM (
    start "" "%CHROMIUM%" --app="http://127.0.0.1:%PORT%"
    start "" /b powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep -Milliseconds 800; try { (New-Object Net.WebClient).UploadString('http://127.0.0.1:%PORT%/api/v1/system/window/strip-frame', '') } catch {}" >nul 2>&1
    goto :eof
)
start http://127.0.0.1:%PORT%
goto :eof

:probe_port
powershell -NoProfile -ExecutionPolicy Bypass -Command "$tcp = New-Object Net.Sockets.TcpClient; try { $tcp.Connect('127.0.0.1', 8765); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
goto :eof
