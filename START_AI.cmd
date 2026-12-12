@echo off
setlocal
cd /d "%~dp0"
title Liquidity Sentinel AI - AI Market Analyst

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launch_dashboard.py --enable-ai
) else (
    py -3 launch_dashboard.py --enable-ai
)

if errorlevel 1 pause
endlocal
