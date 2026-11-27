@echo off
rem One command starts the local UI/API and supervised research worker in the background.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start_local.ps1" %*
exit /b %errorlevel%
