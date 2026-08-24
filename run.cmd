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
start "" http://127.0.0.1:8765
.venv\Scripts\python.exe -m app.server.cli serve
