@echo off
setlocal
cd /d "%~dp0"
title Nazrtak - Telegram Login
echo Nazrtak Web - http://127.0.0.1:8086/
if not exist ".venv\Scripts\python.exe" (
  echo Missing Python environment. See README.md.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -u preview.py --telegram
if errorlevel 1 (
  pause
  exit /b 1
)
echo If no browser window appeared, open http://127.0.0.1:8086/
".venv\Scripts\python.exe" -c "import sys,time; time.sleep(6) if sys.stdin.isatty() else None"
exit /b 0
