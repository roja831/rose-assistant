@echo off
:: Batch script to enable USB reverse tethering for ROSE Mobile App
echo ============================================================
echo   ROSE Mobile App - USB Reverse Tunnel (Port 8000)
echo ============================================================
echo.

set ADB="%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"

if not exist %ADB% (
    echo [ERROR] adb.exe not found at %ADB%
    pause
    exit /b 1
)

echo Checking connected USB devices...
%ADB% devices
echo.

echo Setting up port forwarding: phone 127.0.0.1:8000 -> PC localhost:8000...
%ADB% reverse tcp:8000 tcp:8000
if %errorLevel% equ 0 (
    echo.
    echo ============================================================
    echo   SUCCESS! USB tunnel is active!
    echo ============================================================
    echo In the ROSE app on your phone:
    echo 1. Tap the Server Connection icon
    echo 2. Tap the "USB Cable (127.0.0.1)" preset
    echo 3. Tap "Save & Apply"
) else (
    echo.
    echo [NOTE] Make sure USB Debugging is turned ON on your phone and the USB cable is connected!
)

echo.
pause
