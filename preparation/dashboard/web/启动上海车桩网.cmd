@echo off
setlocal
cd /d "%~dp0"
node preview/start.mjs
if errorlevel 1 pause
