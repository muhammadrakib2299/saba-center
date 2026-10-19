@echo off
REM Start TG Sell Automations and open the UI.
REM One process, one port, one log.
setlocal
cd /d "%~dp0"
chcp 65001 >nul

if /i "%~1"=="stop" (
    call "%~dp0start.bat" stop
    exit /b %errorlevel%
)
if /i "%~1"=="tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)
if /i "%~1"=="/tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)
if /i "%~1"=="--tunnel" (
    call "%~dp0tunnel.bat" %2 %3
    exit /b %errorlevel%
)

if not defined TGSELL_WINDOW_CONFIGURED (
    mode con: cols=86 lines=28
    title TG Sell Automations
    set "TGSELL_WINDOW_CONFIGURED=1"
)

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

REM Every start opens a tab. Whoever keeps one open already can set TGSELL_OPEN_BROWSER=false
REM in .env, and serve starts without opening another (docs/env.md).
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
  echo   The API still works at http://127.0.0.1:8765/api/docs
  echo.
)
goto :eof

:open_existing
set "CHROMIUM="
if defined TGSELL_CHROMIUM_PATH if exist "%TGSELL_CHROMIUM_PATH%" set "CHROMIUM=%TGSELL_CHROMIUM_PATH%"
if not defined CHROMIUM if exist "%~dp0browser\chromium.exe" if exist "%~dp0browser\chrome.dll" set "CHROMIUM=%~dp0browser\chromium.exe"
if not defined CHROMIUM if exist "%~dp0tools\browser\chromium.exe" if exist "%~dp0tools\browser\chrome.dll" set "CHROMIUM=%~dp0tools\browser\chromium.exe"
if not defined CHROMIUM if exist "D:\chromium.exe" if exist "D:\chrome.dll" set "CHROMIUM=D:\chromium.exe"
if not defined CHROMIUM if exist "D:\chromium\chrome.exe" set "CHROMIUM=D:\chromium\chrome.exe"
if not defined CHROMIUM if exist "D:\Sharif\New Best One 65 accounts\browser\chromium.exe" if exist "D:\Sharif\New Best One 65 accounts\browser\chrome.dll" set "CHROMIUM=D:\Sharif\New Best One 65 accounts\browser\chromium.exe"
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
    start "" "%CHROMIUM%" --app="http://127.0.0.1:%PORT%" --user-data-dir="%LOCALAPPDATA%\tgsell_desktop_profile" --log-level=3 --no-first-run --no-default-browser-check
    start "" /b powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Sleep -Milliseconds 800; try { (New-Object Net.WebClient).UploadString('http://127.0.0.1:%PORT%/api/v1/system/window/strip-frame', '') } catch {}" >nul 2>&1
    goto :eof
)
start http://127.0.0.1:%PORT%
goto :eof

:probe_port
powershell -NoProfile -ExecutionPolicy Bypass -Command "$tcp = New-Object Net.Sockets.TcpClient; try { $tcp.Connect('127.0.0.1', 8765); $tcp.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
goto :eof

