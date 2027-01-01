@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PY=preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\agent30\preparation\agent\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Missing Python environment. See delivery\18.11.
  if not defined CPW_NONINTERACTIVE pause
  exit /b 1
)
"%PY%" -B -X utf8 -u tools\joint15\control.py start %*
set "RC=%ERRORLEVEL%"
if not defined CPW_NONINTERACTIVE if not "%RC%"=="0" pause
if not defined CPW_NONINTERACTIVE if "%RC%"=="0" if "start"=="status" pause
exit /b %RC%
