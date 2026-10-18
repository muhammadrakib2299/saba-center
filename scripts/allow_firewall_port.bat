@echo off
setlocal
echo ========================================================
echo   TG Sell - Allow Port 8765 in Windows Defender Firewall
echo ========================================================
echo.

:: Test for admin privileges
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Administrator privileges required. Prompting for permission...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process cmd -ArgumentList '/c \"\"%~f0\"\"' -Verb RunAs"
    exit /b
)

echo [1/2] Checking and adding TCP Port 8765 inbound rule...
netsh advfirewall firewall delete rule name="TG_Sell_8765" >nul 2>&1
netsh advfirewall firewall add rule name="TG_Sell_8765" dir=in action=allow protocol=TCP localport=8765 profile=any

if %errorlevel% equ 0 (
    echo.
    echo ========================================================
    echo  [SUCCESS] Port 8765 is now OPEN in Windows Firewall!
    echo ========================================================
    echo Devices on your local Wi-Fi network can now reach:
    echo http://192.168.10.9:8765/api/v1/imports/upload
) else (
    echo.
    echo [ERROR] Failed to add firewall rule.
)

echo.
echo Press any key to close...
pause >nul
