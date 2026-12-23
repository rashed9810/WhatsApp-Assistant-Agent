@echo off
rem Installs everything once. Safe to run again.
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is missing: https://www.python.org/downloads/ & exit /b 1)
where npm >nul 2>nul || (echo Node.js is missing: https://nodejs.org ^(version 18 or newer^) & exit /b 1)

cd brain
if not exist .venv python -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install -r requirements_step7_voice.txt -r requirements_dev.txt || exit /b 1
if not exist .env copy .env.example .env

cd ..\bridge
call npm install || exit /b 1

cd ..\brain
.venv\Scripts\python.exe check_step8.py || exit /b 1
echo.
echo Done. Now put your OpenAI key in brain\.env and your test number in bridge\config.js
echo Photos are optional (2 to 6 GB): brain\.venv\Scripts\pip install -r brain\requirements_step7_images.txt
