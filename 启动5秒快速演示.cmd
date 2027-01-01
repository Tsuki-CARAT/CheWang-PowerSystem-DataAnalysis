@echo off
setlocal
cd /d "%~dp0"
"preparation\agent\.venv\Scripts\python.exe" tools\start_local.py
if errorlevel 1 goto failed
"preparation\agent\.venv\Scripts\python.exe" tools\realtime_demo.py shutdown
if errorlevel 1 goto failed
"preparation\agent\.venv\Scripts\python.exe" tools\realtime_demo.py start --fast
if errorlevel 1 goto failed
start "" "http://127.0.0.1:8198/realtime"
exit /b 0
:failed
pause
exit /b 1
