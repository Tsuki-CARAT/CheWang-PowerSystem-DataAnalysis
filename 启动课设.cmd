@echo off
setlocal
cd /d "%~dp0"
"preparation\agent\.venv\Scripts\python.exe" tools\start_local.py %*
if errorlevel 1 pause
