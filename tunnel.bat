@echo off
REM Launch Public Reverse Tunnel (Cloudflare Tunnel or ngrok) for TG Sell Automations.
REM Allows friends and remote partners worldwide to access the Account Upload Portal
REM and API via secure HTTPS without port forwarding.
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title TG Sell Remote Tunnel (Cloudflare / ngrok)

echo.
echo ===============================================================================
echo   TG Sell Automations - Public HTTPS Reverse Tunnel Launcher
echo ===============================================================================
echo.
echo   This script opens a secure public HTTPS reverse tunnel to your local TG-Sell
echo   server (port 8765), allowing remote partners anywhere in the world to deliver
echo   Telegram accounts directly via their web browser or API key.
echo.

set "PORT=8765"
set "SERVER_UP="
curl.exe -s -f -o nul http://127.0.0.1:%PORT%/api/v1/health >nul 2>&1
if not errorlevel 1 set "SERVER_UP=1"
if not defined SERVER_UP (
    echo   [!] Warning: TG-Sell server does not appear to be running on port %PORT% yet.
    echo       Make sure to start TG-Sell ^(run start.bat^) in another window.
    echo.
)

REM Check for explicit provider switch (%1)
if /i "%~1"=="ngrok" goto :start_ngrok
if /i "%~1"=="/ngrok" goto :start_ngrok
if /i "%~1"=="--ngrok" goto :start_ngrok
if /i "%~1"=="cf" goto :start_cloudflared
if /i "%~1"=="cloudflare" goto :start_cloudflared
if /i "%~1"=="cloudflared" goto :start_cloudflared

:check_cloudflared
REM 1. Check for Cloudflare Tunnel (cloudflared)
where cloudflared >nul 2>&1
if not errorlevel 1 goto :start_cloudflared_path
if exist "%~dp0tools\cloudflared.exe" goto :start_cloudflared_tools
if exist "%~dp0cloudflared.exe" goto :start_cloudflared_root

:check_ngrok
REM 2. Check for ngrok
where ngrok >nul 2>&1
if not errorlevel 1 goto :start_ngrok_path
if exist "%~dp0tools\ngrok.exe" goto :start_ngrok_tools
if exist "%~dp0ngrok.exe" goto :start_ngrok_root

goto :no_tunnel_found

:start_cloudflared
where cloudflared >nul 2>&1
if not errorlevel 1 goto :start_cloudflared_path
if exist "%~dp0tools\cloudflared.exe" goto :start_cloudflared_tools
if exist "%~dp0cloudflared.exe" goto :start_cloudflared_root
echo   [!] cloudflared executable not found.
goto :install_prompt

:start_cloudflared_path
echo   [+] Cloudflare Tunnel (cloudflared) detected in PATH!
echo   [+] Starting 100%% Free Cloudflare Quick Tunnel on port %PORT%...
echo.
echo   -------------------------------------------------------------------------
echo   Copy the generated https://*.trycloudflare.com link from below and paste
echo   it into Settings -^> API keys in your TG-Sell application!
echo   -------------------------------------------------------------------------
echo.
cloudflared tunnel --url http://127.0.0.1:%PORT%
goto :done

:start_cloudflared_tools
echo   [+] Starting Cloudflare Quick Tunnel from tools\cloudflared.exe...
"%~dp0tools\cloudflared.exe" tunnel --url http://127.0.0.1:%PORT%
goto :done

:start_cloudflared_root
echo   [+] Starting Cloudflare Quick Tunnel from cloudflared.exe...
"%~dp0cloudflared.exe" tunnel --url http://127.0.0.1:%PORT%
goto :done

:start_ngrok
where ngrok >nul 2>&1
if not errorlevel 1 goto :start_ngrok_path
if exist "%~dp0tools\ngrok.exe" goto :start_ngrok_tools
if exist "%~dp0ngrok.exe" goto :start_ngrok_root
echo   [!] ngrok executable not found in PATH or project folder.
goto :manual_instructions

:start_ngrok_path
echo   [+] ngrok detected in PATH!
echo   [+] Starting ngrok HTTP tunnel on port %PORT%...
echo.
echo   Note: TG-Sell will automatically detect your running ngrok tunnel!
echo.
ngrok http %PORT%
goto :done

:start_ngrok_tools
echo   [+] Starting ngrok HTTP tunnel from tools\ngrok.exe...
"%~dp0tools\ngrok.exe" http %PORT%
goto :done

:start_ngrok_root
echo   [+] Starting ngrok HTTP tunnel from ngrok.exe...
"%~dp0ngrok.exe" http %PORT%
goto :done

:no_tunnel_found
:install_prompt

REM 3. Neither found - Offer to install Cloudflare Tunnel via winget
echo   [!] Neither cloudflared nor ngrok was found in PATH.
echo.
echo   We strongly recommend Cloudflare Tunnel (100%% Free, unlimited bandwidth,
echo   no warning pages, zero sign-up required for quick tunnels).
echo.
echo   Would you like to install Cloudflare Tunnel now via winget?
echo.
choice /C YN /M "Install Cloudflare Tunnel (Y/N)"
if errorlevel 2 goto :manual_instructions
if errorlevel 1 goto :install_cloudflared

:install_cloudflared
echo.
echo   Running: winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
    echo.
    echo   [X] winget installation failed or was cancelled.
    goto :manual_instructions
)
echo.
echo   [OK] Cloudflare Tunnel installed successfully!
echo   Restarting tunnel...
echo.
where cloudflared >nul 2>&1
if not errorlevel 1 (
    cloudflared tunnel --url http://127.0.0.1:%PORT%
    goto :done
)
echo   Please close this terminal, open a new terminal window, and run tunnel.bat again.
pause
goto :done

:manual_instructions
echo.
echo   -------------------------------------------------------------------------
echo   Manual Setup Options:
echo   -------------------------------------------------------------------------
echo   1. Cloudflare Tunnel (Recommended):
echo      Download cloudflared from: https://github.com/cloudflare/cloudflared/releases
echo      Place cloudflared.exe in this project folder or your PATH, then re-run tunnel.bat.
echo.
echo   2. ngrok:
echo      Download ngrok from: https://ngrok.com/download
echo      Run: ngrok http %PORT%
echo   -------------------------------------------------------------------------
echo.
pause

:done
exit /b 0
