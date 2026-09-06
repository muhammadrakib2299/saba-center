@echo off
REM Start TG Sell Automations and open the UI.
REM One process, one port, one log.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment...
  python -m venv .venv
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)

REM The virtualenv must match the manifest, not merely contain something.
REM This used to be `python -c "import telethon"`, which cannot notice a dependency that a
REM pull *added*: segno arrived that way and would only have surfaced as a crash at 2FA
REM enrolment. preflight compares every pin in requirements.txt against what is installed.
.venv\Scripts\python.exe -m app.server.preflight deps
if errorlevel 1 call :install_deps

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

:install_deps
echo Updating dependencies to match requirements.txt...
.venv\Scripts\python.exe -m pip install -r requirements.txt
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
