@echo off
setlocal
cd /d "%~dp0"
title Liquidity Sentinel AI - Market Research

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch_dashboard.py
) else (
    py -3 launch_dashboard.py
)

if errorlevel 1 pause
endlocal
