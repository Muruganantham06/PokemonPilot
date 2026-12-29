@echo off
title PokemonPilot Server
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found at .venv\Scripts\python.exe
    echo Run: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

where node >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Node.js was not found on PATH. Please install Node.js 18+.
    pause
    exit /b 1
)

echo.
echo ==================================================
echo   PokemonPilot - Build. Test. Pilot.
echo   Starting local Windows server at http://127.0.0.1:5000
echo ==================================================
echo.

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set POKEMONPILOT_DEBUG=0

start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:5000/"
".venv\Scripts\python.exe" app.py

pause
