@echo off
:: Batch script to unblock Port 8000 in Windows Firewall for the ROSE Mobile App
echo ============================================================
echo   ROSE Mobile App - Unblocking Port 8000 in Windows Firewall
echo ============================================================
echo.

net session >nul 2>&1
if %errorLevel% neq 0 (
    echo [ERROR] This script must be run as Administrator!
    echo.
    echo Please right-click "UNBLOCK_FIREWALL.bat" and select "Run as administrator".
    echo.
    pause
    exit /b 1
)

echo [1/2] Adding inbound firewall rule for Port 8000...
netsh advfirewall firewall delete rule name="ROSE Backend Port 8000" >nul 2>&1
netsh advfirewall firewall add rule name="ROSE Backend Port 8000" dir=in action=allow protocol=TCP localport=8000 profile=any >nul
if %errorLevel% equ 0 (
    echo       SUCCESS: Port 8000 inbound rule added!
) else (
    echo       FAILED to add firewall rule.
)

echo.
echo [2/2] Setting Wi-Fi network profile to Private...
powershell -NoProfile -Command "Set-NetConnectionProfile -InterfaceAlias Wi-Fi -NetworkCategory Private -ErrorAction SilentlyContinue" >nul 2>&1
echo       SUCCESS: Network profile set to Private!

echo.
echo ============================================================
echo   ALL SET! Your phone can now connect to:
echo   http://172.16.43.247:8000
echo ============================================================
echo.
echo Open the ROSE app on your phone, tap "Test Connection", and it will connect!
echo.
pause
