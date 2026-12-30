@echo off
setlocal
title Megapolis 4.07 Launcher
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_game.ps1" -WaitForExit %*
if errorlevel 1 (
    echo.
    echo [Megapolis 4.07] Launcher exited with error code %errorlevel%.
    pause
)
endlocal
