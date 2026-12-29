@echo off
title Stop PokemonPilot
chcp 65001 >nul

echo Stopping PokemonPilot server on port 5000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":5000" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>nul
    echo Stopped PID %%a
)
echo Done.
timeout /t 2 /nobreak >nul
