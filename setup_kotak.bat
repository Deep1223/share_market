@echo off
rem One-time: the Kotak Neo SDK's own Python environment (.venv-kotak). It needs pandas<3; the main app uses 3.x.
cd /d "%~dp0"
if not exist .venv-kotak\Scripts\python.exe (
  py -3.12 -m venv .venv-kotak || goto :eof
)
.venv-kotak\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements-kotak.txt
pause
