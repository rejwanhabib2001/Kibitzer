@echo off
rem One-time setup for running from source: installs the Python packages and downloads Stockfish.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found.
    echo Install Python 3.10 or newer from python.org, tick "Add python.exe to PATH"
    echo in its installer, then run this file again.
    echo.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
echo.
pause
