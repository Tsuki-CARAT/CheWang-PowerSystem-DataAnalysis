@echo off
setlocal
cd /d "%~dp0"
"preparation\agent\.venv\Scripts\python.exe" tools\realtime_demo.py resume
pause
