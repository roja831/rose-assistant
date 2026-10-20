@echo off
setlocal EnableDelayedExpansion

echo.
echo 🌹 Starting ROSE Backend...
echo.

REM Load environment variables from .env file (skip comments/blank lines)
if exist ".env" (
    echo 📋 Loading environment from .env file...
    for /f "usebackq eol=# tokens=1,* delims==" %%a in (".env") do (
        if not "%%a"=="" if not "%%b"=="" set "%%a=%%b"
    )
    echo ✅ Environment loaded
)

REM Check if ROSE_SECRET_KEY is set
if not defined ROSE_SECRET_KEY (
    echo ⚠️  ROSE_SECRET_KEY not set!
    echo    Using default key for development only.
    set "ROSE_SECRET_KEY=rose-dev-secret-key-change-in-production"
)

REM Check if Ollama is running
set "OLLAMA_TEST_URL=http://localhost:11434"
if defined ROSE_OLLAMA_HOST (
    set "OLLAMA_TEST_URL=%ROSE_OLLAMA_HOST%"
)
if defined OLLAMA_BASE_URL (
    set "OLLAMA_TEST_URL=%OLLAMA_BASE_URL%"
)

echo %OLLAMA_TEST_URL% | findstr /i "trycloudflare ngrok loca.lt lhr.life pinggy" >nul
if not errorlevel 1 (
    echo 🌐 Connecting to remote Colab Ollama at %OLLAMA_TEST_URL%
    curl -s -m 5 "%OLLAMA_TEST_URL%/health" >nul 2>&1
    if not errorlevel 1 (
        echo ✅ Colab Ollama is online and responding
    ) else (
        echo ⚠️  Colab healthcheck timed out, but proceeding with tunnel URL...
    )
) else (
    REM Python urllib probe is the primary check (exit 0 = Ollama daemon up).
    REM PowerShell Invoke-WebRequest is the fallback. /api/tags returns 200
    REM ("models":[]) even with no model loaded, so this only fails when
    REM Ollama itself is down. Requires the single local model: qwen2.5:3b.
    REM NOTE: `if errorlevel 1` reads the LIVE exit code — never use
    REM %ERRORLEVEL% inside parens under `setlocal EnableDelayedExpansion`
    REM (it expands at parse time and always reads stale).
    call :CheckOllama "%OLLAMA_TEST_URL%"
    if errorlevel 1 (
        echo ⚠️  Ollama is not responding at %OLLAMA_TEST_URL%!
        echo.
        echo    If using local Ollama:
        echo    1. The Ollama app must be running ^(check system tray^)
        echo    2. Run: ollama pull qwen2.5:3b
        echo.
        echo    If using Colab/Cloudflare: Ensure your tunnel is active.
        echo.
        if not defined ROSE_OLLAMA_HOST (
            pause
            exit /b 1
        )
    ) else (
        echo ✅ Ollama is responding
    )
)

REM STT speed tip: on slower PCs the default Whisper "base" model adds
REM seconds of latency per voice turn. Set ROSE_WHISPER_MODEL=tiny.en
REM (or tiny) for near-instant local transcription at slightly lower accuracy.
if defined ROSE_WHISPER_MODEL (
    echo ✅ Using Whisper model: %ROSE_WHISPER_MODEL%
)

REM Re-establish the adb reverse tunnel so the phone can reach this PC's
REM backend at http://127.0.0.1:8000 (this is required for physical devices).
set "ADB="
if exist "%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe" set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
if exist "%LOCALAPPDATA%\Android\sdk\platform-tools\adb.exe" set "ADB=%LOCALAPPDATA%\Android\sdk\platform-tools\adb.exe"
if exist "%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe" set "ADB=%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"
where adb >nul 2>&1 && set "ADB=adb"
if defined ADB (
    "%ADB%" reverse tcp:8000 tcp:8000 >nul 2>&1
    if not errorlevel 1 (
        echo ✅ adb reverse tunnel set: phone -^> 127.0.0.1:8000 -^> PC
    ) else (
        echo ⚠️  adb found but no device connected. Tunnel skipped.
        echo     Plug in your phone and re-run this script ^(or: "%ADB%" reverse tcp:8000 tcp:8000^)
    )
) else (
    echo ⚠️  adb not found. Skipping USB tunnel.
    echo     If you run on a physical phone, install platform-tools or run the app on an emulator instead.
)

REM Activate virtual environment if exists
if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
    echo ✅ Virtual environment activated
)

set "PYTHONUNBUFFERED=1"
set "PYTHONIOENCODING=utf-8"

REM Free port 8000 from any orphan/zombie processes from previous runs
for /f "tokens=5" %%p in ('netstat -aon ^| findstr /r /c:":8000 .*LISTENING"') do (
    if not "%%p"=="" if not "%%p"=="0" if not "%%p"=="4" (
        echo 🧹 Cleaning up stale process %%p on port 8000...
        taskkill /F /PID %%p >nul 2>&1
    )
)

echo.
echo 🚀 Starting FastAPI on http://localhost:8000
echo    Docs: http://localhost:8000/docs
echo    Phone must be on the same setup with tunnel active (see above).
echo.
uvicorn main:app --host 0.0.0.0 --port 8000 --reload --reload-exclude=scratch/* --log-level info
exit /b 0

REM ─── Subroutines (must live AFTER the main flow + exit) ────────────────────
:CheckOllama
REM %~1 = base URL (quotes stripped). Exit code 0 = daemon up, 1 = down.
REM Primary: python urllib (no progress-bar noise, reliable exit codes).
REM Fallback: PowerShell with progress suppressed ($ProgressPreference='SilentlyContinue'
REM avoids slow/stuck reads) and an explicit exit code (bare .StatusCode output
REM leaves powershell.exe's exit code unreliable — see the 200-but-exit-1 bug).
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('%~1/api/tags', timeout=5).status == 200 else 1)" >nul 2>&1
    if not errorlevel 1 exit /b 0
)
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { $r = Invoke-WebRequest -UseBasicParsing -Uri '%~1/api/tags' -TimeoutSec 8; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
exit /b %ERRORLEVEL%
