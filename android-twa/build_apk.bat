@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo  Dream Team 2027 - Android TWA (.apk) Builder
echo ==================================================

if not exist "node_modules" (
    echo [Setup] Installing @bubblewrap/cli...
    call npm.cmd install --no-audit --no-fund
    if errorlevel 1 exit /b 1
)

node build_twa.js
if errorlevel 1 exit /b 1

echo.
echo Done!
endlocal
