@echo off
rem Download latest candles into trading.db (in %LOCALAPPDATA%\candlecast\data, see app\config.py), then retrain the 15m, 1h and 1d models.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo .venv missing - run setup.bat first.
  goto :failed
)
.venv\Scripts\python -X utf8 -u -m app.fetch || goto :failed
.venv\Scripts\python -X utf8 -u -m app.train 15m forex || goto :failed
.venv\Scripts\python -X utf8 -u -m app.train 1h forex || goto :failed
.venv\Scripts\python -X utf8 -u -m app.train 1d forex || goto :failed
.venv\Scripts\python -X utf8 -u -m app.verify_models --record || goto :failed
echo.
echo All three models and all nine pair/timeframe predictions passed.
goto :done
:failed
echo.
echo Update or training failed. No success was reported.
:done
pause
