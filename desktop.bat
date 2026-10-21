@echo off
REM Open TG Sell Automations in its own desktop window (Chromium application mode).
REM
REM Running already? Only the window opens -- the server, its workers and a run in progress are
REM not touched, so a window closed by mistake comes back without a restart. Not running? It
REM starts, exactly as start.bat starts it, and the window opens once the app answers.
REM
REM Both halves are start.bat's. This file kept its own copy of the browser lookup and the port,
REM and the copies had drifted from the app's (a personal path in one, a hardcoded port in all).
REM It takes start.bat's words too: desktop.bat stop / open / status / tunnel / help.
setlocal
cd /d "%~dp0"
title TG Sell Automations
call "%~dp0start.bat" %*
exit /b %errorlevel%
