@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\agent30\preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Missing Python environment. See delivery.
  pause
  exit /b 1
)
"%PY%" -B -X utf8 -u tools\turbo\p4_preview.py stop
if errorlevel 1 pause
endlocal
