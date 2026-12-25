@echo off
setlocal
cd /d "%~dp0"
title Nazrtak - Local Preview
if not exist ".venv\Scripts\python.exe" (
  echo Missing Python environment. See README.md.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" preview.py
if errorlevel 1 pause
