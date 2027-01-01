@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\agent30\preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Missing preparation\agent\.venv. See delivery\18.6 documentation.
  pause
  exit /b 1
)
if not defined CPW_INTEGRATION_CONFIG if not exist "implementation\history-api\.runtime\mysql-ca.pem" if exist "..\agent30\implementation\history-api\.runtime\mysql-ca.pem" set "CPW_INTEGRATION_CONFIG=..\agent30"
"%PY%" -B -X utf8 tools\integrated.py %1
if errorlevel 1 pause
endlocal
