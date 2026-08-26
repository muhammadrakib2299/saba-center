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
REM Self-heal a missing dependency rather than failing at the first Telegram call.
.venv\Scripts\python.exe -c "import telethon" 2>nul
if errorlevel 1 (
  echo Installing missing dependencies...
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
REM The built UI is gitignored - a fresh clone has none, and the app would otherwise open
REM a browser onto a "the frontend is not built yet" JSON blob. Build it once.
if not exist "app\web\dist\index.html" (
  echo Building the interface, this happens once...
  pushd app\web
  call npm install
  call npm run build
  popd
  if not exist "app\web\dist\index.html" (
    echo.
    echo The interface could not be built. Is Node installed?  https://nodejs.org
    echo The API still works at http://127.0.0.1:8765/api/docs
    echo.
  )
)
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m app.server.cli serve
