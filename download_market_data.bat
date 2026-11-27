@echo off
rem Download only XAUUSD, EURUSD and GBPUSD into the configured trading database.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo .venv missing - run setup.bat first.
  pause
  goto :eof
)
.venv\Scripts\python -X utf8 -u -m app.fetch
pause
